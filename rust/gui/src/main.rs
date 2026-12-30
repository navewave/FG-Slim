#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend;
mod dialogs;
mod friendly;
mod games;
mod icon;
mod job;
#[cfg(not(windows))]
mod menu_linux;
mod nav;
mod pace;
mod pad;
mod questions;
mod restore;
mod run;
#[cfg(not(windows))]
mod steam_art;
mod settings;
mod shell;
#[cfg(feature = "shots")]
mod shots;
mod theme;
mod update;
mod widgets;

use backend::{
    auto_update, can_update, copy_folder, game_args, keep_copy, last_scan, save_choice, spawn_app_update,
    spawn_copy_folder, spawn_game_folder, spawn_scan_all, spawn_tidy, spawn_update_check, spawn_work,
    BackendMsg, Found, GameFolder, GameFull, NewApp,
};
use eframe::egui::{self, ColorImage, TextureHandle, TextureOptions};
use friendly::requires;
use job::{Job, JobKind, Outcome, Run};
use nav::Btn;
use pace::Times;
use questions::{Answers, Own, QUESTIONS};
use std::collections::{BTreeSet, HashMap};
use std::rc::Rc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::Arc;
use std::time::{Duration, Instant};

/// Steam leaves save folders behind after an uninstall. Anything smaller than this
/// is treated as "not installed" so people don't see 0 GB games.
const REAL_INSTALL_BYTES: u64 = 100_000_000;

/// Below this, rewriting a whole game isn't worth suggesting.
pub const WORTH_IT_BYTES: u64 = 50_000_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Page {
    Games,
    Restore,
    Settings,
}

const PAGES: [Page; 3] = [Page::Games, Page::Restore, Page::Settings];

/// A game's id and the changes to make.
pub type SlimJob = (String, Vec<String>);

#[derive(Debug, Clone)]
pub enum Dialog {
    Review(Vec<SlimJob>),
    Undo(String),
    Redownload(String),
    RemoveCopy(String),
    RemoveAllCopies(Vec<String>),
    /// The trimmed games that need it.
    SteamSetup(Vec<String>),
    /// A new version is out.
    NewVersion(NewApp),
    /// It is being downloaded and put in place.
    Updating(String),
    Quit,
}

/// How long the results of a trim stay before FG-Slim closes and Steam restarts.
const STEAM_WAIT: Duration = Duration::from_secs(15);

/// Something that was asked for while a page was being drawn.
#[derive(Clone)]
pub enum Act {
    Rescan,
    Slim(Vec<SlimJob>),
    Undo(String),
    Redownload(String),
    RemoveCopies(Vec<String>),
    SteamSetup(Vec<String>),
    /// True opens Windows' folder window, false goes back to the default place.
    SetCopyFolder(bool),
    AddGameFolder,
    RemoveGameFolder(String),
    CheckUpdate,
    /// Downloads this version and restarts with it.
    UpdateApp(String),
    CancelUpdate,
    /// A folder, a web page or a steam:// link.
    Open(String),
    Quit,
}

/// What is known about a newer version.
pub enum Update {
    NotAsked,
    Checking,
    Known(Result<Found, String>),
}

/// A line above the page about something that just happened.
pub struct Note {
    pub text: String,
    pub bad: bool,
}

// ---------- Facts about a game ----------

pub fn installed(g: &GameFull) -> bool {
    g.installed && g.total_bytes >= REAL_INSTALL_BYTES
}

/// Trimmed, but it won't start until Steam knows about an extra launch option.
pub fn needs_steam_setup(g: &GameFull) -> bool {
    installed(g) && will_need_steam(g) && !g.launch_options_applied && trimmed_before(g) && !g.updated
}

/// Steam has to restart once after this game is trimmed.
pub fn will_need_steam(g: &GameFull) -> bool {
    !g.launch_options_note.is_empty()
}

fn trimmed_before(g: &GameFull) -> bool {
    !g.last_options.is_empty() || g.was_bytes > 0 || copy_works(g) || g.options.is_empty()
}

/// "A", "A and B" or "A, B and C".
pub fn names(list: &[String]) -> String {
    match list {
        [rest @ .., last] if !rest.is_empty() => format!("{} and {last}", rest.join(", ")),
        _ => list.concat(),
    }
}

/// What the player's answers remove from this game.
pub fn preset(g: &GameFull, answers: &Answers) -> BTreeSet<String> {
    let mut ids: BTreeSet<String> = g
        .options
        .iter()
        .filter(|o| answers.removes(&g.id, o))
        .map(|o| o.id.clone())
        .collect();
    drop_orphans(&mut ids);
    ids
}

/// Removes choices whose required partner is not picked.
pub fn drop_orphans(ids: &mut BTreeSet<String>) {
    let have = ids.clone();
    ids.retain(|id| requires(id).map_or(true, |r| have.contains(r)));
}

pub fn gain(g: &GameFull, ids: &BTreeSet<String>) -> u64 {
    let sum: u64 = g
        .options
        .iter()
        .filter(|o| ids.contains(&o.id))
        .map(|o| o.size_bytes)
        .sum();
    sum.min(g.total_bytes)
}

/// The same trim as last time, for a game that Steam updated since.
/// None when the update didn't undo anything worth another run.
pub fn again(g: &GameFull, answers: &Answers) -> Option<(SlimJob, u64)> {
    if !installed(g) || !g.updated {
        return None;
    }
    let ids = if g.last_options.is_empty() {
        preset(g, answers)
    } else {
        let offered = g.options.iter().map(|o| o.id.clone());
        offered.filter(|id| g.last_options.contains(id)).collect()
    };
    let bytes = gain(g, &ids);
    if bytes < WORTH_IT_BYTES && g.outdated_backup_bytes == 0 {
        return None;
    }
    // Clearing out an old copy is no reason to rewrite the game for a few MB.
    let ids = if bytes < WORTH_IT_BYTES { BTreeSet::new() } else { ids };
    let job = (g.id.clone(), ids.into_iter().collect());
    Some((job, if bytes < WORTH_IT_BYTES { 0 } else { bytes }))
}

/// Every part of the safety copy is from before the update, so it can't restore anything.
pub fn copy_useless(g: &GameFull) -> bool {
    g.outdated_backup_bytes > 0 && g.outdated_backup_bytes >= g.backup_bytes
}

/// The safety copy can put this game back the way it was.
pub fn copy_works(g: &GameFull) -> bool {
    installed(g) && g.has_backup && !copy_useless(g)
}

/// Where a game stands, which is also how the list is grouped.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Group {
    /// Steam put trimmed files back.
    Updated,
    Ready,
    Trimmed,
    Absent,
}

pub fn group(g: &GameFull, answers: &Answers) -> Group {
    if !installed(g) {
        return Group::Absent;
    }
    if again(g, answers).is_some() {
        return Group::Updated;
    }
    if trimmed_before(g) && gain(g, &preset(g, answers)) < WORTH_IT_BYTES {
        Group::Trimmed
    } else {
        Group::Ready
    }
}

/// What goes from a game: the answers, with this game's own choices in their place.
pub fn chosen(g: &GameFull, answers: &Answers, own: Option<&Own>) -> BTreeSet<String> {
    let mut ids = preset(g, &answers.with(own));
    for (id, goes) in own.iter().flat_map(|o| &o.extras) {
        if *goes && g.options.iter().any(|o| o.id == *id) {
            ids.insert(id.clone());
        } else {
            ids.remove(id);
        }
    }
    drop_orphans(&mut ids);
    ids
}

/// One game in the list, with everything the pages need to know about it.
pub struct Row {
    pub group: Group,
    /// What goes with the current choices. Empty when that isn't worth a run.
    pub ids: BTreeSet<String>,
    pub gain: u64,
    /// Has choices of its own.
    pub own: bool,
    pub skipped: bool,
}

impl Row {
    /// Part of the next run.
    pub fn going(&self) -> bool {
        self.gain > 0 && !self.skipped && matches!(self.group, Group::Ready | Group::Trimmed)
    }
}

/// Everything a page is drawn from, worked out once per frame.
pub struct View {
    pub games: Rc<Vec<GameFull>>,
    pub rows: Vec<Row>,
}

impl View {
    pub fn iter(&self) -> impl Iterator<Item = (&GameFull, &Row)> {
        self.games.iter().zip(&self.rows)
    }
    pub fn find(&self, id: &str) -> Option<(&GameFull, &Row)> {
        self.iter().find(|(g, _)| g.id == id)
    }
    pub fn plan(&self) -> Vec<SlimJob> {
        let going = self.iter().filter(|(_, r)| r.going());
        going.map(|(g, r)| (g.id.clone(), r.ids.iter().cloned().collect())).collect()
    }
}

fn by_size(mut list: Vec<GameFull>) -> Vec<GameFull> {
    list.sort_by(|a, b| {
        b.total_bytes
            .cmp(&a.total_bytes)
            .then_with(|| a.name.cmp(&b.name))
    });
    list
}

fn read_picture(path: &str) -> Option<image::DynamicImage> {
    if let Ok(img) = image::open(path) {
        return Some(img);
    }
    // Steam gives some pictures the wrong extension.
    image::load_from_memory(&std::fs::read(path).ok()?).ok()
}

/// Reads pictures in the background, so scrolling never waits for the disk.
fn spawn_art_loader(ctx: egui::Context) -> (Sender<String>, Receiver<(String, ColorImage)>) {
    // Twice as wide as the largest one on screen.
    const W: u32 = 320;
    let (ask, asked) = mpsc::channel::<String>();
    let (done, ready) = mpsc::channel();
    std::thread::spawn(move || {
        for path in asked {
            let Some(img) = read_picture(&path) else { continue };
            let img = if img.width() > W { img.thumbnail(W, W) } else { img };
            let rgba = img.to_rgba8();
            let dims = [rgba.width() as usize, rgba.height() as usize];
            let pixels = ColorImage::from_rgba_unmultiplied(dims, rgba.as_raw());
            if done.send((path, pixels)).is_err() {
                return;
            }
            ctx.request_repaint();
        }
    });
    (ask, ready)
}

// ---------- App ----------

pub struct FgSlimApp {
    tx: Sender<BackendMsg>,
    rx: Receiver<BackendMsg>,
    pub page: Page,
    /// The game that is open under Games, or None for all games.
    pub sel: Option<String>,
    /// The same under Restore.
    pub restore_sel: Option<String>,
    /// Another page was opened, so it starts at the top.
    pub fresh: bool,
    /// The page that opens once this one has faded out, and since when it does.
    leaving: Option<(Page, f64)>,
    /// How visible the page is right now.
    pub shown: f32,
    pub games: Rc<Vec<GameFull>>,
    pub scripts_version: String,
    pub loading: bool,
    /// How many games the running scan has checked, and out of how many.
    pub checked: (usize, usize),
    /// The ones it has checked.
    pub seen: BTreeSet<String>,
    pub checked_at: Option<Instant>,
    pub load_error: Option<String>,
    pub answers: Answers,
    pub own: HashMap<String, Own>,
    pub skipped: BTreeSet<String>,
    pub keep_copy: bool,
    /// Where new safety copies go; empty for inside each game's folder.
    pub copy_folder: String,
    pub copy_folder_error: Option<String>,
    /// The Steam libraries that are searched for games.
    pub folders: Vec<GameFolder>,
    pub folder_error: Option<String>,
    /// A folder is being picked or saved.
    pub settings_busy: bool,
    pub update: Update,
    /// FG-Slim can replace its own files here.
    pub can_update: bool,
    /// Look for updates when FG-Slim opens.
    pub auto_update: bool,
    /// This check wasn't asked for, so it only says something when there is a new version.
    quiet_check: bool,
    /// The one when FG-Slim opens has been done.
    auto_checked: bool,
    /// A new version to ask about once nothing else is going on.
    offer: Option<NewApp>,
    /// Games trimmed just now that need Steam to restart. FG-Slim was opened from Steam, so it
    /// closes for that: by itself after a moment, or earlier when it is closed.
    pub steam_last: Vec<String>,
    /// When it closes for that.
    pub steam_at: Option<Instant>,
    /// Asked about games from earlier that still need it. Once each time FG-Slim opens.
    steam_asked: bool,
    /// How much of the new version is there, out of how much.
    pub fetched: (u64, u64),
    /// Set to stop the download of a new version. There while one is going on.
    stop_update: Option<Arc<AtomicBool>>,
    pub job: Option<Job>,
    pub outcome: Option<Outcome>,
    pub note: Option<Note>,
    times: Times,
    pub dialog: Option<Dialog>,
    /// The last one that was open, and since when it fades out.
    pub closing: Option<(Dialog, f64)>,
    pub show_details: bool,
    pub act: Option<Act>,
    /// The space that the choice under the pointer is about.
    pub slice: u64,
    textures: HashMap<String, Option<TextureHandle>>,
    art_tx: Sender<String>,
    art_rx: Receiver<(String, ColorImage)>,
    pressed: Vec<Btn>,
    pad: Receiver<Btn>,
    focused: Arc<AtomicBool>,
    started: bool,
    /// Opened to fill a small screen. Only once, so it can be made smaller again.
    maximized: bool,
    quitting: bool,
    #[cfg(feature = "shots")]
    shots: shots::Shots,
}

impl FgSlimApp {
    fn new(cc: &eframe::CreationContext<'_>) -> Self {
        theme::install(&cc.egui_ctx);
        let (tx, rx) = mpsc::channel();
        let library = last_scan().unwrap_or_default();
        let (art_tx, art_rx) = spawn_art_loader(cc.egui_ctx.clone());
        let focused = Arc::new(AtomicBool::new(false));
        Self {
            tx,
            rx,
            page: Page::Games,
            sel: None,
            restore_sel: None,
            fresh: true,
            leaving: None,
            shown: 1.0,
            games: Rc::new(by_size(library.games)),
            scripts_version: library.version,
            loading: false,
            checked: (0, 0),
            seen: BTreeSet::new(),
            checked_at: None,
            load_error: None,
            answers: Answers::load(),
            own: HashMap::new(),
            skipped: BTreeSet::new(),
            keep_copy: keep_copy(),
            copy_folder: copy_folder(),
            copy_folder_error: None,
            folders: library.libraries,
            folder_error: None,
            settings_busy: false,
            update: Update::NotAsked,
            can_update: can_update(),
            auto_update: auto_update(),
            quiet_check: false,
            auto_checked: false,
            offer: None,
            steam_last: Vec::new(),
            steam_at: None,
            steam_asked: false,
            fetched: (0, 0),
            stop_update: None,
            job: None,
            outcome: None,
            note: None,
            times: Times::load(),
            dialog: None,
            closing: None,
            show_details: false,
            act: None,
            slice: 0,
            textures: HashMap::new(),
            art_tx,
            art_rx,
            pressed: Vec::new(),
            pad: pad::listen(cc.egui_ctx.clone(), focused.clone()),
            focused,
            started: false,
            maximized: false,
            quitting: false,
            #[cfg(feature = "shots")]
            shots: shots::Shots::load(),
        }
    }

    /// The picture, or None while it is still being read.
    pub fn texture(&mut self, path: &str) -> Option<TextureHandle> {
        if path.is_empty() {
            return None;
        }
        if let Some(t) = self.textures.get(path) {
            return t.clone();
        }
        self.textures.insert(path.to_owned(), None);
        let _ = self.art_tx.send(path.to_owned());
        None
    }

    pub fn view(&self) -> View {
        let rows = self.games.iter().map(|g| self.row(g)).collect();
        View { games: self.games.clone(), rows }
    }

    fn row(&self, g: &GameFull) -> Row {
        let group = group(g, &self.answers);
        let own = self.own.get(&g.id);
        let mut ids = match group {
            Group::Ready => chosen(g, &self.answers, own),
            // Nothing more goes from a trimmed game, unless it's asked for.
            Group::Trimmed if own.is_some() => chosen(g, &self.answers, own),
            _ => BTreeSet::new(),
        };
        let mut bytes = gain(g, &ids);
        if bytes < WORTH_IT_BYTES && own.is_none() {
            ids.clear();
            bytes = 0;
        }
        Row { group, ids, gain: bytes, own: own.is_some(), skipped: self.skipped.contains(&g.id) }
    }

    /// Nothing else can be started right now.
    pub fn busy(&self) -> bool {
        self.job.is_some() || self.loading || self.stop_update.is_some()
    }

    /// An answer for every game. Games that had their own for this question follow along.
    pub fn answer_all(&mut self, question: usize, choice: usize) {
        self.answers.set(question, choice);
        self.answers.save();
        self.own.values_mut().for_each(|o| {
            o.topics.remove(&question);
        });
        self.own.retain(|_, o| *o != Own::default());
    }

    pub fn suggest_all(&mut self) {
        self.answers = Answers::default();
        self.answers.save();
        self.own.clear();
    }

    pub fn answer_one(&mut self, id: &str, question: usize, choice: usize) {
        let own = self.own.entry(id.to_owned()).or_default();
        own.topics.insert(question, choice);
        if self.answers.get(question) == choice {
            own.topics.remove(&question);
        }
        self.own.retain(|_, o| *o != Own::default());
    }

    pub fn answer_extra(&mut self, id: &str, opt: &backend::SlimOption, goes: bool) {
        let own = self.own.entry(id.to_owned()).or_default();
        own.extras.insert(opt.id.clone(), goes);
        if opt.default == goes {
            own.extras.remove(&opt.id);
        }
        self.own.retain(|_, o| *o != Own::default());
    }

    pub fn set_keep_copy(&mut self, on: bool) {
        if self.keep_copy != on {
            self.keep_copy = on;
            save_choice("keep_copy", on);
        }
    }

    pub fn set_auto_update(&mut self, on: bool) {
        self.auto_update = on;
        save_choice("auto_update", on);
    }

    fn check_update(&mut self, quiet: bool, ctx: &egui::Context) {
        self.quiet_check = quiet;
        self.update = Update::Checking;
        spawn_update_check(self.tx.clone(), ctx.clone());
    }

    /// Goes back from a question. A download that is going on stops first.
    pub fn close_dialog(&mut self) {
        if matches!(self.dialog, Some(Dialog::Updating(_))) {
            self.act = Some(Act::CancelUpdate);
        } else {
            self.dialog = None;
        }
    }

    fn update_known(&mut self, res: Result<Found, String>) {
        let quiet = std::mem::take(&mut self.quiet_check);
        if quiet && res.is_err() {
            // Nobody asked, so being offline is nothing to bother anyone with.
            self.update = Update::NotAsked;
            return;
        }
        if let (true, Ok(Found { app: Some(new), .. })) = (quiet, &res) {
            self.offer = Some(new.clone());
        }
        self.update = Update::Known(res);
    }

    pub fn open_page(&mut self, page: Page) {
        // The time is filled in by the next frame.
        self.leaving = Some((page, f64::NAN));
    }

    /// The page that is open, or about to be.
    pub fn heading_for(&self) -> Page {
        self.leaving.map_or(self.page, |l| l.0)
    }

    /// Lets the old page fade out before the next one opens.
    fn turn_page(&mut self, ctx: &egui::Context) {
        let now = ctx.input(|i| i.time);
        let mut out = 1.0;
        if let Some((page, since)) = self.leaving {
            let since = if since.is_nan() { now } else { since };
            let left = widgets::fade_out(ctx, since, 0.09);
            if left > 0.0 && (page != self.page || self.outcome.is_some()) {
                self.leaving = Some((page, since));
                out = left;
            } else {
                self.leaving = None;
                self.outcome = None;
                self.page = page;
                self.moved();
                nav::to_list();
            }
        }
        let id = egui::Id::new(("page", self.page, self.job.is_some(), self.outcome.is_some(), self.loading));
        self.shown = out * widgets::appear(ctx, id, 0.12);
    }

    /// Something else is shown now, so messages about the last thing go.
    pub fn moved(&mut self) {
        self.fresh = true;
        self.note = None;
        self.show_details = false;
        (self.copy_folder_error, self.folder_error) = (None, None);
    }

    fn scan(&mut self, ctx: &egui::Context) {
        self.loading = true;
        self.checked = (0, 0);
        self.seen.clear();
        self.load_error = None;
        spawn_scan_all(self.tx.clone(), ctx.clone());
    }

    /// Begins a run. `jobs`: each game's id and changes. `args` go to the worker.
    fn start(&mut self, kind: JobKind, jobs: Vec<SlimJob>, args: &[&str], ctx: &egui::Context) {
        self.dialog = None;
        self.moved();
        let (mut runs, mut work) = (Vec::new(), Vec::new());
        for (id, options) in jobs {
            let Some(g) = self.games.iter().find(|g| g.id == id) else { continue };
            let mut line = game_args(&id, args[0]);
            if kind == JobKind::Slim {
                line.extend(["--options".to_string(), options.join(",")]);
            }
            line.extend(args[1..].iter().map(|a| a.to_string()));
            work.push(line);
            runs.push(Run::new(kind, g, &options));
        }
        if runs.is_empty() {
            return;
        }
        self.job = Some(Job::new(kind, runs, self.keep_copy, &self.times));
        spawn_work(work, self.tx.clone(), ctx.clone());
    }

    /// Adds the launch options, for all these games at once. Steam restarts for it.
    fn set_up_steam(&mut self, ids: &[String], ctx: &egui::Context) {
        let Some((first, more)) = ids.split_first() else { return };
        let more = more.join(",");
        let mut args = vec!["--apply-launch-options", "--also", &more];
        if backend::opened_from_steam() {
            args.push("--closing-app");
        }
        self.start(JobKind::SteamSetup, vec![(first.clone(), Vec::new())], &args, ctx);
    }

    fn run(&mut self, act: Act, ctx: &egui::Context) {
        // Never start a second operation while one is running.
        let busy = self.busy();
        let plain = |ids: Vec<String>| ids.into_iter().map(|id| (id, Vec::new())).collect();
        match act {
            Act::Rescan if !busy => self.scan(ctx),
            Act::Slim(jobs) if !busy => {
                let args: &[&str] =
                    if self.keep_copy { &["--apply"] } else { &["--apply", "--no-backup"] };
                self.start(JobKind::Slim, jobs, args, ctx);
            }
            Act::Undo(id) if !busy => {
                self.start(JobKind::Undo, plain(vec![id]), &["--restore"], ctx);
            }
            Act::Redownload(id) if !busy => {
                self.start(JobKind::Redownload, plain(vec![id]), &["--redownload"], ctx);
            }
            Act::RemoveCopies(ids) if !busy => {
                self.start(JobKind::RemoveCopy, plain(ids), &["--delete-backup"], ctx);
            }
            Act::SteamSetup(ids) if !busy => {
                self.set_up_steam(&ids, ctx);
            }
            Act::SetCopyFolder(pick) if !busy && !self.settings_busy => {
                self.settings_busy = true;
                self.copy_folder_error = None;
                spawn_copy_folder(pick, self.tx.clone(), ctx.clone());
            }
            Act::AddGameFolder if !busy && !self.settings_busy => {
                self.settings_busy = true;
                self.folder_error = None;
                spawn_game_folder(None, self.tx.clone(), ctx.clone());
            }
            Act::RemoveGameFolder(path) if !busy && !self.settings_busy => {
                self.settings_busy = true;
                self.folder_error = None;
                spawn_game_folder(Some(path), self.tx.clone(), ctx.clone());
            }
            Act::CheckUpdate if !matches!(self.update, Update::Checking) => {
                self.check_update(false, ctx);
            }
            Act::UpdateApp(version) if !busy && !self.settings_busy => {
                let stop = Arc::new(AtomicBool::new(false));
                self.stop_update = Some(stop.clone());
                self.fetched = (0, 0);
                self.dialog = Some(Dialog::Updating(version));
                spawn_app_update(stop, self.tx.clone(), ctx.clone());
            }
            Act::CancelUpdate => {
                if let Some(stop) = &self.stop_update {
                    stop.store(true, Ordering::Relaxed);
                }
            }
            Act::Open(what) => {
                backend::open(&what);
            }
            Act::Quit => {
                self.quitting = true;
                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
            }
            _ => {}
        }
    }

    fn poll(&mut self, ctx: &egui::Context) {
        while let Ok((path, pixels)) = self.art_rx.try_recv() {
            let opts = TextureOptions {
                mipmap_mode: Some(egui::TextureFilter::Linear),
                ..TextureOptions::LINEAR
            };
            let tex = ctx.load_texture(&path, pixels, opts);
            self.textures.insert(path, Some(tex));
        }
        while let Ok(msg) = self.rx.try_recv() {
            match msg {
                BackendMsg::GameScanned { total, game } => {
                    self.checked = (self.checked.0 + 1, total);
                    self.seen.insert(game.id.clone());
                    // The rest is updated and sorted at the end, so nothing jumps around in between.
                    if !self.games.iter().any(|g| g.id == game.id) {
                        Rc::make_mut(&mut self.games).push(*game);
                    }
                }
                BackendMsg::AllScanned(res) => {
                    self.loading = false;
                    match res {
                        Ok(list) => {
                            self.checked_at = Some(Instant::now());
                            self.games = Rc::new(by_size(list.games));
                            self.scripts_version = list.version;
                            self.folders = list.libraries;
                            self.forget_done_choices();
                        }
                        Err(e) => self.load_error = Some(e),
                    }
                    // After the first look at the games, so the two don't slow each other down.
                    if self.auto_update && !std::mem::replace(&mut self.auto_checked, true) && self.can_update {
                        self.check_update(true, ctx);
                    }
                }
                BackendMsg::Step { index, at } => {
                    if let Some(j) = &mut self.job {
                        j.step(index, at);
                    }
                }
                BackendMsg::GameDone { index, res } => {
                    if let Some(job) = &mut self.job {
                        let games = Rc::make_mut(&mut self.games);
                        job.game_done(index, res, games, &mut self.times);
                    }
                }
                BackendMsg::AllDone => {
                    if let Some(job) = self.job.take() {
                        let out = job.finish();
                        if out.kind == JobKind::SteamSetup && backend::opened_from_steam() {
                            if out.failed() > 0 {
                                self.steam_last.clear();
                            } else if !self.steam_last.is_empty() {
                                // It waits for FG-Slim to close now. See `close_for_steam`.
                                self.scan(ctx);
                                continue;
                            } else {
                                // The rest happens once this window is gone.
                                self.quitting = true;
                                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                                continue;
                            }
                        }
                        let trimmed = out.games.iter().filter(|r| out.kind == JobKind::Slim && r.error.is_none());
                        let steam: Vec<String> = trimmed
                            .filter(|r| self.games.iter().any(|g| g.id == r.id && needs_steam_setup(g)))
                            .map(|r| r.id.clone())
                            .collect();
                        if out.kind.in_background() {
                            self.note = Some(out.note());
                        } else {
                            self.outcome = Some(out);
                            self.sel = None;
                            self.fresh = true;
                        }
                        if !steam.is_empty() {
                            self.steam_asked = true;
                            let mut ids = steam;
                            if backend::opened_from_steam() {
                                // With the games of an earlier trim that still wait for it.
                                ids.extend(std::mem::take(&mut self.steam_last));
                                ids.sort();
                                ids.dedup();
                                self.steam_last = ids.clone();
                            }
                            // Part of the trim. The games are checked again after it.
                            self.set_up_steam(&ids, ctx);
                            continue;
                        }
                    }
                    // Finds what is left to trim now. Nobody has to wait for that.
                    self.scan(ctx);
                }
                BackendMsg::CopyFolder(res) => {
                    self.settings_busy = false;
                    match res {
                        Some(Ok(folder)) => self.copy_folder = folder,
                        Some(Err(e)) => self.copy_folder_error = Some(e),
                        None => {}
                    }
                }
                BackendMsg::GameFolders(res) => {
                    self.settings_busy = false;
                    match res {
                        Some(Ok(folders)) => {
                            self.folders = folders;
                            self.scan(ctx);
                        }
                        Some(Err(e)) => self.folder_error = Some(e),
                        None => {}
                    }
                }
                BackendMsg::Update(res) => self.update_known(res),
                BackendMsg::Fetched(got, size) => self.fetched = (got, size),
                BackendMsg::Installed(res) => {
                    self.stop_update = None;
                    self.dialog = None;
                    match res {
                        Some(Ok(())) => {
                            self.quitting = true;
                            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                        }
                        Some(Err(e)) => self.note = Some(Note { text: e, bad: true }),
                        None => {}
                    }
                }
            }
        }
    }

    /// Closes FG-Slim after a trim that needs Steam to restart, with time to see the results.
    fn close_for_steam(&mut self, ctx: &egui::Context) {
        if self.steam_last.is_empty() || self.job.is_some() || self.dialog.is_some() {
            self.steam_at = None;
            return;
        }
        let at = *self.steam_at.get_or_insert_with(|| Instant::now() + STEAM_WAIT);
        if at <= Instant::now() {
            self.act = Some(Act::Quit);
        } else if self.outcome.is_none() {
            self.note = Some(Note { text: self.steam_soon(), bad: false });
        }
        ctx.request_repaint_after(Duration::from_millis(250));
    }

    pub fn steam_soon(&self) -> String {
        let left = self.steam_at.map_or(STEAM_WAIT, |t| t.saturating_duration_since(Instant::now()));
        format!("Steam restarts in {}", friendly::plural(left.as_secs() as usize + 1, "second"))
    }

    /// A game's own choices may be about things that are gone now.
    fn forget_done_choices(&mut self) {
        let games = &self.games;
        self.own.retain(|id, own| {
            let Some(g) = games.iter().find(|g| g.id == *id) else { return false };
            own.topics.retain(|q, _| questions::at_stake(g, QUESTIONS[*q].topic) > 0);
            own.extras.retain(|id, _| g.options.iter().any(|o| o.id == *id));
            *own != Own::default()
        });
    }

    /// Buttons that do the same on every page.
    fn pressed(&mut self, btn: Btn) {
        let running = self.job.as_ref().is_some_and(|j| !j.kind.in_background());
        if self.dialog.is_some() {
            if btn == Btn::B {
                self.close_dialog();
            }
        } else if !running && self.outcome.is_none() {
            let at = PAGES.iter().position(|p| *p == self.heading_for()).unwrap_or(0);
            match btn {
                Btn::TabLeft => self.open_page(PAGES[(at + PAGES.len() - 1) % PAGES.len()]),
                Btn::TabRight => self.open_page(PAGES[(at + 1) % PAGES.len()]),
                Btn::B if self.page != Page::Games => self.open_page(Page::Games),
                Btn::X if self.page == Page::Games && !self.busy() => {
                    let plan = self.view().plan();
                    if !plan.is_empty() {
                        self.dialog = Some(Dialog::Review(plan));
                    }
                }
                Btn::Y => self.act = Some(Act::Rescan),
                _ => {}
            }
        }
    }
}

impl eframe::App for FgSlimApp {
    fn raw_input_hook(&mut self, _ctx: &egui::Context, raw: &mut egui::RawInput) {
        self.focused.store(raw.focused, Ordering::Relaxed);
        self.pressed.extend(nav::read_keys(raw));
        while let Ok(btn) = self.pad.try_recv() {
            nav::from_pad();
            self.pressed.push(btn);
        }
    }

    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        if !self.started {
            self.started = true;
            spawn_tidy();
            #[cfg(not(windows))]
            if let (true, Ok(exe)) = (self.can_update, std::env::current_exe()) {
                menu_linux::add(&exe);
                std::thread::spawn(move || steam_art::add(&exe));
            }
            self.scan(ctx);
        }
        #[cfg(feature = "shots")]
        self.next_shot(ctx);
        // A screen this small is most likely held in the hands.
        let small = ctx.input(|i| i.viewport().monitor_size).is_some_and(is_small);
        if small && !ctx.input(|i| i.viewport().fullscreen == Some(true)) && !std::mem::replace(&mut self.maximized, true) {
            // The window would otherwise be a little larger than what the taskbar leaves free.
            ctx.send_viewport_cmd(egui::ViewportCommand::Maximized(true));
        }
        theme::set_handheld(small || cfg!(feature = "shots") && std::env::var_os("FG_HANDHELD").is_some());
        self.poll(ctx);

        // Closing mid-way could leave a game half changed, so ask first.
        if ctx.input(|i| i.viewport().close_requested()) && self.job.is_some() && !self.quitting {
            ctx.send_viewport_cmd(egui::ViewportCommand::CancelClose);
            self.dialog = Some(Dialog::Quit);
        }
        if self.job.is_none() && matches!(self.dialog, Some(Dialog::Quit)) {
            self.dialog = None;
        }

        // Never in the middle of something else.
        if self.checked_at.is_some() && self.dialog.is_none() && self.outcome.is_none() && !self.busy()
            && !std::mem::replace(&mut self.steam_asked, true)
        {
            let ids: Vec<_> = self.games.iter().filter(|g| needs_steam_setup(g)).map(|g| g.id.clone()).collect();
            if !ids.is_empty() {
                self.dialog = Some(Dialog::SteamSetup(ids));
            }
        }
        if self.offer.is_some() && self.dialog.is_none() && self.outcome.is_none() && !self.busy() {
            self.dialog = self.offer.take().map(Dialog::NewVersion);
        }

        for btn in std::mem::take(&mut self.pressed) {
            if let Some(btn) = nav::press(ctx, btn) {
                self.pressed(btn);
            }
        }
        self.close_for_steam(ctx);
        self.turn_page(ctx);
        self.draw(ctx);
        nav::end_frame(ctx);
        if let Some(act) = self.act.take() {
            self.run(act, ctx);
            ctx.request_repaint();
        }
    }
}

fn app_icon() -> egui::IconData {
    const S: usize = 64;
    egui::IconData { rgba: icon::draw(S), width: S as u32, height: S as u32 }
}

/// The Steam Deck's screen is built in sideways, and its desktop reports it that way.
fn is_small(screen: egui::Vec2) -> bool {
    screen.min_elem() > 0.0 && screen.max_elem() <= 1290.0 && screen.min_elem() <= 810.0
}

/// Whether to open over the whole screen, and whether to fill what the taskbar leaves free.
#[cfg(not(windows))]
fn opens_as() -> (bool, bool) {
    // Set by Steam's Gaming Mode, which shows one program at a time.
    let gaming = std::env::var_os("GAMESCOPE_WAYLAND_DISPLAY").is_some()
        || std::env::var("SteamGamepadUI").is_ok_and(|v| v == "1");
    let vendor = std::fs::read_to_string("/sys/devices/virtual/dmi/id/sys_vendor");
    (gaming, !gaming && vendor.is_ok_and(|v| v.trim() == "Valve"))
}

#[cfg(windows)]
fn opens_as() -> (bool, bool) {
    (false, false)
}

fn main() -> eframe::Result<()> {
    let (whole, filled) = opens_as();
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_app_id("fg-slim")
            .with_inner_size([1360.0, 860.0])
            .with_min_inner_size([1040.0, 640.0])
            .with_fullscreen(whole)
            .with_maximized(filled)
            .with_icon(Arc::new(app_icon()))
            .with_title("FG-Slim"),
        ..Default::default()
    };
    eframe::run_native(
        "FG-Slim",
        options,
        Box::new(|cc| Ok(Box::new(FgSlimApp::new(cc)))),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use backend::SlimOption;

    const GB: u64 = 1_000_000_000;

    fn game(options: &[(&str, u64, bool)]) -> GameFull {
        let mut g: GameFull = serde_json::from_value(serde_json::json!({
            "id": "ggst", "name": "G", "app_id": "1", "installed": true, "game_dir": "",
            "launch_options_note": "", "has_backup": false, "backup_bytes": 0, "total_bytes": 30 * GB,
        }))
        .unwrap();
        g.options = options
            .iter()
            .map(|(id, gb, default)| SlimOption {
                id: id.to_string(),
                label: String::new(),
                description: String::new(),
                default: *default,
                aggressive: false,
                size_bytes: gb * GB,
                count: 1,
            })
            .collect();
        g
    }

    #[test]
    fn a_sideways_screen_is_small_too() {
        assert!(is_small(egui::vec2(1280.0, 800.0)) && is_small(egui::vec2(800.0, 1280.0)));
        assert!(!is_small(egui::vec2(1920.0, 1080.0)) && !is_small(egui::vec2(1080.0, 1920.0)));
        assert!(!is_small(egui::Vec2::ZERO));
    }

    #[test]
    fn games_are_grouped_by_what_can_still_be_done() {
        let a = Answers::default();
        let mut g = game(&[("tier_1", 5, true), ("tier_5", 1, false)]);
        assert_eq!(group(&g, &a), Group::Ready);
        g.last_options = vec!["tier_1".into()];
        // The story files are back, which only an update does.
        g.updated = true;
        assert_eq!(group(&g, &a), Group::Updated);
        (g.updated, g.options) = (false, g.options.split_off(1));
        assert_eq!(group(&g, &a), Group::Trimmed);
        // Now the music should go as well.
        let mut no_music = a.clone();
        no_music.set(4, 1);
        assert_eq!(group(&g, &no_music), Group::Ready);
        g.installed = false;
        assert_eq!(group(&g, &a), Group::Absent);
    }

    #[test]
    fn only_trimmed_games_need_steam() {
        let mut g = game(&[("story", 5, true)]);
        g.launch_options_note = "-x".into();
        assert!(will_need_steam(&g) && !needs_steam_setup(&g));
        g.last_options = vec!["story".into()];
        assert!(needs_steam_setup(&g));
        // Steam put the original files back.
        g.updated = true;
        assert!(!needs_steam_setup(&g));
        (g.updated, g.launch_options_applied) = (false, true);
        assert!(!needs_steam_setup(&g));
    }

    #[test]
    fn names_read_like_a_sentence() {
        let list = |n: usize| ["A", "B", "C"][..n].iter().map(|s| s.to_string()).collect::<Vec<_>>();
        assert_eq!([1, 2, 3].map(|n| names(&list(n))), ["A", "A and B", "A, B and C"]);
    }

    #[test]
    fn extras_only_go_when_asked_for() {
        let g = game(&[("tier_1", 5, true), ("new_thing", 2, false), ("compact", 1, true)]);
        let set = |ids: &[&str]| ids.iter().map(|s| s.to_string()).collect::<BTreeSet<_>>();
        let a = Answers::default();
        assert_eq!(chosen(&g, &a, None), set(&["tier_1", "compact"]));
        let extras = [("new_thing".to_string(), true), ("compact".to_string(), false)];
        let own = Own { extras: extras.into(), ..Default::default() };
        assert_eq!(chosen(&g, &a, Some(&own)), set(&["tier_1", "new_thing"]));
    }
}

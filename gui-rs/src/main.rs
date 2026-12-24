#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

// Some worker calls (single scan / single apply) are not used by this GUI.
#[allow(dead_code)]
mod backend;
mod friendly;
mod questions;
mod screens;
mod theme;
mod widgets;

use backend::{
    last_scan,
    spawn_apply_launch_options, spawn_batch_apply, spawn_delete_backup, spawn_restore,
    spawn_scan_all, BackendMsg, GameFull,
};
use eframe::egui::{self, ColorImage, TextureHandle, TextureOptions};
use friendly::requires;
use questions::Answers;
use std::collections::{BTreeSet, HashMap};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::Arc;

/// Steam leaves save folders behind after an uninstall. Anything smaller than this
/// is treated as "not installed" so people don't see 0 GB games.
const REAL_INSTALL_BYTES: u64 = 100_000_000;

/// Below this, rewriting a whole game isn't worth suggesting.
pub const WORTH_IT_BYTES: u64 = 50_000_000;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Screen {
    Library,
    Review,
    Game(String),
    Working,
    Done,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum JobKind {
    Slim,
    Undo,
    RemoveCopy,
    SteamSetup,
}

pub type SlimJob = (String, String, Vec<String>);

#[derive(Debug, Clone)]
pub enum Dialog {
    SlimWithoutCopy(Vec<SlimJob>),
    Undo(String),
    RemoveCopy(String),
    SteamSetup(String),
    Quit,
}

/// Something the user asked for while a screen was being drawn.
pub enum Act {
    Go(Screen),
    Rescan,
    Ask(Dialog),
    CloseDialog,
    Slim(Vec<SlimJob>),
    Undo(String),
    RemoveCopy(String),
    SteamSetup(String),
    OpenFolder(String),
    Quit,
}

/// Disk use of one game: the game itself, and its safety copy.
#[derive(Debug, Clone, Copy, Default)]
pub struct Usage {
    pub game: u64,
    pub copy: u64,
}

pub struct Job {
    pub kind: JobKind,
    /// (id, name, disk use before we started)
    pub games: Vec<(String, String, Usage)>,
    pub index: usize,
    pub step: u64,
    pub steps: u64,
    pub detail: String,
    /// The worker has finished and we are measuring the result.
    pub checking: bool,
    pub errors: Vec<String>,
    pub notes: Vec<String>,
}

pub struct GameResult {
    pub id: String,
    pub name: String,
    pub before: Usage,
    pub after: Usage,
    pub error: Option<String>,
}

pub struct Outcome {
    pub kind: JobKind,
    pub games: Vec<GameResult>,
    /// False when the disk could not be measured afterwards.
    pub measured: bool,
}

impl Outcome {
    pub fn freed(&self) -> u64 {
        self.games
            .iter()
            .map(|g| (g.before.game + g.before.copy).saturating_sub(g.after.game + g.after.copy))
            .sum()
    }
    pub fn held(&self) -> u64 {
        self.games
            .iter()
            .map(|g| g.after.copy.saturating_sub(g.before.copy))
            .sum()
    }
    pub fn failed(&self) -> usize {
        self.games.iter().filter(|g| g.error.is_some()).count()
    }
}

// ---------- Facts about a game ----------

pub fn installed(g: &GameFull) -> bool {
    g.installed && g.total_bytes >= REAL_INSTALL_BYTES
}

pub fn needs_steam_setup(g: &GameFull) -> bool {
    installed(g) && !g.launch_options_note.is_empty() && !g.launch_options_applied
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
    let job = (g.id.clone(), g.name.clone(), ids.into_iter().collect());
    Some((job, if bytes < WORTH_IT_BYTES { 0 } else { bytes }))
}

/// Every part of the safety copy is from before the update, so it can't undo anything.
pub fn copy_useless(g: &GameFull) -> bool {
    g.outdated_backup_bytes > 0 && g.outdated_backup_bytes >= g.backup_bytes
}

fn by_size(mut list: Vec<GameFull>) -> Vec<GameFull> {
    list.sort_by(|a, b| {
        b.total_bytes
            .cmp(&a.total_bytes)
            .then_with(|| a.name.cmp(&b.name))
    });
    list
}

// ---------- App ----------

pub struct FgSlimApp {
    tx: Sender<BackendMsg>,
    rx: Receiver<BackendMsg>,
    pub screen: Screen,
    pub games: Vec<GameFull>,
    pub loading: bool,
    pub load_error: Option<String>,
    pub answers: Answers,
    pub show_questions: bool,
    pub skipped: BTreeSet<String>,
    pub picks: BTreeSet<String>,
    pub keep_copy: bool,
    pub job: Option<Job>,
    pub outcome: Option<Outcome>,
    pub dialog: Option<Dialog>,
    pub show_details: bool,
    pub act: Option<Act>,
    textures: HashMap<String, Option<TextureHandle>>,
    started: bool,
    quitting: bool,
}

impl FgSlimApp {
    fn new(cc: &eframe::CreationContext<'_>) -> Self {
        theme::install(&cc.egui_ctx);
        let (tx, rx) = mpsc::channel();
        let answers = Answers::load();
        Self {
            tx,
            rx,
            screen: Screen::Library,
            games: by_size(last_scan().unwrap_or_default()),
            loading: false,
            load_error: None,
            show_questions: !answers.complete(),
            answers,
            skipped: BTreeSet::new(),
            picks: BTreeSet::new(),
            keep_copy: true,
            job: None,
            outcome: None,
            dialog: None,
            show_details: false,
            act: None,
            textures: HashMap::new(),
            started: false,
            quitting: false,
        }
    }

    pub fn texture(&mut self, ctx: &egui::Context, path: &str) -> Option<TextureHandle> {
        if path.is_empty() {
            return None;
        }
        if let Some(t) = self.textures.get(path) {
            return t.clone();
        }
        let tex = image::open(path).ok().map(|img| {
            let rgba = img.to_rgba8();
            let dims = [rgba.width() as usize, rgba.height() as usize];
            let pixels = ColorImage::from_rgba_unmultiplied(dims, rgba.as_raw());
            let opts = TextureOptions {
                mipmap_mode: Some(egui::TextureFilter::Linear),
                ..TextureOptions::LINEAR
            };
            ctx.load_texture(path, pixels, opts)
        });
        self.textures.insert(path.to_owned(), tex.clone());
        tex
    }

    pub fn game(&self, id: &str) -> Option<&GameFull> {
        self.games.iter().find(|g| g.id == id)
    }

    pub fn usage(&self, id: &str) -> Usage {
        self.game(id).map_or(Usage::default(), |g| Usage {
            game: g.total_bytes,
            copy: g.backup_bytes,
        })
    }

    fn scan(&mut self, ctx: &egui::Context) {
        self.loading = true;
        self.load_error = None;
        spawn_scan_all(self.tx.clone(), ctx.clone());
    }

    fn start(&mut self, kind: JobKind, ids: &[String], detail: &str) {
        self.dialog = None;
        self.outcome = None;
        self.show_details = false;
        let games = ids
            .iter()
            .filter_map(|id| self.game(id))
            .map(|g| (g.id.clone(), g.name.clone(), self.usage(&g.id)))
            .collect();
        self.job = Some(Job {
            kind,
            games,
            index: 0,
            step: 0,
            steps: 0,
            detail: detail.to_string(),
            checking: false,
            errors: Vec::new(),
            notes: Vec::new(),
        });
        self.screen = Screen::Working;
    }

    fn run(&mut self, act: Act, ctx: &egui::Context) {
        // Never start a second operation while one is running.
        let busy = self.job.is_some() || self.loading;
        match act {
            Act::Go(screen) => {
                if let Screen::Game(id) = &screen {
                    self.picks = self
                        .game(id)
                        .map(|g| (g, preset(g, &self.answers)))
                        .filter(|(g, ids)| gain(g, ids) >= WORTH_IT_BYTES)
                        .map(|(_, ids)| ids)
                        .unwrap_or_default();
                }
                self.show_details = false;
                self.screen = screen;
            }
            Act::Rescan if !busy => self.scan(ctx),
            Act::Ask(d) => self.dialog = Some(d),
            Act::CloseDialog => self.dialog = None,
            Act::Slim(jobs) if !busy && !jobs.is_empty() => {
                let ids: Vec<String> = jobs.iter().map(|j| j.0.clone()).collect();
                self.start(JobKind::Slim, &ids, "Getting ready");
                spawn_batch_apply(jobs, self.keep_copy, self.tx.clone(), ctx.clone());
            }
            Act::Undo(id) if !busy => {
                self.start(JobKind::Undo, &[id.clone()], "Putting files back");
                spawn_restore(id, self.tx.clone(), ctx.clone());
            }
            Act::RemoveCopy(id) if !busy => {
                self.start(JobKind::RemoveCopy, &[id.clone()], "Removing the safety copy");
                spawn_delete_backup(id, self.tx.clone(), ctx.clone());
            }
            Act::SteamSetup(id) if !busy => {
                self.start(JobKind::SteamSetup, &[id.clone()], "Updating Steam");
                spawn_apply_launch_options(id, self.tx.clone(), ctx.clone());
            }
            Act::OpenFolder(path) => {
                let _ = std::process::Command::new("explorer").arg(path).spawn();
            }
            Act::Quit => {
                self.quitting = true;
                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
            }
            _ => {}
        }
    }

    fn poll(&mut self, ctx: &egui::Context) {
        while let Ok(msg) = self.rx.try_recv() {
            match msg {
                BackendMsg::AllScanned(res) => {
                    self.loading = false;
                    let ok = res.is_ok();
                    match res {
                        Ok(list) => {
                            self.games = by_size(list);
                            // The page may have been opened from the remembered library.
                            if let Screen::Game(id) = &self.screen {
                                let options = self.game(id).map_or(&[][..], |g| &g.options);
                                let known: BTreeSet<_> =
                                    options.iter().map(|o| o.id.clone()).collect();
                                self.picks.retain(|p| known.contains(p));
                                drop_orphans(&mut self.picks);
                            }
                        }
                        Err(e) => self.load_error = Some(e),
                    }
                    if self.job.is_some() {
                        self.finish(ok);
                    }
                }
                BackendMsg::Progress {
                    current,
                    total,
                    message,
                } => {
                    if let Some(j) = &mut self.job {
                        (j.step, j.steps, j.detail) = (current, total, message);
                    }
                }
                BackendMsg::BatchProgress {
                    game_index,
                    current,
                    total,
                    message,
                    ..
                } => {
                    if let Some(j) = &mut self.job {
                        j.index = game_index.saturating_sub(1);
                        (j.step, j.steps, j.detail) = (current, total, message);
                    }
                }
                BackendMsg::OpDone { res, .. } => {
                    if let Some(j) = &mut self.job {
                        j.checking = true;
                        match res {
                            Ok((note, ..)) => j.notes.push(note),
                            Err(e) => j.errors.push(e),
                        }
                    }
                    self.scan(ctx);
                }
                BackendMsg::BatchDone { summaries, errors } => {
                    if let Some(j) = &mut self.job {
                        j.checking = true;
                        j.notes = summaries;
                        j.errors = errors;
                    }
                    self.scan(ctx);
                }
                BackendMsg::ScanLoaded { .. } => {}
            }
        }
    }

    /// Compares disk use before and after, so the result screen reports what really happened.
    fn finish(&mut self, measured: bool) {
        let Some(job) = self.job.take() else { return };
        let single = job.games.len() == 1;
        let games = job
            .games
            .iter()
            .map(|(id, name, before)| {
                let prefix = format!("{name}: ");
                let mut error = job
                    .errors
                    .iter()
                    .find(|e| e.starts_with(&prefix) || single)
                    .map(|e| e.strip_prefix(&prefix).unwrap_or(e).to_string());
                // The worker reports "No ... backup found" as a success.
                if error.is_none() && job.kind == JobKind::Undo {
                    error = job.notes.iter().find(|n| n.starts_with("No ")).cloned();
                }
                GameResult {
                    id: id.clone(),
                    name: name.clone(),
                    before: *before,
                    after: if measured { self.usage(id) } else { *before },
                    error,
                }
            })
            .collect();
        self.outcome = Some(Outcome {
            kind: job.kind,
            games,
            measured,
        });
        self.show_details = false;
        self.screen = Screen::Done;
    }
}

impl eframe::App for FgSlimApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        if !self.started {
            self.started = true;
            self.scan(ctx);
        }
        self.poll(ctx);

        // Closing mid-way could leave a game half changed, so ask first.
        if ctx.input(|i| i.viewport().close_requested())
            && self.job.as_ref().is_some_and(|j| !j.checking)
            && !self.quitting
        {
            ctx.send_viewport_cmd(egui::ViewportCommand::CancelClose);
            self.dialog = Some(Dialog::Quit);
        }
        if self.job.is_none() && matches!(self.dialog, Some(Dialog::Quit)) {
            self.dialog = None;
        }

        self.draw(ctx);
        if let Some(act) = self.act.take() {
            self.run(act, ctx);
            ctx.request_repaint();
        }
    }
}

/// The app icon: a life bar with its peach "space you get back" part.
fn app_icon() -> egui::IconData {
    const S: usize = 64;
    let mut rgba = vec![0u8; S * S * 4];
    let bars = [(16.0, 28.0, 0.42), (36.0, 48.0, 0.68)];
    for y in 0..S {
        for x in 0..S {
            let (fx, fy) = (x as f32 + 0.5, y as f32 + 0.5);
            let r = 15.0;
            let dx = (r - fx).max(fx - (S as f32 - r)).max(0.0);
            let dy = (r - fy).max(fy - (S as f32 - r)).max(0.0);
            let alpha = (r + 0.5 - (dx * dx + dy * dy).sqrt()).clamp(0.0, 1.0);
            let mut c = [73u8, 52, 94];
            for (top, bottom, split) in bars {
                if fy >= top && fy < bottom {
                    let left = 8.0 + (bottom - fy) * 0.55;
                    let t = (fx - left) / 41.0;
                    if (0.0..split - 0.03).contains(&t) {
                        c = [255, 248, 244];
                    } else if (split + 0.03..1.0).contains(&t) {
                        c = [255, 171, 130];
                    }
                }
            }
            let i = (y * S + x) * 4;
            rgba[i..i + 3].copy_from_slice(&c);
            rgba[i + 3] = (alpha * 255.0) as u8;
        }
    }
    egui::IconData {
        rgba,
        width: S as u32,
        height: S as u32,
    }
}

fn main() -> eframe::Result<()> {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size([1160.0, 780.0])
            .with_min_inner_size([920.0, 640.0])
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

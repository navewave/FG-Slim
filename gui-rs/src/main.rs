#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend;
mod friendly;
mod pace;
mod questions;
mod screens;
mod theme;
mod widgets;

use backend::{
    copy_folder, game_args, last_scan, spawn_copy_folder, spawn_scan_all, spawn_work, BackendMsg,
    Finished, GameFull,
};
use eframe::egui::{self, ColorImage, TextureHandle, TextureOptions};
use friendly::requires;
use pace::{Pace, Times};
use questions::Answers;
use std::collections::{BTreeSet, HashMap};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::Arc;
use std::time::Instant;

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
    RemoveAllCopies(Vec<String>),
    CopyFolder,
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
    RemoveAllCopies(Vec<String>),
    /// True opens Windows' folder window, false goes back to the default place.
    SetCopyFolder(bool),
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

/// One game in a run.
pub struct Run {
    pub id: String,
    pub name: String,
    /// The changes being made, when trimming.
    pub picked: BTreeSet<String>,
    /// How much there is to do.
    bytes: u64,
    pub result: Option<GameResult>,
}

pub struct Job {
    pub kind: JobKind,
    pub games: Vec<Run>,
    pub index: usize,
    pub detail: String,
    pub began: Instant,
    pub pace: Pace,
}

#[derive(Clone)]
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
}

impl Outcome {
    pub fn before(&self) -> u64 {
        self.games.iter().map(|g| g.before.game).sum()
    }
    pub fn after(&self) -> u64 {
        self.games.iter().map(|g| g.after.game).sum()
    }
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

/// Every part of the safety copy is from before the update, so it can't restore anything.
pub fn copy_useless(g: &GameFull) -> bool {
    g.outdated_backup_bytes > 0 && g.outdated_backup_bytes >= g.backup_bytes
}

/// Carries the difference between two sets of choices over to a third.
fn follow(ids: &mut BTreeSet<String>, old: &BTreeSet<String>, new: &BTreeSet<String>) {
    ids.retain(|id| new.contains(id) || !old.contains(id));
    ids.extend(new.difference(old).cloned());
    drop_orphans(ids);
}

fn by_size(mut list: Vec<GameFull>) -> Vec<GameFull> {
    list.sort_by(|a, b| {
        b.total_bytes
            .cmp(&a.total_bytes)
            .then_with(|| a.name.cmp(&b.name))
    });
    list
}

/// In front of a picture's path: a single pixel in its main colour.
pub const TINT: &str = "tint:";

/// The most common colour of a picture. Black, white and grey only count when there is
/// hardly anything else, since many icons are mostly background.
fn main_color(img: &image::RgbaImage) -> [u8; 3] {
    const HUES: usize = 18;
    // Per hue, and one for grey: weight, then the weighted sum of each channel.
    let mut found = [[0.0_f32; 4]; HUES + 1];
    let mut seen = 0.0;
    for p in img.pixels().filter(|p| p[3] > 128) {
        seen += 1.0;
        let c = [p[0], p[1], p[2]].map(f32::from);
        let (max, min) = (c[0].max(c[1]).max(c[2]), c[0].min(c[1]).min(c[2]));
        let span = max - min;
        let (slot, weight) = if span < 40.0 || span < max * 0.25 {
            (HUES, 1.0)
        } else {
            let hue = if max == c[0] {
                ((c[1] - c[2]) / span).rem_euclid(6.0)
            } else if max == c[1] {
                (c[2] - c[0]) / span + 2.0
            } else {
                (c[0] - c[1]) / span + 4.0
            };
            // Shifted by half a slot, so all reds land together.
            ((hue / 6.0 * HUES as f32 + 0.5) as usize % HUES, span / 255.0)
        };
        found[slot][0] += weight;
        for i in 0..3 {
            found[slot][i + 1] += c[i] * weight;
        }
    }
    let best = found[..HUES].iter().max_by(|a, b| a[0].total_cmp(&b[0])).unwrap();
    let pick = if best[0] > seen * 0.015 { best } else { &found[HUES] };
    let rgb = [1, 2, 3].map(|i| pick[i] / pick[0].max(0.001));
    // Bright enough to stand out from the tile, but never glaring.
    let max = rgb[0].max(rgb[1]).max(rgb[2]).max(1.0);
    rgb.map(|v| (v * max.clamp(120.0, 190.0) / max).round() as u8)
}

fn read_picture(path: &str) -> Option<image::DynamicImage> {
    if let Ok(img) = image::open(path) {
        return Some(img);
    }
    // Some icons hold a PNG without transparency, which the icon reader refuses.
    let bytes = std::fs::read(path).ok()?;
    let at = bytes.windows(8).position(|w| w == b"\x89PNG\r\n\x1a\n")?;
    image::load_from_memory(&bytes[at..]).ok()
}

/// Reads pictures in the background, so scrolling never waits for the disk.
fn spawn_art_loader(ctx: egui::Context) -> (Sender<String>, Receiver<(String, ColorImage)>) {
    let (ask, asked) = mpsc::channel::<String>();
    let (done, ready) = mpsc::channel();
    std::thread::spawn(move || {
        for path in asked {
            let file = path.strip_prefix(TINT).unwrap_or(&path);
            let Some(mut img) = read_picture(file) else { continue };
            if file != path {
                let [r, g, b] = main_color(&img.to_rgba8());
                img = image::RgbaImage::from_pixel(1, 1, image::Rgba([r, g, b, 255])).into();
            }
            // Nothing is ever drawn larger than this.
            let img = if img.width().max(img.height()) > 700 {
                img.thumbnail(700, 700)
            } else {
                img
            };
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
    pub screen: Screen,
    pub games: Vec<GameFull>,
    pub scripts_version: String,
    pub loading: bool,
    pub load_error: Option<String>,
    pub answers: Answers,
    pub show_questions: bool,
    pub skipped: BTreeSet<String>,
    /// Games changed by hand on their own page: what goes, instead of the answers.
    pub custom: HashMap<String, BTreeSet<String>>,
    /// Games whose list of changes is open on the review page.
    pub expanded: BTreeSet<String>,
    pub keep_copy: bool,
    /// Where new safety copies go; empty for inside each game's folder.
    pub copy_folder: String,
    pub copy_folder_error: Option<String>,
    pub copy_folder_busy: bool,
    pub job: Option<Job>,
    pub outcome: Option<Outcome>,
    times: Times,
    pub dialog: Option<Dialog>,
    pub show_details: bool,
    pub act: Option<Act>,
    textures: HashMap<String, Option<TextureHandle>>,
    art_tx: Sender<String>,
    art_rx: Receiver<(String, ColorImage)>,
    started: bool,
    quitting: bool,
}

impl FgSlimApp {
    fn new(cc: &eframe::CreationContext<'_>) -> Self {
        theme::install(&cc.egui_ctx);
        let (tx, rx) = mpsc::channel();
        let answers = Answers::load();
        let library = last_scan().unwrap_or_default();
        let (art_tx, art_rx) = spawn_art_loader(cc.egui_ctx.clone());
        Self {
            tx,
            rx,
            screen: Screen::Library,
            games: by_size(library.games),
            scripts_version: library.version,
            loading: false,
            load_error: None,
            show_questions: !answers.complete(),
            answers,
            skipped: BTreeSet::new(),
            expanded: BTreeSet::new(),
            custom: HashMap::new(),
            keep_copy: true,
            copy_folder: copy_folder(),
            copy_folder_error: None,
            copy_folder_busy: false,
            job: None,
            outcome: None,
            times: Times::load(),
            dialog: None,
            show_details: false,
            act: None,
            textures: HashMap::new(),
            art_tx,
            art_rx,
            started: false,
            quitting: false,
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

    pub fn game(&self, id: &str) -> Option<&GameFull> {
        self.games.iter().find(|g| g.id == id)
    }

    /// What goes from this game: picked by hand if the player did so, else by the answers.
    pub fn chosen(&self, g: &GameFull) -> BTreeSet<String> {
        if let Some(ids) = self.custom.get(&g.id) {
            return ids.clone();
        }
        let ids = preset(g, &self.answers);
        if gain(g, &ids) >= WORTH_IT_BYTES {
            ids
        } else {
            BTreeSet::new()
        }
    }

    /// Same, but nothing for a game that is switched off on the review page.
    /// The page that is open always counts.
    pub fn planned(&self, g: &GameFull) -> BTreeSet<String> {
        match &self.screen {
            Screen::Game(id) if *id == g.id => self.chosen(g),
            _ if self.skipped.contains(&g.id) => BTreeSet::new(),
            _ => self.chosen(g),
        }
    }

    /// Adds or removes one change by hand.
    pub fn toggle(&mut self, g: &GameFull, opt_id: &str) {
        let mut ids = self.chosen(g);
        if !ids.remove(opt_id) {
            ids.insert(opt_id.to_string());
        }
        drop_orphans(&mut ids);
        self.custom.insert(g.id.clone(), ids);
        self.skipped.remove(&g.id);
    }

    /// Changes the answers. Games picked by hand follow only where the new answer
    /// makes a difference, so the other hand-made choices stay.
    pub fn set_answers(&mut self, new: Answers) {
        for g in &self.games {
            if let Some(ids) = self.custom.get_mut(&g.id) {
                follow(ids, &preset(g, &self.answers), &preset(g, &new));
            }
        }
        self.answers = new;
        self.answers.save();
    }

    fn scan(&mut self, ctx: &egui::Context) {
        self.loading = true;
        self.load_error = None;
        spawn_scan_all(self.tx.clone(), ctx.clone());
    }

    /// Begins a run. `games`: id, the changes picked, and the worker's arguments.
    fn start(
        &mut self,
        kind: JobKind,
        games: Vec<(String, BTreeSet<String>, Vec<String>)>,
        ctx: &egui::Context,
    ) {
        self.dialog = None;
        self.outcome = None;
        self.show_details = false;
        let (mut runs, mut work, mut guesses) = (Vec::new(), Vec::new(), Vec::new());
        for (id, picked, args) in games {
            let Some(g) = self.game(&id) else { continue };
            let bytes = match kind {
                JobKind::Slim => gain(g, &picked),
                _ => g.backup_bytes,
            };
            guesses.push((bytes, self.times.get(&time_key(kind, &id), bytes)));
            runs.push(Run { name: g.name.clone(), id, picked, bytes, result: None });
            work.push(args);
        }
        if runs.is_empty() {
            return;
        }
        self.job = Some(Job {
            kind,
            games: runs,
            index: 0,
            detail: "Getting ready".to_string(),
            began: Instant::now(),
            pace: Pace::new(guesses),
        });
        self.screen = Screen::Working;
        spawn_work(work, self.tx.clone(), ctx.clone());
    }

    /// Same, for actions without choices.
    fn start_plain(&mut self, kind: JobKind, ids: Vec<String>, action: &str, ctx: &egui::Context) {
        let games = ids.into_iter().map(|id| {
            let args = game_args(&id, action);
            (id, BTreeSet::new(), args)
        });
        self.start(kind, games.collect(), ctx);
    }

    fn run(&mut self, act: Act, ctx: &egui::Context) {
        // Never start a second operation while one is running.
        let busy = self.job.is_some() || self.loading;
        match act {
            Act::Go(screen) => {
                self.show_details = false;
                self.screen = screen;
            }
            Act::Rescan if !busy => self.scan(ctx),
            Act::Ask(d) => {
                self.copy_folder_error = None;
                self.dialog = Some(d);
            }
            Act::CloseDialog => self.dialog = None,
            Act::Slim(jobs) if !busy => {
                let keep = self.keep_copy;
                let games = jobs.into_iter().map(|(id, _, options)| {
                    let mut args = game_args(&id, "--apply");
                    args.extend(["--options".to_string(), options.join(",")]);
                    if !keep {
                        args.push("--no-backup".to_string());
                    }
                    (id, options.into_iter().collect(), args)
                });
                self.start(JobKind::Slim, games.collect(), ctx);
            }
            Act::Undo(id) if !busy => {
                self.start_plain(JobKind::Undo, vec![id], "--restore", ctx);
            }
            Act::RemoveCopy(id) if !busy => {
                self.start_plain(JobKind::RemoveCopy, vec![id], "--delete-backup", ctx);
            }
            Act::RemoveAllCopies(ids) if !busy => {
                self.start_plain(JobKind::RemoveCopy, ids, "--delete-backup", ctx);
            }
            Act::SetCopyFolder(pick) if !busy && !self.copy_folder_busy => {
                self.copy_folder_busy = true;
                self.copy_folder_error = None;
                spawn_copy_folder(pick, self.tx.clone(), ctx.clone());
            }
            Act::SteamSetup(id) if !busy => {
                self.start_plain(JobKind::SteamSetup, vec![id], "--apply-launch-options", ctx);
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
                BackendMsg::AllScanned(res) => {
                    self.loading = false;
                    match res {
                        Ok(list) => {
                            self.games = by_size(list.games);
                            self.scripts_version = list.version;
                            // Hand-made choices may be about options that are gone now.
                            let games = &self.games;
                            self.custom.retain(|id, ids| {
                                let Some(g) = games.iter().find(|g| g.id == *id) else {
                                    return false;
                                };
                                let had = !ids.is_empty();
                                ids.retain(|p| g.options.iter().any(|o| o.id == *p));
                                drop_orphans(ids);
                                // All done, so the answers apply again.
                                !(had && ids.is_empty())
                            });
                        }
                        Err(e) => self.load_error = Some(e),
                    }
                }
                BackendMsg::Step { index, current, total, message } => {
                    if let Some(j) = &mut self.job {
                        j.index = index;
                        j.detail = message;
                        j.pace.step(current, total, j.began.elapsed().as_secs_f64());
                    }
                }
                BackendMsg::GameDone { index, res } => self.game_done(index, res),
                BackendMsg::AllDone => {
                    if let Some(job) = self.job.take() {
                        self.outcome = Some(Outcome {
                            kind: job.kind,
                            games: job.games.into_iter().filter_map(|r| r.result).collect(),
                        });
                        self.show_details = false;
                        self.screen = Screen::Done;
                    }
                    // Finds what is left to trim now. Nobody has to wait for that.
                    self.scan(ctx);
                }
                BackendMsg::CopyFolder(res) => {
                    self.copy_folder_busy = false;
                    match res {
                        Some(Ok(folder)) => self.copy_folder = folder,
                        Some(Err(e)) => self.copy_folder_error = Some(e),
                        None => {}
                    }
                }
            }
        }
    }

    /// Notes what one game of the run came to, and updates the library to match.
    fn game_done(&mut self, index: usize, res: Result<Finished, String>) {
        let Some(job) = &mut self.job else { return };
        let secs = job.pace.game_done(job.began.elapsed().as_secs_f64());
        job.index = (index + 1).min(job.games.len() - 1);
        job.detail = "Getting ready".to_string();
        let kind = job.kind;
        let Some(run) = job.games.get_mut(index) else { return };
        let g = self.games.iter_mut().find(|g| g.id == run.id);
        let mut result = GameResult {
            id: run.id.clone(),
            name: run.name.clone(),
            before: g.as_ref().map_or(Usage::default(), |g| Usage {
                game: g.total_bytes,
                copy: g.backup_bytes,
            }),
            after: Usage::default(),
            error: None,
        };
        result.after = result.before;
        match res {
            // The worker reports "No ... backup found" as a success.
            Ok(f) if kind == JobKind::Undo && f.summary.starts_with("No ") => {
                result.error = Some(f.summary);
            }
            Ok(f) => {
                result.before = Usage { game: f.old_total_bytes, copy: f.old_backup_bytes };
                result.after = Usage { game: f.new_total_bytes, copy: f.backup_bytes };
                if let Some(g) = g {
                    // Some games count only their main archive, so carry over the difference.
                    g.total_bytes =
                        (g.total_bytes + f.new_total_bytes).saturating_sub(f.old_total_bytes);
                    (g.has_backup, g.backup_bytes) = (f.has_backup, f.backup_bytes);
                    if kind == JobKind::Slim {
                        g.options.retain(|o| !run.picked.contains(&o.id));
                        (g.updated, g.outdated_backup_bytes) = (false, 0);
                    }
                }
                if matches!(kind, JobKind::Slim | JobKind::Undo) && run.bytes > 0 {
                    self.times.put(time_key(kind, &run.id), secs, run.bytes);
                }
            }
            Err(e) => result.error = Some(e),
        }
        run.result = Some(result);
    }
}

fn time_key(kind: JobKind, id: &str) -> String {
    format!("{kind:?}:{id}")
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
            && self.job.is_some()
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_main_colour_ignores_black_and_white_backgrounds() {
        let icon = |other: [u8; 3]| {
            image::RgbaImage::from_fn(10, 10, |x, y| match (x, y) {
                (0..=1, _) => image::Rgba([other[0], other[1], other[2], 255]),
                (2, 0) => image::Rgba([0, 0, 200, 255]),
                (_, 0..=4) => image::Rgba([0, 0, 0, 255]),
                _ => image::Rgba([255, 255, 255, 255]),
            })
        };
        assert_eq!(main_color(&icon([180, 20, 10])), [180, 20, 10]);
        let [r, g, b] = main_color(&image::RgbaImage::from_pixel(4, 4, image::Rgba([9, 9, 9, 255])));
        assert!(r == g && g == b);
    }

    #[test]
    fn a_new_answer_keeps_other_hand_made_choices() {
        let set = |ids: &[&str]| ids.iter().map(|s| s.to_string()).collect::<BTreeSet<_>>();
        // By hand: kept "story" although the answers remove it, and removed "music_off".
        let mut ids = set(&["gallery", "music_off"]);
        follow(&mut ids, &set(&["story", "gallery"]), &set(&["story", "stages"]));
        assert_eq!(ids, set(&["music_off", "stages"]));
    }
}

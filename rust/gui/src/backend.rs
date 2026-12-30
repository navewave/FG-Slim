use crate::update;
use eframe::egui;
use serde::Deserialize;
use std::collections::BTreeMap;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::Sender;
use std::sync::{Arc, Mutex};
use std::thread;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Deserialize)]
pub struct SlimOption {
    pub id: String,
    pub label: String,
    pub description: String,
    pub default: bool,
    #[serde(default = "default_true")]
    pub aggressive: bool,
    pub size_bytes: u64,
    #[allow(dead_code)]
    pub count: u64,
}

#[derive(Debug, Clone, Deserialize)]
pub struct GameFull {
    pub id: String,
    pub name: String,
    pub app_id: String,
    pub installed: bool,
    pub game_dir: String,
    /// Steam's number for the installed version.
    #[serde(default)]
    pub build_id: String,
    /// The day Steam last installed or updated it.
    #[serde(default)]
    pub updated_on: String,
    #[serde(default)]
    pub header_image: String,
    pub launch_options_note: String,
    #[serde(default)]
    pub launch_options_applied: bool,
    pub has_backup: bool,
    pub backup_bytes: u64,
    /// Steam updated the game since it was last trimmed.
    #[serde(default)]
    pub updated: bool,
    #[serde(default)]
    pub last_options: Vec<String>,
    /// The part of the safety copy that no longer fits the updated game.
    #[serde(default)]
    pub outdated_backup_bytes: u64,
    /// Size before the first trim; 0 when that isn't known.
    #[serde(default)]
    pub was_bytes: u64,
    /// What went, with the space each change freed.
    #[serde(default)]
    pub removed: BTreeMap<String, u64>,
    /// The day of the last trim, empty when that isn't known.
    #[serde(default)]
    pub trimmed_on: String,
    /// Some options are hidden because one of FG-Slim's own files is gone.
    #[serde(default)]
    pub missing_dll: bool,
    pub total_bytes: u64,
    #[serde(default)]
    pub notes: String,
    #[serde(default)]
    pub options: Vec<SlimOption>,
}

/// The result of a scan.
#[derive(Debug, Default, Deserialize)]
pub struct Library {
    pub games: Vec<GameFull>,
    /// Version of the game scripts.
    #[serde(default)]
    pub version: String,
    #[serde(default)]
    pub libraries: Vec<GameFolder>,
}

/// A Steam library that is searched for games.
#[derive(Debug, Clone, Deserialize)]
pub struct GameFolder {
    pub path: String,
    /// How many supported games are in it.
    pub games: usize,
    /// Added by the player, so it can be removed again.
    pub added: bool,
}

/// What came out of looking for updates.
#[derive(Debug, Clone, Deserialize)]
pub struct Found {
    /// A newer version of the program.
    pub app: Option<NewApp>,
    /// Newer game scripts are there, for the next time FG-Slim opens.
    pub scripts: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct NewApp {
    pub version: String,
    /// What is new in it, in a sentence or two.
    pub notes: String,
    pub size: u64,
}

#[derive(Debug, Deserialize)]
#[serde(tag = "type")]
enum ScanEvent {
    #[serde(rename = "game")]
    Game { total: usize, game: Box<GameFull> },
    #[serde(rename = "library")]
    Library(Library),
}

#[derive(Debug, Deserialize)]
#[serde(tag = "type")]
enum StreamEvent {
    #[serde(rename = "progress")]
    Progress {
        #[serde(flatten)]
        at: Progress,
    },
    #[serde(rename = "done")]
    Done(Finished),
    #[serde(rename = "error")]
    Error { error: String },
}

/// How far the worker is with a game.
#[derive(Debug, Clone, Default, Deserialize)]
pub struct Progress {
    pub current: u64,
    pub total: u64,
    pub message: String,
    /// The changes being made right now.
    #[serde(default)]
    pub now: Vec<String>,
    /// How far those are, when that isn't simply `current` of `total`.
    #[serde(default)]
    pub part: Option<f64>,
    /// How far the whole game is, if it can tell.
    #[serde(default)]
    pub whole: Option<f64>,
    #[serde(default)]
    pub done: Vec<String>,
}

/// What the worker reports about one finished game.
#[derive(Debug, Clone, Deserialize)]
pub struct Finished {
    pub summary: String,
    pub new_total_bytes: u64,
    pub has_backup: bool,
    pub backup_bytes: u64,
    #[serde(default)]
    pub old_total_bytes: u64,
    #[serde(default)]
    pub old_backup_bytes: u64,
    /// After a trim: Steam already has the launch option, so it doesn't have to restart.
    #[serde(default)]
    pub launch_options_applied: bool,
}

pub enum BackendMsg {
    AllScanned(Result<Library, String>),
    /// One game of a scan that is still going.
    GameScanned { total: usize, game: Box<GameFull> },
    Step {
        index: usize,
        at: Progress,
    },
    GameDone {
        index: usize,
        res: Result<Finished, String>,
    },
    AllDone,
    /// The new place for safety copies, or None when the player closed the folder window.
    CopyFolder(Option<Result<String, String>>),
    /// All game folders after a change, or None when the folder window was closed.
    GameFolders(Option<Result<Vec<GameFolder>, String>>),
    Update(Result<Found, String>),
    /// How much of a new version is there, out of how much.
    Fetched(u64, u64),
    /// The new version is in place and was opened, or why not. None when it was cancelled.
    Installed(Option<Result<(), String>>),
}

/// Where the settings and everything remembered are. The same folder as in scan_cache.py.
pub fn data_dir() -> Option<PathBuf> {
    let set = |name| std::env::var_os(name).filter(|v| !v.is_empty()).map(PathBuf::from);
    let base = set("LOCALAPPDATA")
        .or_else(|| set("XDG_DATA_HOME"))
        .or_else(|| set("HOME").map(|h| h.join(".local/share")))?;
    Some(base.join("FG-Slim"))
}

fn data_file(name: &str) -> Option<String> {
    std::fs::read_to_string(data_dir()?.join(name)).ok()
}

fn settings() -> serde_json::Value {
    data_file("settings.json")
        .and_then(|t| serde_json::from_str(&t).ok())
        .filter(serde_json::Value::is_object)
        .unwrap_or_else(|| serde_json::json!({}))
}

/// Where new safety copies go; empty for inside each game's folder.
pub fn copy_folder() -> String {
    settings()["copy_folder"].as_str().unwrap_or_default().to_owned()
}

/// Off unless the player turned it on.
pub fn keep_copy() -> bool {
    settings()["keep_copy"].as_bool().unwrap_or(false)
}

/// Look for updates when FG-Slim opens. On unless the player turned it off.
pub fn auto_update() -> bool {
    settings()["auto_update"].as_bool().unwrap_or(true)
}

/// Failing to save only means the choice is forgotten next time.
pub fn save_choice(name: &str, on: bool) {
    let Some(dir) = data_dir() else { return };
    let mut all = settings();
    all[name] = on.into();
    let _ = std::fs::create_dir_all(&dir);
    let _ = std::fs::write(dir.join("settings.json"), all.to_string());
}

/// Runs the worker for a single answer.
fn ask_worker(args: &[&str]) -> Result<serde_json::Value, String> {
    let args: Vec<String> = args.iter().map(|a| a.to_string()).collect();
    let out = make_command(&args)?.output().map_err(|e| e.to_string())?;
    let v: serde_json::Value = serde_json::from_slice(out.stdout.trim_ascii())
        .map_err(|_| "Something went wrong. Try again.".to_string())?;
    match v["error"].as_str() {
        Some(e) => Err(e.to_owned()),
        None => Ok(v),
    }
}

fn pick_folder(title: &str) -> Option<String> {
    let folder = rfd::FileDialog::new().set_title(title).pick_folder()?;
    Some(folder.to_string_lossy().into_owned())
}

/// Lets the player pick a folder for new safety copies, or goes back to the default.
pub fn spawn_copy_folder(pick: bool, tx: Sender<BackendMsg>, ctx: egui::Context) {
    thread::spawn(move || {
        let chosen = if pick {
            pick_folder("Where should safety copies go?")
        } else {
            Some(String::new())
        };
        let res = chosen.map(|folder| {
            let v = ask_worker(&["--set-copy-folder", &folder, "--json"])?;
            Ok(v["copy_folder"].as_str().unwrap_or_default().to_owned())
        });
        let _ = tx.send(BackendMsg::CopyFolder(res));
        ctx.request_repaint();
    });
}

/// Stops looking for games in `remove`, or lets the player pick a folder to add.
pub fn spawn_game_folder(remove: Option<String>, tx: Sender<BackendMsg>, ctx: egui::Context) {
    thread::spawn(move || {
        let (flag, folder) = match remove {
            Some(f) => ("--remove-library", Some(f)),
            None => ("--add-library", pick_folder("Which Steam folder has the game in it?")),
        };
        let res = folder.map(|f| {
            let mut v = ask_worker(&[flag, &f, "--json"])?;
            serde_json::from_value(v["libraries"].take()).map_err(|e| e.to_string())
        });
        let _ = tx.send(BackendMsg::GameFolders(res));
        ctx.request_repaint();
    });
}

pub fn spawn_update_check(tx: Sender<BackendMsg>, ctx: egui::Context) {
    thread::spawn(move || {
        let mut args = vec!["--check-update", update::VERSION, "--json"];
        if can_update() {
            args.push("--get-scripts");
        }
        let res = ask_worker(&args)
            .and_then(|v| serde_json::from_value(v).map_err(|e| e.to_string()));
        let _ = tx.send(BackendMsg::Update(res));
        ctx.request_repaint();
    });
}

/// The folder with the program's files, and whether FG-Slim may replace them.
fn home() -> Option<PathBuf> {
    find_worker_cmd().ok().map(|w| w.2)
}

pub fn can_update() -> bool {
    cfg!(feature = "shots") && std::env::var_os("FG_OWN").is_some()
        || home().is_some_and(|h| update::own_install(&h))
}

/// Clears up after the last update, without holding anything up.
pub fn spawn_tidy() {
    if let (Some(home), Ok(exe)) = (home(), std::env::current_exe()) {
        // An unfinished update has to be undone before the worker is needed.
        if home.join(".update/new").join(update::EXE).exists() {
            update::tidy(&home, &exe);
        } else {
            thread::spawn(move || update::tidy(&home, &exe));
        }
    }
}

fn fetch_app(home: &Path, stop: &Arc<AtomicBool>, tx: &Sender<BackendMsg>, ctx: &egui::Context) -> Result<bool, String> {
    let args = ["--get-app".to_owned(), update::VERSION.to_owned(), home.to_string_lossy().into_owned()];
    let mut child = make_command(&args)?.stderr(Stdio::null()).spawn().map_err(|e| e.to_string())?;
    let stdout = child.stdout.take().ok_or("Missing stdout pipe")?;
    // Cancelling works at any time, also while nothing comes in.
    let child = Arc::new(Mutex::new(Some(child)));
    let (theirs, wanted) = (child.clone(), stop.clone());
    thread::spawn(move || loop {
        thread::sleep(std::time::Duration::from_millis(100));
        let Ok(mut c) = theirs.lock() else { return };
        let Some(c) = c.as_mut() else { return };
        if wanted.load(Ordering::Relaxed) {
            let _ = c.kill();
            return;
        }
    });
    let mut res = Err("The update stopped early. Try again.".to_string());
    for line in BufReader::new(stdout).lines().map_while(Result::ok) {
        let v: serde_json::Value = serde_json::from_str(line.trim()).unwrap_or_default();
        match v["type"].as_str() {
            Some("progress") => {
                let n = |k: &str| v[k].as_u64().unwrap_or(0);
                let _ = tx.send(BackendMsg::Fetched(n("current"), n("total")));
                ctx.request_repaint();
            }
            Some("done") => res = Ok(true),
            Some("error") => res = Err(v["error"].as_str().unwrap_or_default().to_owned()),
            _ => {}
        }
    }
    // Its Python has to be closed before it can be replaced.
    if let Some(mut c) = child.lock().ok().and_then(|mut c| c.take()) {
        let _ = c.wait();
    }
    if stop.load(Ordering::Relaxed) {
        let _ = std::fs::remove_dir_all(home.join(".update"));
        return Ok(false);
    }
    res
}

/// Downloads the new version, puts it in place and opens it. `stop` cancels the download.
pub fn spawn_app_update(stop: Arc<AtomicBool>, tx: Sender<BackendMsg>, ctx: egui::Context) {
    thread::spawn(move || {
        let all = || -> Result<bool, String> {
            let home = home().ok_or("FG-Slim's other files are missing.")?;
            let exe = std::env::current_exe().map_err(|e| e.to_string())?;
            if !fetch_app(&home, &stop, &tx, &ctx)? {
                return Ok(false);
            }
            update::install(&home, &exe)?;
            Command::new(&exe)
                .current_dir(&home)
                .spawn()
                .map_err(|e| format!("The new version is in place, but didn't open. Open FG-Slim again. ({e})"))?;
            Ok(true)
        };
        let res = match all() {
            Ok(true) => Some(Ok(())),
            Ok(false) => None,
            Err(e) => Some(Err(e)),
        };
        let _ = tx.send(BackendMsg::Installed(res));
        ctx.request_repaint();
    });
}

/// The library as it was at the end of the last scan, for showing something right away.
pub fn last_scan() -> Option<Library> {
    let text = data_file("last_scan.json")?;
    serde_json::from_str(&text).ok()
}

fn find_worker_cmd() -> Result<(String, Vec<String>, PathBuf), String> {
    let exe = std::env::current_exe().map_err(|e| format!("Failed to get exe path: {e}"))?;
    let exe_dir = exe
        .parent()
        .ok_or_else(|| "Cannot resolve exe directory".to_string())?;

    for cand_dir in [
        Some(exe_dir.to_path_buf()),
        exe_dir.parent().map(|p| p.to_path_buf()),
        exe_dir.parent().and_then(|p| p.parent()).map(|p| p.to_path_buf()),
        std::env::current_dir().ok(),
    ]
    .into_iter()
    .flatten()
    {
        let script = cand_dir.join("main.py");
        if script.is_file() {
            // The ready-to-use zip brings its own Python; a build from source uses the installed one.
            let own = cand_dir.join(update::PYTHON);
            let installed = if cfg!(windows) { "python" } else { "python3" };
            let python = if own.is_file() { own.to_string_lossy().into_owned() } else { installed.into() };
            return Ok((
                python,
                vec![script.to_string_lossy().into_owned()],
                cand_dir,
            ));
        }
    }

    Err("FG-Slim's other files are missing. If you opened it from inside a zip, extract the whole \
         folder first."
        .to_string())
}

/// Steam makes everything opened from it load Steam's own libraries, which other programs
/// complain about or don't start with.
fn leave_steam(cmd: &mut Command) {
    if cfg!(not(windows)) {
        cmd.env_remove("LD_PRELOAD").env_remove("LD_LIBRARY_PATH");
        // Only FG-Slim's own Python and packages, whatever else is set up.
        cmd.env_remove("PYTHONHOME").env_remove("PYTHONPATH").env("PYTHONNOUSERSITE", "1");
    }
}

/// Whether FG-Slim closes when Steam does. On Windows it never does.
pub fn opened_from_steam() -> bool {
    cfg!(not(windows))
        && ["SteamGameId", "GAMESCOPE_WAYLAND_DISPLAY"]
            .iter()
            .any(|v| std::env::var_os(v).is_some_and(|v| !v.is_empty()))
}

/// Opens a folder, a web page or something in Steam.
pub fn open(what: &str) {
    let mut cmd = Command::new(if cfg!(windows) { "explorer" } else { "xdg-open" });
    leave_steam(&mut cmd);
    if let Ok(mut c) = cmd.arg(what).stdout(Stdio::null()).stderr(Stdio::null()).spawn() {
        // Whoever starts a program on Linux has to notice when it ends.
        thread::spawn(move || c.wait());
    }
}

fn make_command(extra_args: &[String]) -> Result<Command, String> {
    let (prog, mut base_args, cwd) = find_worker_cmd()?;
    let pack = update::pack(&cwd);
    if let Some(p) = &pack {
        base_args = vec![p.join("main.py").to_string_lossy().into_owned()];
    }
    base_args.extend(extra_args.iter().cloned());
    let mut cmd = Command::new(prog);
    leave_steam(&mut cmd);
    if pack.is_some() {
        cmd.env("FG_SLIM_HOME", &cwd);
    }
    cmd.args(base_args)
        .current_dir(cwd)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    Ok(cmd)
}

/// Checks every game, passing on each one as soon as it is ready.
fn scan_all(tx: &Sender<BackendMsg>, ctx: &egui::Context) -> Result<Library, String> {
    let args = ["--scan-all", "--json", "--stream"].map(str::to_owned);
    let mut child = make_command(&args)?
        .spawn()
        .map_err(|e| format!("Failed to launch backend: {e}"))?;
    let stdout = child.stdout.take().ok_or("Missing stdout pipe")?;
    let mut library = None;
    for line in BufReader::new(stdout).lines().map_while(Result::ok) {
        match serde_json::from_str(line.trim()) {
            Ok(ScanEvent::Game { total, game }) => {
                let _ = tx.send(BackendMsg::GameScanned { total, game });
                ctx.request_repaint();
            }
            Ok(ScanEvent::Library(l)) => library = Some(l),
            Err(_) => {}
        }
    }
    let out = child.wait_with_output().map_err(|e| format!("Wait failed: {e}"))?;
    library.ok_or_else(|| {
        let err = String::from_utf8_lossy(&out.stderr);
        match err.trim().lines().last() {
            Some(last) => last.to_string(),
            None => format!("The check stopped early ({}).", out.status),
        }
    })
}

pub fn spawn_scan_all(tx: Sender<BackendMsg>, ctx: egui::Context) {
    thread::spawn(move || {
        let mut res = scan_all(&tx, &ctx);
        if res.is_err() {
            // Updated scripts that don't work may never be in the way.
            if let Some(pack) = update::drop_pack() {
                res = scan_all(&tx, &ctx);
                if res.is_ok() {
                    update::mark_bad(&pack);
                }
            }
        }
        let _ = tx.send(BackendMsg::AllScanned(res));
        ctx.request_repaint();
    });
}

fn run_worker<F>(args: &[String], mut on_progress: F) -> Result<Finished, String>
where
    F: FnMut(Progress),
{
    let mut child = make_command(args)?
        .spawn()
        .map_err(|e| format!("Failed to start operation: {e}"))?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "Missing stdout pipe".to_string())?;
    let reader = BufReader::new(stdout);
    let mut final_res: Option<Result<Finished, String>> = None;

    for line in reader.lines() {
        let line = match line {
            Ok(l) => l,
            Err(e) => {
                final_res = Some(Err(format!("Read error: {e}")));
                break;
            }
        };
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        if let Ok(ev) = serde_json::from_str::<StreamEvent>(trimmed) {
            match ev {
                StreamEvent::Progress { at } => on_progress(at),
                StreamEvent::Done(res) => final_res = Some(Ok(res)),
                StreamEvent::Error { error } => {
                    final_res = Some(Err(error));
                }
            }
        }
    }

    let status = child.wait().map_err(|e| format!("Wait failed: {e}"))?;
    if let Some(r) = final_res {
        return r;
    }
    if !status.success() {
        let mut err_s = String::new();
        if let Some(mut se) = child.stderr.take() {
            let _ = std::io::Read::read_to_string(&mut se, &mut err_s);
        }
        return Err(format!("Operation failed ({status}): {}", err_s.trim()));
    }
    Err("Operation finished without result payload.".to_string())
}

pub fn game_args(id: &str, action: &str) -> Vec<String> {
    ["--game", id, "--json", action].map(str::to_owned).to_vec()
}

/// Runs the worker once per list of arguments, one after the other.
pub fn spawn_work(work: Vec<Vec<String>>, tx: Sender<BackendMsg>, ctx: egui::Context) {
    thread::spawn(move || {
        for (index, args) in work.iter().enumerate() {
            let res = run_worker(args, |at| {
                let _ = tx.send(BackendMsg::Step { index, at });
                // These come many times a second, and drawing each one would be wasteful.
                ctx.request_repaint_after(std::time::Duration::from_millis(120));
            });
            let _ = tx.send(BackendMsg::GameDone { index, res });
            ctx.request_repaint();
        }
        let _ = tx.send(BackendMsg::AllDone);
        ctx.request_repaint();
    });
}

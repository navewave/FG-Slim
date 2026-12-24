use eframe::egui;
use serde::Deserialize;
use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::mpsc::Sender;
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
    #[serde(default)]
    pub header_image: String,
    #[serde(default)]
    pub icon_image: String,
    /// Portrait library art.
    #[serde(default)]
    pub cover_image: String,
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
    /// Some options are hidden because they need a file FG-Slim can't include.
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
}

#[derive(Debug, Deserialize)]
#[serde(tag = "type")]
enum StreamEvent {
    #[serde(rename = "progress")]
    Progress {
        current: u64,
        total: u64,
        message: String,
    },
    #[serde(rename = "done")]
    Done(Finished),
    #[serde(rename = "error")]
    Error { error: String },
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
}

pub enum BackendMsg {
    AllScanned(Result<Library, String>),
    Step {
        index: usize,
        current: u64,
        total: u64,
        message: String,
    },
    GameDone {
        index: usize,
        res: Result<Finished, String>,
    },
    AllDone,
    /// The new place for safety copies, or None when the player closed the folder window.
    CopyFolder(Option<Result<String, String>>),
}

fn data_file(name: &str) -> Option<String> {
    let dir = std::env::var_os("LOCALAPPDATA")?;
    std::fs::read_to_string(PathBuf::from(dir).join("FG-Slim").join(name)).ok()
}

/// Where new safety copies go; empty for inside each game's folder.
pub fn copy_folder() -> String {
    data_file("settings.json")
        .and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok())
        .and_then(|v| v["copy_folder"].as_str().map(str::to_owned))
        .unwrap_or_default()
}

/// Lets the player pick a folder for new safety copies, or goes back to the default.
pub fn spawn_copy_folder(pick: bool, tx: Sender<BackendMsg>, ctx: egui::Context) {
    thread::spawn(move || {
        let chosen = if pick {
            rfd::FileDialog::new()
                .set_title("Where should safety copies go?")
                .pick_folder()
                .map(|p| p.to_string_lossy().into_owned())
        } else {
            Some(String::new())
        };
        let res = chosen.map(|folder| {
            let args = ["--set-copy-folder".to_string(), folder, "--json".to_string()];
            let out = make_command(&args)?.output().map_err(|e| e.to_string())?;
            let text = String::from_utf8_lossy(&out.stdout);
            let v: serde_json::Value = serde_json::from_str(text.trim())
                .map_err(|_| "The setting couldn't be saved.".to_string())?;
            match (v["copy_folder"].as_str(), v["error"].as_str()) {
                (Some(f), _) => Ok(f.to_owned()),
                (_, e) => Err(e.unwrap_or("The setting couldn't be saved.").to_owned()),
            }
        });
        let _ = tx.send(BackendMsg::CopyFolder(res));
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
            let own = cand_dir.join("python").join("python.exe");
            let python = if own.is_file() { own.to_string_lossy().into_owned() } else { "python".into() };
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

fn make_command(extra_args: &[String]) -> Result<Command, String> {
    let (prog, mut base_args, cwd) = find_worker_cmd()?;
    base_args.extend(extra_args.iter().cloned());
    let mut cmd = Command::new(prog);
    cmd.args(base_args)
        .current_dir(cwd)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    Ok(cmd)
}

pub fn spawn_scan_all(tx: Sender<BackendMsg>, ctx: egui::Context) {
    thread::spawn(move || {
        let args = vec!["--scan-all".to_string(), "--json".to_string()];
        let res = (|| -> Result<Library, String> {
            let out = make_command(&args)?
                .output()
                .map_err(|e| format!("Failed to launch backend: {e}"))?;
            if !out.status.success() {
                let err = String::from_utf8_lossy(&out.stderr);
                return Err(format!("Backend exited {}: {}", out.status, err.trim()));
            }
            let stdout = String::from_utf8_lossy(&out.stdout);
            serde_json::from_str(stdout.trim())
                .map_err(|e| format!("Invalid JSON from --scan-all: {e}\n{stdout}"))
        })();
        let _ = tx.send(BackendMsg::AllScanned(res));
        ctx.request_repaint();
    });
}

fn run_worker<F>(args: &[String], mut on_progress: F) -> Result<Finished, String>
where
    F: FnMut(u64, u64, String),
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
                StreamEvent::Progress {
                    current,
                    total,
                    message,
                } => on_progress(current, total, message),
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
            let res = run_worker(args, |current, total, message| {
                let _ = tx.send(BackendMsg::Step { index, current, total, message });
                ctx.request_repaint();
            });
            let _ = tx.send(BackendMsg::GameDone { index, res });
            ctx.request_repaint();
        }
        let _ = tx.send(BackendMsg::AllDone);
        ctx.request_repaint();
    });
}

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

#[derive(Debug, Clone, Deserialize)]
pub struct ScanPayload {
    pub name: String,
    pub total_bytes: u64,
    pub notes: String,
    #[serde(default)]
    pub launch_options_applied: bool,
    pub has_backup: bool,
    pub backup_bytes: u64,
    pub options: Vec<SlimOption>,
}

#[derive(Debug, Deserialize)]
struct ScanAllPayload {
    games: Vec<GameFull>,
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
    Done {
        summary: String,
        new_total_bytes: u64,
        has_backup: bool,
        backup_bytes: u64,
    },
    #[serde(rename = "error")]
    Error { error: String },
}

pub enum BackendMsg {
    AllScanned(Result<Vec<GameFull>, String>),
    ScanLoaded {
        game_id: String,
        res: Result<ScanPayload, String>,
    },
    Progress {
        current: u64,
        total: u64,
        message: String,
    },
    OpDone {
        game_id: String,
        res: Result<(String, u64, bool, u64), String>,
    },
    BatchProgress {
        game_index: usize,
        game_total: usize,
        game_name: String,
        current: u64,
        total: u64,
        message: String,
    },
    BatchDone {
        summaries: Vec<String>,
        errors: Vec<String>,
    },
}

/// The library as it was at the end of the last scan, for showing something right away.
pub fn last_scan() -> Option<Vec<GameFull>> {
    let dir = std::env::var_os("LOCALAPPDATA")?;
    let path = PathBuf::from(dir).join("FG-Slim").join("last_scan.json");
    let text = std::fs::read_to_string(path).ok()?;
    let parsed: ScanAllPayload = serde_json::from_str(&text).ok()?;
    Some(parsed.games)
}

fn find_worker_cmd() -> Result<(String, Vec<String>, PathBuf), String> {
    let exe = std::env::current_exe().map_err(|e| format!("Failed to get exe path: {e}"))?;
    let exe_dir = exe
        .parent()
        .ok_or_else(|| "Cannot resolve exe directory".to_string())?;

    let bundled = exe_dir.join("fg-slim-worker.exe");
    if bundled.is_file() {
        return Ok((
            bundled.to_string_lossy().into_owned(),
            vec![],
            exe_dir.to_path_buf(),
        ));
    }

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
            return Ok((
                "python".to_string(),
                vec![script.to_string_lossy().into_owned()],
                cand_dir,
            ));
        }
    }

    Err("Could not locate fg-slim-worker.exe or main.py next to FG-Slim.exe".to_string())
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
        let res = (|| -> Result<Vec<GameFull>, String> {
            let out = make_command(&args)?
                .output()
                .map_err(|e| format!("Failed to launch backend: {e}"))?;
            if !out.status.success() {
                let err = String::from_utf8_lossy(&out.stderr);
                return Err(format!("Backend exited {}: {}", out.status, err.trim()));
            }
            let stdout = String::from_utf8_lossy(&out.stdout);
            let parsed: ScanAllPayload = serde_json::from_str(stdout.trim())
                .map_err(|e| format!("Invalid JSON from --scan-all: {e}\n{stdout}"))?;
            Ok(parsed.games)
        })();
        let _ = tx.send(BackendMsg::AllScanned(res));
        ctx.request_repaint();
    });
}

pub fn spawn_scan(game_id: String, tx: Sender<BackendMsg>, ctx: egui::Context) {
    thread::spawn(move || {
        let args = vec![
            "--game".to_string(),
            game_id.clone(),
            "--scan".to_string(),
            "--json".to_string(),
        ];
        let res = (|| -> Result<ScanPayload, String> {
            let out = make_command(&args)?
                .output()
                .map_err(|e| format!("Failed to launch scan: {e}"))?;
            if !out.status.success() {
                let err = String::from_utf8_lossy(&out.stderr);
                let stdout = String::from_utf8_lossy(&out.stdout);
                return Err(format!("Scan failed: {} {}", stdout.trim(), err.trim()));
            }
            let stdout = String::from_utf8_lossy(&out.stdout);
            serde_json::from_str::<ScanPayload>(stdout.trim())
                .map_err(|e| format!("Invalid JSON from --scan: {e}\n{stdout}"))
        })();
        let _ = tx.send(BackendMsg::ScanLoaded { game_id, res });
        ctx.request_repaint();
    });
}

fn run_stream_op_sync<F>(args: &[String], mut on_progress: F) -> Result<(String, u64, bool, u64), String>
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
    let mut final_res: Option<Result<(String, u64, bool, u64), String>> = None;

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
                StreamEvent::Done {
                    summary,
                    new_total_bytes,
                    has_backup,
                    backup_bytes,
                } => {
                    final_res = Some(Ok((summary, new_total_bytes, has_backup, backup_bytes)));
                }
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

fn spawn_stream_op(
    game_id: String,
    args: Vec<String>,
    tx: Sender<BackendMsg>,
    ctx: egui::Context,
) {
    thread::spawn(move || {
        let tx_prog = tx.clone();
        let ctx_prog = ctx.clone();
        let res = run_stream_op_sync(&args, |current, total, message| {
            let _ = tx_prog.send(BackendMsg::Progress {
                current,
                total,
                message,
            });
            ctx_prog.request_repaint();
        });
        let _ = tx.send(BackendMsg::OpDone { game_id, res });
        ctx.request_repaint();
    });
}

pub fn spawn_apply(
    game_id: String,
    options: Vec<String>,
    keep_backup: bool,
    tx: Sender<BackendMsg>,
    ctx: egui::Context,
) {
    let mut args = vec![
        "--game".to_string(),
        game_id.clone(),
        "--apply".to_string(),
        "--options".to_string(),
        options.join(","),
        "--json".to_string(),
    ];
    if !keep_backup {
        args.push("--no-backup".to_string());
    }
    spawn_stream_op(game_id, args, tx, ctx);
}

pub fn spawn_batch_apply(
    jobs: Vec<(String, String, Vec<String>)>,
    keep_backup: bool,
    tx: Sender<BackendMsg>,
    ctx: egui::Context,
) {
    thread::spawn(move || {
        let game_total = jobs.len();
        let mut summaries = Vec::new();
        let mut errors = Vec::new();

        for (idx, (game_id, game_name, options)) in jobs.into_iter().enumerate() {
            let mut args = vec![
                "--game".to_string(),
                game_id,
                "--apply".to_string(),
                "--options".to_string(),
                options.join(","),
                "--json".to_string(),
            ];
            if !keep_backup {
                args.push("--no-backup".to_string());
            }
            let _ = tx.send(BackendMsg::BatchProgress {
                game_index: idx + 1,
                game_total,
                game_name: game_name.clone(),
                current: 0,
                total: 1,
                message: format!("Starting {game_name}..."),
            });
            ctx.request_repaint();

            let tx_p = tx.clone();
            let ctx_p = ctx.clone();
            let gname_p = game_name.clone();
            match run_stream_op_sync(&args, |current, total, message| {
                let _ = tx_p.send(BackendMsg::BatchProgress {
                    game_index: idx + 1,
                    game_total,
                    game_name: gname_p.clone(),
                    current,
                    total,
                    message,
                });
                ctx_p.request_repaint();
            }) {
                Ok((summary, _, _, _)) => summaries.push(summary),
                Err(e) => errors.push(format!("{game_name}: {e}")),
            }
        }

        let _ = tx.send(BackendMsg::BatchDone { summaries, errors });
        ctx.request_repaint();
    });
}

pub fn spawn_restore(game_id: String, tx: Sender<BackendMsg>, ctx: egui::Context) {
    let args = vec![
        "--game".to_string(),
        game_id.clone(),
        "--restore".to_string(),
        "--json".to_string(),
    ];
    spawn_stream_op(game_id, args, tx, ctx);
}

pub fn spawn_delete_backup(game_id: String, tx: Sender<BackendMsg>, ctx: egui::Context) {
    let args = vec![
        "--game".to_string(),
        game_id.clone(),
        "--delete-backup".to_string(),
        "--json".to_string(),
    ];
    spawn_stream_op(game_id, args, tx, ctx);
}

pub fn spawn_apply_launch_options(game_id: String, tx: Sender<BackendMsg>, ctx: egui::Context) {
    let args = vec![
        "--game".to_string(),
        game_id.clone(),
        "--apply-launch-options".to_string(),
        "--json".to_string(),
    ];
    spawn_stream_op(game_id, args, tx, ctx);
}

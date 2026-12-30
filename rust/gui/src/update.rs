//! Keeping FG-Slim up to date: which game scripts to use, and putting a new version in place.
//!
//! The worker downloads and verifies everything (fg_slim/core/updates.py). Replacing the program
//! happens here, because the worker's own Python is among the files that get replaced.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::thread;
use std::time::Duration;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");
pub const PAGE: &str = "https://github.com/navewave/FG-Slim/releases";

pub const EXE: &str = if cfg!(windows) { "FG-Slim.exe" } else { "FG-Slim" };
/// The Python that comes along.
pub const PYTHON: &str = if cfg!(windows) { "python/python.exe" } else { "python/bin/python3" };
/// In a pack of scripts that didn't work, so it isn't used again.
const BAD: &str = "bad";

/// The scripts in use. Decided once, so they never change while FG-Slim is open.
static PACK: Mutex<Option<Option<PathBuf>>> = Mutex::new(None);

pub fn number(version: &str) -> [u64; 3] {
    let mut out = [0; 3];
    let parts = version.split(|c: char| !c.is_ascii_digit()).filter(|p| !p.is_empty());
    for (to, part) in out.iter_mut().zip(parts) {
        *to = part.parse().unwrap_or(0);
    }
    out
}

/// A copy from the ready-to-use zip. One built from source is updated with git instead.
pub fn own_install(home: &Path) -> bool {
    home.join(PYTHON).is_file() && !home.join(".git").exists()
}

fn packs() -> Option<PathBuf> {
    Some(crate::backend::data_dir()?.join("scripts"))
}

/// The version that came with the program.
fn bundled(home: &Path) -> Option<[u64; 3]> {
    let text = fs::read_to_string(home.join("fg_slim").join("__init__.py")).ok()?;
    let line = text.lines().find(|l| l.starts_with("__version__"))?;
    Some(number(line))
}

/// The newest scripts in `packs`, if they are newer than the program's own.
fn newest(packs: &Path, home: &Path, app: &str) -> Option<PathBuf> {
    let own = bundled(home)?;
    let usable = |p: &PathBuf| {
        // Without this file, nobody knows which program the pack is for.
        let needs = fs::read_to_string(p.join("needs_app")).ok();
        p.join("main.py").is_file()
            && !p.join(BAD).exists()
            && needs.is_some_and(|n| number(&n) <= number(app))
    };
    fs::read_dir(packs)
        .ok()?
        .flatten()
        .filter_map(|e| {
            let name = e.file_name().into_string().ok()?;
            let plain = name.starts_with(|c: char| c.is_ascii_digit());
            (plain && number(&name) > own).then(|| (number(&name), e.path()))
        })
        .filter(|(_, p)| usable(p))
        .max()
        .map(|(_, p)| p)
}

/// Updated scripts to use instead of the ones in `home`.
pub fn pack(home: &Path) -> Option<PathBuf> {
    let mut chosen = PACK.lock().ok()?;
    chosen
        .get_or_insert_with(|| {
            if own_install(home) { newest(&packs()?, home, VERSION) } else { None }
        })
        .clone()
}

/// Goes back to the scripts that came with the program. Returns the ones that were in use.
pub fn drop_pack() -> Option<PathBuf> {
    PACK.lock().ok()?.replace(None).flatten()
}

pub fn mark_bad(pack: &Path) {
    let _ = fs::write(pack.join(BAD), "");
}

/// Antivirus programs can hold on to new files for a moment.
fn rename(from: &Path, to: &Path) -> io::Result<()> {
    let mut left = 10;
    loop {
        match fs::rename(from, to) {
            Err(e) if left > 0 && e.kind() == io::ErrorKind::PermissionDenied => {
                left -= 1;
                thread::sleep(Duration::from_millis(200));
            }
            res => return res,
        }
    }
}

/// Where a file or folder of the zip goes. The program may have been given another name.
fn place(home: &Path, exe: &Path, name: &str) -> PathBuf {
    if name == EXE { exe.to_owned() } else { home.join(name) }
}

fn names(folder: &Path) -> io::Result<Vec<String>> {
    let mut all = Vec::new();
    for e in fs::read_dir(folder)? {
        all.push(e?.file_name().to_string_lossy().into_owned());
    }
    // The program itself comes last: until then, the old one can still put everything back.
    all.sort_by_key(|n| n == EXE);
    Ok(all)
}

/// Moves the new files from `home`/.update/new into place. Either all of them, or none.
pub fn install(home: &Path, exe: &Path) -> Result<(), String> {
    let (new, old) = (home.join(".update/new"), home.join(".update/old"));
    let swap = || -> io::Result<()> {
        fs::create_dir_all(&old)?;
        for name in names(&new)? {
            let at = place(home, exe, &name);
            if at.exists() {
                rename(&at, &old.join(&name))?;
            }
            rename(&new.join(&name), &at)?;
        }
        Ok(())
    };
    if let Err(e) = swap() {
        put_back(home, exe);
        return Err(format!(
            "The new version couldn't be put in place, so nothing was changed. Close other programs \
             that use the FG-Slim folder and try again. ({e})"
        ));
    }
    keep_tools(&old.join("tools"), &home.join("tools"));
    Ok(())
}

/// Files that players put in the tools folder themselves.
fn keep_tools(old: &Path, now: &Path) {
    for e in fs::read_dir(old).into_iter().flatten().flatten() {
        let to = now.join(e.file_name());
        if e.path().is_file() && !to.exists() {
            let _ = fs::copy(e.path(), to);
        }
    }
}

/// Undoes an unfinished `install`.
fn put_back(home: &Path, exe: &Path) {
    let (new, old) = (home.join(".update/new"), home.join(".update/old"));
    for name in names(&old).unwrap_or_default().iter().rev() {
        let at = place(home, exe, name);
        if at.exists() && rename(&at, &new.join(name)).is_err() {
            continue;
        }
        let _ = rename(&old.join(name), &at);
    }
}

/// Clears up after an update. `exe` is this program, so an update that got as far as
/// replacing it is complete, and any other one is undone.
pub fn tidy(home: &Path, exe: &Path) {
    let work = home.join(".update");
    if !work.join("old").is_dir() {
        return;
    }
    if work.join("new").join(EXE).exists() {
        put_back(home, exe);
        // Something is still stuck in there, and it may be the only copy.
        if names(&work.join("old")).map_or(true, |n| !n.is_empty()) {
            return;
        }
    }
    // The program that was replaced may need a moment to close.
    for _ in 0..20 {
        if fs::remove_dir_all(&work).is_ok() {
            break;
        }
        thread::sleep(Duration::from_millis(500));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fill(folder: &Path, files: &[(&str, &str)]) {
        for (name, text) in files {
            let p = folder.join(name);
            fs::create_dir_all(p.parent().unwrap()).unwrap();
            fs::write(p, text).unwrap();
        }
    }

    fn read(p: PathBuf) -> String {
        fs::read_to_string(p).unwrap_or_default()
    }

    /// An installed copy with a downloaded update next to it.
    fn copy(name: &str) -> (PathBuf, PathBuf) {
        let home = std::env::temp_dir().join(format!("fg-slim-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&home);
        let files = ["main.py", "fg_slim/a.py", "tools/texconv.exe", PYTHON];
        fill(&home, &files.map(|f| (f, "old")));
        fill(&home, &[("Mine.exe", "old"), ("fg_slim/gone.py", "old"), ("tools/own.dll", "mine"), ("notes.txt", "mine")]);
        let new = home.join(".update/new");
        fill(&new, &files.map(|f| (f, "new")));
        fill(&new, &[(EXE, "new"), ("stub/x", "new")]);
        let exe = home.join("Mine.exe");
        (home, exe)
    }

    #[test]
    fn replaces_the_program_and_keeps_what_is_yours() {
        let (home, exe) = copy("replace");
        install(&home, &exe).unwrap();
        for f in ["Mine.exe", "main.py", "fg_slim/a.py", PYTHON, "stub/x", "tools/texconv.exe"] {
            assert_eq!(read(home.join(f)), "new", "{f}");
        }
        assert!(!home.join("fg_slim/gone.py").exists() && !home.join(EXE).exists());
        assert_eq!((read(home.join("tools/own.dll")), read(home.join("notes.txt"))), ("mine".into(), "mine".into()));
        tidy(&home, &exe);
        assert!(!home.join(".update").exists());
        assert_eq!(read(exe), "new");
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn an_unfinished_update_is_undone() {
        let (home, exe) = copy("undo");
        // As if the PC went off halfway.
        let work = home.join(".update");
        fs::create_dir_all(work.join("old")).unwrap();
        fs::rename(home.join("fg_slim"), work.join("old/fg_slim")).unwrap();
        fs::rename(work.join("new/fg_slim"), home.join("fg_slim")).unwrap();
        fs::rename(home.join("main.py"), work.join("old/main.py")).unwrap();
        tidy(&home, &exe);
        for f in ["Mine.exe", "main.py", "fg_slim/a.py", "fg_slim/gone.py", PYTHON] {
            assert_eq!(read(home.join(f)), "old", "{f}");
        }
        assert!(!work.exists());
        fs::remove_dir_all(home).unwrap();
    }

    #[cfg(windows)]
    #[test]
    fn a_file_in_use_changes_nothing() {
        use std::os::windows::fs::OpenOptionsExt;
        let (home, exe) = copy("in-use");
        let open = fs::OpenOptions::new().read(true).share_mode(0).open(home.join("python/python.exe")).unwrap();
        assert!(install(&home, &exe).is_err());
        drop(open);
        for f in ["Mine.exe", "main.py", "fg_slim/a.py", "fg_slim/gone.py", "python/python.exe", "tools/own.dll"] {
            assert_ne!(read(home.join(f)), "new", "{f}");
            assert!(home.join(f).exists(), "{f}");
        }
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn uses_the_newest_scripts_that_fit() {
        let (home, _) = copy("packs");
        fill(&home, &[("fg_slim/__init__.py", "\"\"\"x\"\"\"\n__version__ = \"0.2.0\"\n")]);
        let packs = home.join("packs");
        assert_eq!(newest(&packs, &home, "0.1.0"), None);
        for (v, needs) in [("0.1.9", "0.1.0"), ("0.2.0", "0.1.0"), ("0.2.9", "0.1.0"), ("0.10.0", "0.1.0"), ("0.11.0", "0.2.0")] {
            fill(&packs.join(v), &[("main.py", ""), ("needs_app", needs)]);
        }
        fill(&packs.join(".new-1"), &[("main.py", ""), ("needs_app", "0")]);
        assert_eq!(newest(&packs, &home, "0.1.0"), Some(packs.join("0.10.0")));
        assert_eq!(newest(&packs, &home, "0.2.0"), Some(packs.join("0.11.0")));
        mark_bad(&packs.join("0.10.0"));
        assert_eq!(newest(&packs, &home, "0.1.0"), Some(packs.join("0.2.9")));
        fs::remove_dir_all(home).unwrap();
    }
}

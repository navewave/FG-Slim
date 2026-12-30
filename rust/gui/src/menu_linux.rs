//! Puts FG-Slim in the app menu on Linux, where it can also be added to Steam from.
//!
//! The entry goes by itself once FG-Slim's folder is deleted: `TryExec` hides it then.

use crate::{backend, icon};
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};

pub const APP_ID: &str = "fg-slim";

/// A path the way `Exec` wants it.
fn quoted(path: &Path) -> String {
    let mut out = String::from("\"");
    for c in path.to_string_lossy().chars() {
        match c {
            // Once for the quotes, and once for the file itself.
            '\\' => out.push_str(r"\\\\"),
            '"' | '`' | '$' => out.extend([r"\\", &c.to_string()]),
            '%' => out.push_str("%%"),
            _ => out.push(c),
        }
    }
    out + "\""
}

fn entry(exe: &Path, picture: &Path) -> String {
    let plain = |p: &Path| p.to_string_lossy().replace('\\', "\\\\");
    format!(
        "[Desktop Entry]\nType=Application\nName=FG-Slim\nComment=Makes fighting games smaller\n\
         Exec={}\nTryExec={}\nIcon={}\nCategories=Game;Utility;\nStartupWMClass={APP_ID}\n",
        quoted(exe),
        plain(exe),
        plain(picture),
    )
}

/// The installer puts a script next to the program that removes it again.
fn uninstaller(exe: &Path) -> Option<PathBuf> {
    Some(exe.parent()?.join("uninstall.sh")).filter(|p| p.is_file())
}

/// The same entry in FG-Slim's own folder, where the program itself can't show an icon.
fn add_launcher(exe: &Path, text: &str) -> Option<()> {
    let file = exe.parent()?.join("Open FG-Slim.desktop");
    let text = text.replacen("\nName=", "\nName=Open ", 1);
    if !fs::read_to_string(&file).is_ok_and(|t| t == text) {
        fs::write(&file, text).ok()?;
        // Without this, the desktop asks what to do with it.
        fs::set_permissions(&file, fs::Permissions::from_mode(0o755)).ok()?;
    }
    Some(())
}

/// Adds the entry, or points it to where FG-Slim is now. Without one, everything else still works.
pub fn add(exe: &Path) -> Option<()> {
    let base = std::env::var_os("XDG_DATA_HOME").filter(|v| !v.is_empty()).map(PathBuf::from);
    let menu = base.or_else(|| Some(PathBuf::from(std::env::var_os("HOME")?).join(".local/share")))?.join("applications");
    let file = menu.join(format!("{APP_ID}.desktop"));
    let picture = backend::data_dir()?.join("icon.png");
    let mut text = entry(exe, &picture);
    if !picture.is_file() {
        fs::create_dir_all(picture.parent()?).ok()?;
        image::save_buffer(&picture, &icon::draw(256), 256, 256, image::ExtendedColorType::Rgba8).ok()?;
    }
    if let Some(script) = uninstaller(exe) {
        text = text.replacen("\nIcon=", "\nActions=uninstall;\nIcon=", 1);
        text += &format!("\n[Desktop Action uninstall]\nName=Uninstall FG-Slim\nExec={}\n", quoted(&script));
    } else {
        add_launcher(exe, &text);
    }
    if fs::read_to_string(&file).is_ok_and(|t| t == text) {
        return Some(());
    }
    fs::create_dir_all(&menu).ok()?;
    fs::write(file, text).ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_folder_gets_a_launcher() {
        let dir = std::env::temp_dir().join(format!("fg launcher {}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let exe = dir.join("FG-Slim");
        add_launcher(&exe, &entry(&exe, Path::new("/i.png"))).unwrap();
        let file = dir.join("Open FG-Slim.desktop");
        let text = fs::read_to_string(&file).unwrap();
        assert!(text.contains("\nName=Open FG-Slim\n") && text.contains("\nIcon=/i.png\n"), "{text}");
        assert_eq!(fs::metadata(&file).unwrap().permissions().mode() & 0o777, 0o755);
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn odd_folder_names_work() {
        let e = entry(Path::new("/home/a b/50% $x/FG-Slim"), Path::new("/i.png"));
        assert!(e.contains("\nExec=\"/home/a b/50%% \\\\$x/FG-Slim\"\n"), "{e}");
        assert!(e.contains("\nTryExec=/home/a b/50% $x/FG-Slim\n"), "{e}");
    }
}

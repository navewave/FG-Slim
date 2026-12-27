//! Puts FG-Slim in the app menu on Linux, where it can also be added to Steam from.
//!
//! The entry goes by itself once FG-Slim's folder is deleted: `TryExec` hides it then.

use crate::{backend, icon};
use std::fs;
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

/// Adds the entry, or points it to where FG-Slim is now. Without one, everything else still works.
pub fn add(exe: &Path) -> Option<()> {
    let base = std::env::var_os("XDG_DATA_HOME").filter(|v| !v.is_empty()).map(PathBuf::from);
    let menu = base.or_else(|| Some(PathBuf::from(std::env::var_os("HOME")?).join(".local/share")))?.join("applications");
    let file = menu.join(format!("{APP_ID}.desktop"));
    let picture = backend::data_dir()?.join("icon.png");
    let text = entry(exe, &picture);
    if picture.is_file() && fs::read_to_string(&file).is_ok_and(|t| t == text) {
        return Some(());
    }
    fs::create_dir_all(picture.parent()?).ok()?;
    image::save_buffer(&picture, &icon::draw(256), 256, 256, image::ExtendedColorType::Rgba8).ok()?;
    fs::create_dir_all(&menu).ok()?;
    fs::write(file, text).ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn odd_folder_names_work() {
        let e = entry(Path::new("/home/a b/50% $x/FG-Slim"), Path::new("/i.png"));
        assert!(e.contains("\nExec=\"/home/a b/50%% \\\\$x/FG-Slim\"\n"), "{e}");
        assert!(e.contains("\nTryExec=/home/a b/50% $x/FG-Slim\n"), "{e}");
    }
}

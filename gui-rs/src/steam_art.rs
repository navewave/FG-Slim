//! Pictures for FG-Slim in the Steam library, once the player has added it there.
//!
//! Steam leaves programs from elsewhere blank. It looks for their pictures in a folder of its
//! own, named after a number it keeps in shortcuts.vdf. That file is only read here.

use crate::icon;
use std::fs;
use std::path::{Path, PathBuf};

const STEAM: [&str; 3] = [
    ".local/share/Steam",
    ".steam/debian-installation",
    ".var/app/com.valvesoftware.Steam/.local/share/Steam",
];

/// The ending of the file name, the size of the picture and that of the icon in it.
const PICTURES: [(&str, u32, u32, u32); 3] = [("p", 600, 900, 360), ("", 920, 430, 230), ("_hero", 1920, 620, 260)];
const BACK: [u8; 3] = [24, 25, 28];

fn text<'a>(data: &mut &'a [u8]) -> Option<&'a [u8]> {
    let end = data.iter().position(|b| *b == 0)?;
    let (found, rest) = data.split_at(end);
    *data = &rest[1..];
    Some(found)
}

/// The numbers Steam gave to entries that start `exe`.
fn numbers(mut data: &[u8], exe: &Path) -> Vec<u32> {
    let exe = exe.to_string_lossy();
    let (mut found, mut number, mut ours, mut depth) = (Vec::new(), None, false, 0);
    while let Some((kind, rest)) = data.split_first() {
        data = rest;
        if *kind == 8 {
            // The end of an entry, or of the lists in it and around it.
            if depth == 2 {
                found.extend(number.take().filter(|_| ours));
                ours = false;
            }
            depth -= 1;
            if depth < 0 {
                break;
            }
            continue;
        }
        let Some(key) = text(&mut data) else { break };
        match kind {
            0 => depth += 1,
            1 => {
                let Some(value) = text(&mut data) else { break };
                if depth == 2 && key.eq_ignore_ascii_case(b"exe") {
                    ours = String::from_utf8_lossy(value).trim_matches('"') == exe;
                }
            }
            2 => {
                let Some((value, rest)) = data.split_first_chunk::<4>() else { break };
                data = rest;
                if depth == 2 && key.eq_ignore_ascii_case(b"appid") {
                    number = Some(u32::from_le_bytes(*value));
                }
            }
            _ => break,
        }
    }
    found
}

fn picture(width: u32, height: u32, size: u32) -> image::RgbImage {
    let icon = icon::draw(size as usize);
    let (left, top) = ((width - size) / 2, (height - size) / 2);
    image::RgbImage::from_fn(width, height, |x, y| {
        let (x, y) = (x.wrapping_sub(left), y.wrapping_sub(top));
        if x >= size || y >= size {
            return image::Rgb(BACK);
        }
        let p = &icon[((y * size + x) * 4) as usize..][..4];
        let a = p[3] as f32 / 255.0;
        image::Rgb(std::array::from_fn(|i| (p[i] as f32 * a + BACK[i] as f32 * (1.0 - a)) as u8))
    })
}

fn add_to(user: &Path, exe: &Path) {
    let config = user.join("config");
    let Ok(list) = fs::read(config.join("shortcuts.vdf")) else { return };
    for number in numbers(&list, exe) {
        let grid = config.join("grid");
        for (ending, width, height, size) in PICTURES {
            let name = format!("{number}{ending}");
            // Never over a picture the player chose.
            if ["png", "jpg", "jpeg", "webp"].iter().any(|e| grid.join(format!("{name}.{e}")).exists()) {
                continue;
            }
            let _ = fs::create_dir_all(&grid);
            let _ = picture(width, height, size).save(grid.join(format!("{name}.png")));
        }
    }
}

/// Without these pictures everything still works, so problems are left alone.
pub fn add(exe: &Path) {
    let Some(home) = std::env::var_os("HOME").map(PathBuf::from) else { return };
    for steam in STEAM {
        for user in fs::read_dir(home.join(steam).join("userdata")).into_iter().flatten().flatten() {
            add_to(&user.path(), exe);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn list() -> Vec<u8> {
        let mut d = b"\0shortcuts\0".to_vec();
        for (n, id, exe) in [("0", 7u32, "\"/a/Other\""), ("1", 0x8000_0001, "\"/a b/FG-Slim\"")] {
            d.extend([b"\0", n.as_bytes(), b"\0\x02appid\0", &id.to_le_bytes()].concat());
            d.extend([b"\x01Exe\0", exe.as_bytes(), b"\0\0tags\0\x010\0x\0\x08\x08"].concat());
        }
        d.extend(b"\x08\x08");
        d
    }

    #[test]
    fn only_our_own_entry_is_found() {
        assert_eq!(numbers(&list(), Path::new("/a b/FG-Slim")), [0x8000_0001]);
        assert!(numbers(&list(), Path::new("/elsewhere/FG-Slim")).is_empty());
    }

    #[test]
    fn a_damaged_list_is_harmless() {
        let d = list();
        for n in 0..d.len() {
            numbers(&d[..n], Path::new("/a b/FG-Slim"));
        }
    }

    #[test]
    fn a_picture_the_player_chose_stays() {
        let user = std::env::temp_dir().join(format!("fg-slim-art-{}", std::process::id()));
        let grid = user.join("config/grid");
        fs::create_dir_all(&grid).unwrap();
        fs::write(user.join("config/shortcuts.vdf"), list()).unwrap();
        fs::write(grid.join("2147483649p.jpg"), "mine").unwrap();
        add_to(&user, Path::new("/a b/FG-Slim"));
        let mut names: Vec<_> = fs::read_dir(&grid).unwrap().map(|f| f.unwrap().file_name().into_string().unwrap()).collect();
        names.sort();
        let _ = fs::remove_dir_all(&user);
        assert_eq!(names, ["2147483649.png", "2147483649_hero.png", "2147483649p.jpg"]);
    }
}

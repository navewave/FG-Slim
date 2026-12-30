//! Puts the icon and the name in the program file, where Task Manager and Explorer look for
//! them. Written out by hand as a compiled resource file, so no resource compiler is needed.

#[path = "src/icon.rs"]
mod icon;

use std::path::PathBuf;

const ICON: u16 = 3;
const ICON_GROUP: u16 = 14;
const VERSION: u16 = 16;

fn resource(out: &mut Vec<u8>, kind: u16, id: u16, data: &[u8]) {
    out.extend((data.len() as u32).to_le_bytes());
    out.extend(32u32.to_le_bytes());
    for n in [0xFFFF, kind, 0xFFFF, id, 0, 0, 0, 0x0409, 0, 0, 0, 0] {
        out.extend((n as u16).to_le_bytes());
    }
    out.extend(data);
    out.resize(out.len().next_multiple_of(4), 0);
}

/// One size of the icon, as an uncompressed picture.
fn picture(size: usize) -> Vec<u8> {
    let rgba = icon::draw(size);
    let mut out = Vec::new();
    for n in [40, size as u32, size as u32 * 2, 1 | 32 << 16, 0, 0, 0, 0, 0, 0] {
        out.extend(n.to_le_bytes());
    }
    for row in rgba.chunks(size * 4).rev() {
        out.extend(row.chunks(4).flat_map(|p| [p[2], p[1], p[0], p[3]]));
    }
    // The old see-through mask, which isn't used with alpha.
    out.resize(out.len() + size.div_ceil(32) * 4 * size, 0);
    out
}

/// A named piece of the version information, with others inside it.
fn node(name: &str, text: bool, value: &[u8], inside: &[Vec<u8>]) -> Vec<u8> {
    let mut out = vec![0; 6];
    out.extend(name.encode_utf16().chain([0]).flat_map(u16::to_le_bytes));
    out.resize(out.len().next_multiple_of(4), 0);
    out.extend(value);
    for i in inside {
        out.resize(out.len().next_multiple_of(4), 0);
        out.extend(i);
    }
    let units = if text { value.len() / 2 } else { value.len() };
    let head = [out.len() as u16, units as u16, text as u16];
    out[..6].copy_from_slice(&head.map(u16::to_le_bytes).concat());
    out
}

fn version() -> Vec<u8> {
    let version = std::env::var("CARGO_PKG_VERSION").unwrap();
    let mut n = version.split('.').map(|p| p.parse::<u32>().unwrap_or(0));
    let mut next = || n.next().unwrap_or(0);
    let (high, low) = (next() << 16 | next(), next() << 16);
    let fixed = [0xFEEF04BD, 0x10000, high, low, high, low, 0x3F, 0, 0x40004, 1, 0, 0, 0];
    let fixed: Vec<u8> = fixed.iter().flat_map(|n: &u32| n.to_le_bytes()).collect();
    let text = |name: &str, value: &str| {
        let value: Vec<u8> = value.encode_utf16().chain([0]).flat_map(u16::to_le_bytes).collect();
        node(name, true, &value, &[])
    };
    let names = [
        text("FileDescription", "FG-Slim"),
        text("ProductName", "FG-Slim"),
        text("OriginalFilename", "FG-Slim.exe"),
        text("FileVersion", &version),
        text("ProductVersion", &version),
    ];
    let strings = node("StringFileInfo", true, &[], &[node("040904B0", true, &[], &names)]);
    let translation = node("Translation", false, &[0x09, 0x04, 0xB0, 0x04], &[]);
    node("VS_VERSION_INFO", false, &fixed, &[strings, node("VarFileInfo", true, &[], &[translation])])
}

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    println!("cargo:rerun-if-changed=src/icon.rs");
    if std::env::var("TARGET").map_or(true, |t| !t.ends_with("windows-msvc")) {
        return;
    }
    let mut out = Vec::new();
    // Every resource file starts with an empty one.
    out.extend([0u32, 32, 0xFFFF, 0xFFFF, 0, 0, 0, 0].iter().flat_map(|n| n.to_le_bytes()));
    let sizes = [16, 20, 24, 32, 40, 48, 64, 256];
    let mut group = [0u16, 1, sizes.len() as u16].map(u16::to_le_bytes).concat();
    for (i, size) in sizes.into_iter().enumerate() {
        let (id, data) = (i as u16 + 1, picture(size));
        // 256 is written as 0.
        group.extend([size as u8, size as u8, 0, 0, 1, 0, 32, 0]);
        group.extend((data.len() as u32).to_le_bytes());
        group.extend(id.to_le_bytes());
        resource(&mut out, ICON, id, &data);
    }
    resource(&mut out, ICON_GROUP, 1, &group);
    resource(&mut out, VERSION, 1, &version());
    let path = PathBuf::from(std::env::var_os("OUT_DIR").unwrap()).join("app.res");
    std::fs::write(&path, out).unwrap();
    println!("cargo:rustc-link-arg-bins={}", path.display());
}

//! Every controller that Linux knows, read from /dev/input and taken together as one.
//!
//! Steam shows a controller of its own next to the real one, so both can send the same press.

use super::Gamepad;
use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::{ErrorKind, Read};
use std::os::fd::AsRawFd;
use std::os::unix::fs::OpenOptionsExt;
use std::time::{Duration, Instant};

const KEY: u16 = 1;
const ABS: u16 = 3;
/// The A button, which only controllers have.
const SOUTH: usize = 0x130;
const SONY: u16 = 0x054c;
/// Time, kind, code and value.
const EVENT: usize = std::mem::size_of::<libc::timeval>() + 8;

fn ask<T>(file: &File, number: u32, out: &mut T) -> bool {
    let size = std::mem::size_of::<T>() as u32;
    let request = 2 << 30 | size << 16 | 0x45 << 8 | number;
    // SAFETY: the request has the size of `out` in it, so no more than that is written.
    unsafe { libc::ioctl(file.as_raw_fd(), request as _, out as *mut T) >= 0 }
}

struct Pad {
    file: File,
    now: Gamepad,
    sony: bool,
    /// The lowest and highest value of the left stick, sideways and up.
    range: [(i32, i32); 2],
}

impl Pad {
    fn open(name: &str) -> Option<Self> {
        let file = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NONBLOCK | libc::O_CLOEXEC)
            .open(format!("/dev/input/{name}"))
            .ok()?;
        let mut keys = [0u8; 96];
        if !ask(&file, 0x20 + u32::from(KEY), &mut keys) || keys[SOUTH / 8] >> (SOUTH % 8) & 1 == 0 {
            return None;
        }
        let mut id = [0u16; 4];
        ask(&file, 0x02, &mut id);
        let mut range = [(0, 0); 2];
        for (axis, r) in range.iter_mut().enumerate() {
            let mut info = [0i32; 6];
            if ask(&file, 0x40 + axis as u32, &mut info) {
                *r = (info[1], info[2]);
            }
        }
        Some(Self { file, now: Gamepad::default(), sony: id[1] == SONY, range })
    }

    /// Takes in what happened since the last time. False when the controller is gone.
    fn update(&mut self) -> bool {
        let mut data = [0u8; EVENT * 64];
        loop {
            match self.file.read(&mut data) {
                Ok(0) => return false,
                Ok(n) => data[..n].chunks_exact(EVENT).for_each(|e| {
                    let e = &e[EVENT - 8..];
                    let two = |i: usize| u16::from_ne_bytes([e[i], e[i + 1]]);
                    self.event(two(0), two(2), i32::from_ne_bytes([e[4], e[5], e[6], e[7]]));
                }),
                Err(e) if e.kind() == ErrorKind::Interrupted => {}
                Err(e) => return e.kind() == ErrorKind::WouldBlock,
            }
        }
    }

    fn event(&mut self, kind: u16, code: u16, value: i32) {
        let mut set = |bit: u16, on: bool| {
            if on {
                self.now.buttons |= bit;
            } else {
                self.now.buttons &= !bit;
            }
        };
        match (kind, code) {
            (KEY, _) => {
                let (west, north) = if self.sony { (0x4000, 0x8000) } else { (0x8000, 0x4000) };
                let bit = match code {
                    0x130 => 0x1000,
                    0x131 => 0x2000,
                    0x133 => north,
                    0x134 => west,
                    0x136 => 0x0100,
                    0x137 => 0x0200,
                    0x220..=0x223 => 1 << (code - 0x220),
                    _ => return,
                };
                set(bit, value != 0);
            }
            (ABS, 0x10) => {
                set(4, value < 0);
                set(8, value > 0);
            }
            (ABS, 0x11) => {
                set(1, value < 0);
                set(2, value > 0);
            }
            (ABS, 0 | 1) => {
                let (low, high) = self.range[usize::from(code)];
                if low < high {
                    let at = (value - low) as f32 / (high - low) as f32 * 2.0 - 1.0;
                    let at = (at * f32::from(i16::MAX)) as i16;
                    self.now.left[usize::from(code)] = if code == 1 { -at } else { at };
                }
            }
            _ => {}
        }
    }
}

#[derive(Default)]
pub struct Source {
    /// Everything in /dev/input, with None for what isn't a controller.
    known: BTreeMap<String, Option<Pad>>,
    looked: Option<Instant>,
}

impl Source {
    fn look(&mut self) {
        if self.looked.is_some_and(|t| t.elapsed() < Duration::from_millis(1500)) {
            return;
        }
        self.looked = Some(Instant::now());
        let names: Vec<String> = std::fs::read_dir("/dev/input")
            .into_iter()
            .flatten()
            .flatten()
            .filter_map(|e| e.file_name().into_string().ok())
            .filter(|n| n.starts_with("event"))
            .collect();
        self.known.retain(|n, _| names.contains(n));
        for n in names {
            // Right after one is plugged in, opening it may not be allowed yet.
            let again = self.known.get(&n).map_or(true, Option::is_none);
            if again {
                let pad = Pad::open(&n);
                self.known.insert(n, pad);
            }
        }
    }

    pub fn read(&mut self) -> Option<Gamepad> {
        self.look();
        for pad in self.known.values_mut() {
            if pad.as_mut().is_some_and(|p| !p.update()) {
                *pad = None;
            }
        }
        self.known.values().flatten().map(|p| p.now).reduce(|mut a, b| {
            a.buttons |= b.buttons;
            for (x, y) in a.left.iter_mut().zip(b.left) {
                if y.unsigned_abs() > x.unsigned_abs() {
                    *x = y;
                }
            }
            a
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pad(sony: bool, range: (i32, i32)) -> Pad {
        Pad { file: File::open("/dev/null").unwrap(), now: Gamepad::default(), sony, range: [range; 2] }
    }

    #[test]
    fn buttons_and_sticks_match_xbox_ones() {
        let mut p = pad(false, (-32768, 32767));
        for (kind, code, value, want) in [
            (KEY, 0x130, 1, 0x1000),
            (KEY, 0x133, 1, 0x5000),
            (KEY, 0x130, 0, 0x4000),
            (KEY, 0x133, 0, 0),
            (ABS, 0x11, -1, 0x0001),
            (ABS, 0x11, 0, 0),
            (ABS, 0x10, 1, 0x0008),
            (ABS, 0x10, 0, 0),
            (KEY, 0x221, 1, 0x0002),
        ] {
            p.event(kind, code, value);
            assert_eq!(p.now.buttons, want, "{kind} {code:#x} {value}");
        }
        p.event(ABS, 1, -32768);
        assert!(p.now.left[1] > 32000);
        p.event(ABS, 0, 0);
        assert!(p.now.left[0].abs() < 10);
    }

    #[test]
    fn a_playstation_controller_has_x_and_y_the_other_way_around() {
        let mut p = pad(true, (0, 255));
        p.event(KEY, 0x133, 1);
        assert_eq!(p.now.buttons, 0x8000);
        p.event(ABS, 0, 255);
        p.event(ABS, 1, 128);
        assert!(p.now.left[0] > 32000 && p.now.left[1].abs() < 300);
    }
}

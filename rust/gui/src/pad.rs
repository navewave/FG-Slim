//! Reads an Xbox-style controller in the background: through XInput on Windows, and straight
//! from the system on Linux, which includes the Steam Deck's own buttons.

use crate::nav::Btn;
use eframe::egui;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Receiver};
use std::sync::Arc;
use std::time::{Duration, Instant};

#[repr(C)]
#[derive(Default, Clone, Copy)]
struct Gamepad {
    buttons: u16,
    triggers: [u8; 2],
    left: [i16; 2],
    right: [i16; 2],
}

#[cfg(windows)]
#[repr(C)]
#[derive(Default)]
struct State {
    packet: u32,
    pad: Gamepad,
}

#[cfg(windows)]
fn read_slot(slot: u32) -> Option<Gamepad> {
    #[link(name = "xinput9_1_0", kind = "raw-dylib")]
    extern "system" {
        fn XInputGetState(slot: u32, out: *mut State) -> u32;
    }
    let mut s = State::default();
    // SAFETY: `s` has the layout of XINPUT_STATE, which is all this writes to.
    (unsafe { XInputGetState(slot, &mut s) } == 0).then_some(s.pad)
}

/// The controller that was found last.
#[cfg(windows)]
#[derive(Default)]
struct Source(Option<u32>);

#[cfg(windows)]
impl Source {
    fn read(&mut self) -> Option<Gamepad> {
        let known = self.0.and_then(|s| Some((s, read_slot(s)?)));
        let found = known.or_else(|| (0..4).find_map(|s| Some((s, read_slot(s)?))));
        self.0 = found.map(|f| f.0);
        found.map(|f| f.1)
    }
}

#[cfg(not(windows))]
#[path = "pad_linux.rs"]
mod linux;
#[cfg(not(windows))]
use linux::Source;

const BUTTONS: [(u16, Btn); 10] = [
    (0x0001, Btn::Up),
    (0x0002, Btn::Down),
    (0x0004, Btn::Left),
    (0x0008, Btn::Right),
    (0x1000, Btn::A),
    (0x2000, Btn::B),
    (0x4000, Btn::X),
    (0x8000, Btn::Y),
    (0x0100, Btn::TabLeft),
    (0x0200, Btn::TabRight),
];
const DIRECTIONS: u16 = 0x000f;

/// The buttons that are down, with the left stick counted as arrows.
fn held(p: &Gamepad) -> u16 {
    const FAR: i16 = 19000;
    let [x, y] = p.left;
    p.buttons
        | u16::from(y > FAR)
        | u16::from(y < -FAR) << 1
        | u16::from(x < -FAR) << 2
        | u16::from(x > FAR) << 3
}

/// Buttons arrive in the returned channel while `active` is set.
pub fn listen(ctx: egui::Context, active: Arc<AtomicBool>) -> Receiver<Btn> {
    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || {
        let mut source = Source::default();
        let (mut was, mut again) = (0, Instant::now());
        loop {
            if !active.load(Ordering::Relaxed) {
                // Whatever is still held when the window comes back was meant for something else.
                was = u16::MAX;
                std::thread::sleep(Duration::from_millis(300));
                continue;
            }
            let Some(pad) = source.read() else {
                // Looking for one that isn't there is slow, so not too often.
                was = u16::MAX;
                std::thread::sleep(Duration::from_secs(2));
                continue;
            };
            let now = held(&pad);
            let mut fresh = now & !was;
            if fresh & DIRECTIONS != 0 {
                again = Instant::now() + Duration::from_millis(380);
            } else if now & DIRECTIONS != 0 && was != u16::MAX && Instant::now() >= again {
                fresh |= now & DIRECTIONS;
                again = Instant::now() + Duration::from_millis(95);
            }
            was = now;
            for (bit, btn) in BUTTONS {
                if fresh & bit != 0 && tx.send(btn).is_err() {
                    return;
                }
            }
            if fresh != 0 {
                ctx.request_repaint();
            }
            std::thread::sleep(Duration::from_millis(16));
        }
    });
    rx
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_stick_counts_as_arrows() {
        let stick = |x, y| held(&Gamepad { left: [x, y], ..Default::default() });
        assert_eq!(stick(0, 0), 0);
        assert_eq!(stick(0, i16::MIN), 0x0002);
        assert_eq!(stick(i16::MAX, 0), 0x0008);
        #[cfg(windows)]
        assert_eq!(std::mem::size_of::<State>(), 16);
    }
}

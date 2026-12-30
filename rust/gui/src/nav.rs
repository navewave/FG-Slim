//! Getting around with a controller or the keyboard.
//!
//! Everything that can be picked adds itself here while a page is drawn. A button press then
//! moves between the things that were on screen in the last frame. Nothing happens in here
//! while only the mouse is used.

use crate::theme::{sz, ACCENT, TEXT};
use eframe::egui::{self, Event, Id, Key, Rect, Response, Rounding, Stroke, Ui};
use std::cell::RefCell;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Btn {
    Up,
    Down,
    Left,
    Right,
    A,
    B,
    X,
    Y,
    TabLeft,
    TabRight,
    /// The Tab key: on to the next thing, or back.
    Next,
    Back,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Zone {
    Top,
    List,
    #[default]
    Main,
    Dialog,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum What {
    Button,
    /// Where to begin on this page.
    First,
    /// A row with a few choices; left and right switch between them.
    Choices,
}

#[derive(Clone)]
struct Item {
    id: Id,
    rect: Rect,
    zone: Zone,
    what: What,
    /// The one that is open or picked.
    on: bool,
}

#[derive(Default)]
struct Nav {
    last: Vec<Item>,
    now: Vec<Item>,
    zone: Zone,
    /// What is being drawn is inside something that scrolls.
    scrolls: bool,
    /// The part of the page that has the outline.
    at: Zone,
    /// Only shown while a controller or the keyboard is in use.
    shown: bool,
    pad: bool,
    clicked: Option<Id>,
    turned: Option<(Id, i32)>,
    reveal: Option<Id>,
    scroll: f32,
    /// What is being drawn is on its way out.
    paused: bool,
}

thread_local! {
    static NAV: RefCell<Nav> = RefCell::default();
}

fn with<R>(f: impl FnOnce(&mut Nav) -> R) -> R {
    NAV.with(|n| f(&mut n.borrow_mut()))
}

/// What follows belongs to this part of the page.
pub fn zone(zone: Zone) {
    with(|n| (n.zone, n.scrolls) = (zone, false));
}

/// Same, for a part that scrolls to whatever has the outline.
pub fn scrolling_zone(zone: Zone) {
    with(|n| (n.zone, n.scrolls) = (zone, true));
}

/// While this is on, nothing that is drawn can be picked.
pub fn pause(on: bool) {
    with(|n| n.paused = on);
}

/// Button names are only shown to people with a controller in their hands.
pub fn pad() -> bool {
    with(|n| n.pad)
}

/// Getting around without the mouse, so where the pointer happens to be doesn't matter.
pub fn keys() -> bool {
    with(|n| n.shown)
}

pub fn at_list() -> bool {
    with(|n| n.at == Zone::List)
}

/// Puts the outline back in the list, for when another page opens.
pub fn to_list() {
    with(|n| n.at = Zone::List);
}

/// How far to scroll a page that has nothing to pick.
pub fn take_scroll() -> f32 {
    with(|n| std::mem::take(&mut n.scroll))
}

/// Takes the keys meant for getting around out of egui's hands.
pub fn read_keys(raw: &mut egui::RawInput) -> Vec<Btn> {
    let mut out = Vec::new();
    raw.events.retain(|e| {
        if let Event::PointerButton { pressed: true, .. } = e {
            with(|n| (n.shown, n.pad) = (false, false));
        }
        let Event::Key { key, pressed, modifiers, .. } = e else { return true };
        let btn = match key {
            Key::ArrowUp => Btn::Up,
            Key::ArrowDown => Btn::Down,
            Key::ArrowLeft => Btn::Left,
            Key::ArrowRight => Btn::Right,
            Key::Enter | Key::Space => Btn::A,
            Key::Escape => Btn::B,
            Key::Tab if modifiers.shift => Btn::Back,
            Key::Tab => Btn::Next,
            _ => return true,
        };
        if *pressed && !modifiers.alt && !modifiers.ctrl {
            with(|n| n.pad = false);
            out.push(btn);
        }
        false
    });
    out
}

pub fn from_pad() {
    with(|n| n.pad = true);
}

/// Adds something that can be picked. True when it was picked, in whatever way.
pub fn add(ui: &Ui, resp: &Response, what: What, on: bool) -> bool {
    if with(|n| n.paused) {
        return false;
    }
    let id = resp.id;
    let (reveal, clicked, ring) = with(|n| {
        n.now.push(Item { id, rect: resp.rect, zone: n.zone, what, on });
        let reveal = n.reveal == Some(id);
        if reveal {
            n.reveal = None;
        }
        let clicked = n.clicked == Some(id);
        if clicked {
            n.clicked = None;
        }
        (reveal, clicked, n.shown && resp.has_focus())
    });
    if reveal && with(|n| n.scrolls) {
        // Room for a heading that sticks to the top of a list.
        let r = resp.rect;
        ui.scroll_to_rect(Rect::from_min_max(r.min - egui::vec2(0.0, 62.0), r.max + egui::vec2(0.0, 14.0)), None);
    }
    if ring {
        let (w, out) = if pad() { (sz(2.5, 3.0), 3.0) } else { (2.0, 2.0) };
        let color = if pad() { TEXT } else { ACCENT };
        // Inside the clipped area where the thing itself touches its edge.
        let r = resp.rect.expand(out).intersect(ui.clip_rect().shrink(w / 2.0));
        ui.painter().rect_stroke(r, Rounding::same(7.0), Stroke::new(w, color));
    }
    clicked || resp.clicked()
}

/// Which way the choices of a row were turned: -1, 1, or 0 for "on to the next one".
pub fn turned(id: Id) -> Option<i32> {
    with(|n| match n.turned {
        Some((i, by)) if i == id => {
            n.turned = None;
            Some(by)
        }
        _ => None,
    })
}

fn focus(ctx: &egui::Context, n: &mut Nav, id: Id) {
    n.reveal = Some(id);
    ctx.memory_mut(|m| m.request_focus(id));
}

impl Nav {
    fn start_of(&self, zone: Zone) -> Option<Id> {
        let mine = || self.last.iter().filter(|i| i.zone == zone);
        let on = mine().find(|i| i.on && (zone != Zone::Main || i.what == What::First));
        let pick = match zone {
            Zone::List => on,
            _ => mine().find(|i| i.what == What::First).or(on),
        };
        pick.or_else(|| mine().find(|i| i.what == What::Choices))
            .or_else(|| mine().next())
            .map(|i| i.id)
    }

    /// The nearest thing in a direction, preferring what lies straight ahead.
    fn toward(&self, from: &Item, btn: Btn) -> Option<Id> {
        let (o, c) = (from.rect, from.rect.center());
        let mut best: Option<(f32, Id)> = None;
        for i in self.last.iter().filter(|i| i.zone == from.zone && i.id != from.id) {
            let (r, d) = (i.rect, i.rect.center() - c);
            let upright = matches!(btn, Btn::Up | Btn::Down);
            let ahead = match btn {
                Btn::Up => -d.y,
                Btn::Down => d.y,
                Btn::Left => -d.x,
                _ => d.x,
            };
            let aside = if upright { d.x.abs() } else { d.y.abs() };
            let over = if upright {
                r.left() < o.right() - 4.0 && r.right() > o.left() + 4.0
            } else {
                r.top() < o.bottom() - 4.0 && r.bottom() > o.top() + 4.0
            };
            if ahead < 8.0 || (!over && !upright) {
                continue;
            }
            let far = ahead * 3.0 + aside * 0.6 + if over { 0.0 } else { 400.0 };
            // Of two equally good ones the later one, since main buttons are on the right.
            if best.map_or(true, |(b, _)| far <= b) {
                best = Some((far, i.id));
            }
        }
        best.map(|b| b.1)
    }

    fn has(&self, zone: Zone) -> bool {
        self.last.iter().any(|i| i.zone == zone)
    }

    /// The part of the page that buttons work on right now.
    fn active(&self) -> Zone {
        if self.has(Zone::Dialog) {
            Zone::Dialog
        } else if self.at == Zone::List && self.has(Zone::List) {
            Zone::List
        } else {
            Zone::Main
        }
    }
}

/// Handles a button. Returns it when it is up to the page: tabs, B, X and Y.
pub fn press(ctx: &egui::Context, btn: Btn) -> Option<Btn> {
    with(|n| {
        let first = !n.shown;
        n.shown = true;
        let zone = n.active();
        match btn {
            Btn::TabLeft | Btn::TabRight | Btn::X | Btn::Y => return Some(btn),
            Btn::B => {
                if zone == Zone::Main && n.has(Zone::List) {
                    n.at = Zone::List;
                    if let Some(id) = n.start_of(Zone::List) {
                        focus(ctx, n, id);
                    }
                    return None;
                }
                return Some(btn);
            }
            _ => {}
        }
        let held = ctx.memory(|m| m.focused());
        let mut current = n.last.iter().find(|i| Some(i.id) == held).cloned();
        if zone == Zone::List && first {
            // The mouse may have opened something else in the meantime.
            let open = n.start_of(zone);
            current = n.last.iter().find(|i| Some(i.id) == open).cloned();
        }
        if matches!(btn, Btn::Next | Btn::Back) {
            let ids: Vec<&Item> =
                n.last.iter().filter(|i| zone != Zone::Dialog || i.zone == zone).collect();
            if ids.is_empty() {
                return None;
            }
            let at = current.and_then(|c| ids.iter().position(|i| i.id == c.id));
            let len = ids.len();
            let to = match (at, btn) {
                (None, _) => 0,
                (Some(i), Btn::Next) => (i + 1) % len,
                (Some(i), _) => (i + len - 1) % len,
            };
            let (id, zone) = (ids[to].id, ids[to].zone);
            if matches!(zone, Zone::List | Zone::Main) {
                n.at = zone;
            }
            focus(ctx, n, id);
            return None;
        }
        let Some(cur) = current.filter(|c| c.zone == zone || c.zone == Zone::Top) else {
            match n.start_of(zone) {
                Some(id) => focus(ctx, n, id),
                None => n.scroll += match btn {
                    Btn::Up => 130.0,
                    Btn::Down => -130.0,
                    _ => 0.0,
                },
            }
            return None;
        };
        // The first press only shows where you are.
        if first && btn != Btn::A {
            focus(ctx, n, cur.id);
            return None;
        }
        match btn {
            Btn::A if cur.zone == Zone::List && n.has(Zone::Main) => {
                n.clicked = Some(cur.id);
                n.at = Zone::Main;
                if let Some(id) = n.start_of(Zone::Main) {
                    focus(ctx, n, id);
                }
            }
            Btn::A if cur.what == What::Choices => n.turned = Some((cur.id, 0)),
            Btn::A => n.clicked = Some(cur.id),
            Btn::Left | Btn::Right if cur.what == What::Choices => {
                n.turned = Some((cur.id, if btn == Btn::Right { 1 } else { -1 }));
            }
            _ => match n.toward(&cur, btn) {
                Some(id) => {
                    focus(ctx, n, id);
                    // The page follows along with the list.
                    if cur.zone == Zone::List {
                        n.clicked = Some(id);
                    }
                }
                None if cur.zone == Zone::Main && btn == Btn::Left && n.has(Zone::List) => {
                    n.at = Zone::List;
                    if let Some(id) = n.start_of(Zone::List) {
                        focus(ctx, n, id);
                    }
                }
                None if cur.zone == Zone::List && btn == Btn::Right && n.has(Zone::Main) => {
                    n.at = Zone::Main;
                    if let Some(id) = n.start_of(Zone::Main) {
                        focus(ctx, n, id);
                    }
                }
                None if btn == Btn::Up => n.scroll += 130.0,
                None if btn == Btn::Down => n.scroll -= 130.0,
                None => {}
            },
        }
        None
    })
}

/// Called after everything is drawn. Keeps the outline on something that is there.
pub fn end_frame(ctx: &egui::Context) {
    with(|n| {
        n.last = std::mem::take(&mut n.now);
        n.clicked = None;
        n.turned = None;
        if !n.shown {
            return;
        }
        let zone = n.active();
        let held = ctx.memory(|m| m.focused());
        let fits = n.last.iter().any(|i| {
            Some(i.id) == held && (i.zone == zone || (i.zone == Zone::Top && zone != Zone::Dialog))
        });
        if !fits {
            if let Some(id) = n.start_of(zone) {
                focus(ctx, n, id);
                ctx.request_repaint();
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use eframe::egui::{pos2, vec2};

    fn item(id: u64, x: f32, y: f32, zone: Zone, what: What) -> Item {
        let rect = Rect::from_min_size(pos2(x, y), vec2(100.0, 40.0));
        Item { id: Id::new(id), rect, zone, what, on: false }
    }

    #[test]
    fn moves_to_what_lies_straight_ahead() {
        let mut n = Nav::default();
        n.last = vec![
            item(0, 0.0, 0.0, Zone::Main, What::Button),
            item(1, 0.0, 100.0, Zone::Main, What::Button),
            item(2, 120.0, 45.0, Zone::Main, What::Button),
            item(3, 0.0, 50.0, Zone::List, What::Button),
        ];
        let from = n.last[0].clone();
        assert_eq!(n.toward(&from, Btn::Down), Some(Id::new(1_u64)));
        assert_eq!(n.toward(&from, Btn::Up), None);
        assert_eq!(n.toward(&from, Btn::Right), None);
    }

    #[test]
    fn a_page_starts_at_its_main_button_or_first_choice() {
        let mut n = Nav::default();
        n.last = vec![
            item(0, 0.0, 0.0, Zone::Main, What::Button),
            item(1, 0.0, 50.0, Zone::Main, What::Choices),
        ];
        assert_eq!(n.start_of(Zone::Main), Some(Id::new(1_u64)));
        n.last.push(item(2, 0.0, 90.0, Zone::Main, What::First));
        assert_eq!(n.start_of(Zone::Main), Some(Id::new(2_u64)));
        n.at = Zone::List;
        assert_eq!(n.active(), Zone::Main);
        n.last.push(item(3, 0.0, 90.0, Zone::Dialog, What::Button));
        assert_eq!(n.active(), Zone::Dialog);
    }
}

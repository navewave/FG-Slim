//! What every page sits in: tabs on top, a list on the left, the page, a bar at the bottom.

use crate::nav::{self, zone, Zone};
use crate::theme::*;
use crate::widgets::*;
use crate::*;
use eframe::egui::{
    pos2, vec2, Align2, CentralPanel, Color32, CursorIcon, Frame, Id, Margin, Pos2, Rect, Rounding,
    ScrollArea, Sense, SidePanel, Stroke, TopBottomPanel, Ui, UiBuilder, WidgetInfo, WidgetType,
};

pub const DETAIL_W: f32 = 912.0;

/// The big picture, name and numbers a page starts with.
pub struct Head<'a> {
    pub picture: Option<Option<TextureHandle>>,
    pub title: &'a str,
    pub text: &'a str,
    pub meter: Option<Meter<'a>>,
}

/// Returns whether the button on the right was pressed.
pub fn head(ui: &mut Ui, h: Head, button: Option<Button>) -> bool {
    let w = ui.available_width();
    let pic = if h.picture.is_some() { vec2(sz(160.0, 154.0), sz(75.0, 72.0)) } else { vec2(0.0, 0.0) };
    let x = if h.picture.is_some() { pic.x + 20.0 } else { 0.0 };
    let side = button.as_ref().map_or(0.0, |b| b.size(ui).x + 24.0);
    let tw = w - x - side;
    let title = wrap(ui, h.title, semi(sz(28.0, 30.0)), TEXT, tw);
    let text = (!h.text.is_empty()).then(|| wrap(ui, h.text, body(sz(16.0, 17.0)), SOFT, tw.min(680.0)));
    let title_h = title.size().y;
    let mut th = title_h;
    th += text.as_ref().map_or(0.0, |t| t.size().y + 2.0);
    th += h.meter.as_ref().map_or(0.0, |m| m.height() + 5.0);
    let (r, _) = ui.allocate_exact_size(vec2(w, th.max(pic.y).max(sz(62.0, 60.0))), Sense::hover());
    if let Some(tex) = &h.picture {
        let at = pos2(r.left(), r.center().y - pic.y / 2.0);
        picture(ui, tex.as_ref(), Rect::from_min_size(at, pic), 1.0);
    }
    let mut at = pos2(r.left() + x, r.center().y - th / 2.0);
    galley(ui, at, title);
    at.y += title_h + 2.0;
    if let Some(t) = text {
        let below = t.size().y;
        galley(ui, at, t);
        at.y += below;
    }
    if let Some(m) = h.meter {
        m.paint(ui, at + vec2(0.0, 3.0), tw.min(470.0));
    }
    ui.add_space(sz(18.0, 12.0));
    button.is_some_and(|b| {
        let s = b.size(ui);
        let at = pos2(r.right() - s.x, r.center().y - s.y / 2.0);
        b.at(ui, Rect::from_min_size(at, s))
    })
}

/// A title and an explanation with a button on the right.
pub fn action(ui: &mut Ui, title: &str, detail: &str, button: Option<Button>) -> bool {
    let w = ui.available_width();
    let side = button.as_ref().map_or(0.0, |b| b.size(ui).x.max(150.0) + 28.0);
    let a = wrap(ui, title, semi(sz(17.0, 19.0)), TEXT, w - side);
    let b = wrap(ui, detail, body(sz(15.0, 17.0)), SOFT, (w - side).min(620.0));
    let (ah, bh) = (a.size().y, b.size().y);
    let (r, _) = ui.allocate_exact_size(vec2(w, (ah + bh + 1.0 + 30.0).max(68.0)), Sense::hover());
    ui.painter().rect_filled(r.with_max_y(r.top() + 1.0), 0.0, LINE);
    let y = r.center().y - (ah + bh) / 2.0;
    galley(ui, pos2(r.left(), y), a);
    galley(ui, pos2(r.left(), y + ah), b);
    button.is_some_and(|b| {
        let s = b.size(ui);
        let s = vec2(s.x.max(150.0), s.y);
        b.at(ui, Rect::from_min_size(pos2(r.right() - s.x, r.center().y - s.y / 2.0), s))
    })
}

/// A name with an amount on the right.
pub fn entry(ui: &mut Ui, name: &str, amount: &str) {
    let font = body(sz(16.0, 18.0));
    let (r, resp) = ui.allocate_exact_size(vec2(ui.available_width(), sz(38.0, 42.0)), Sense::hover());
    ui.painter().rect_filled(r.with_max_y(r.top() + 1.0), 0.0, LINE);
    let g = line(ui, name, font.clone(), TEXT, r.width() - 120.0);
    put_galley(ui, r.left_center(), g, font.clone());
    put(ui, r.right_center(), Align2::RIGHT_CENTER, amount, font, SOFT);
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Label, true, format!("{name}, {amount}")));
}

pub fn heading(ui: &mut Ui, text: &str, detail: &str) {
    ui.add_space(sz(26.0, 20.0));
    label(ui, text, semi(sz(20.0, 23.0)), TEXT);
    if !detail.is_empty() {
        label(ui, detail, body(sz(15.0, 17.0)), SOFT);
    }
    ui.add_space(8.0);
}

/// Controller buttons and what they do right now.
pub fn legend(ui: &Ui, mut at: Pos2, keys: &[(&str, &str)]) {
    for (k, text) in keys {
        at.x += key(ui, at, k, SOFT) + 9.0;
        at.x += put(ui, at, Align2::LEFT_CENTER, text, body(sz(16.0, 18.0)), SOFT) + 21.0;
    }
}

/// Headings in the list stay in view while their games scroll past.
pub struct Headings(Vec<(Rect, String, &'static str)>);

impl Headings {
    pub fn new() -> Self {
        Self(Vec::new())
    }

    pub fn add(&mut self, ui: &mut Ui, text: &str, detail: &'static str) {
        ui.add_space(10.0);
        let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 46.0), Sense::hover());
        self.0.push((r, text.to_owned(), detail));
    }

    /// Called after the rows, so they pass underneath.
    pub fn paint(self, ui: &Ui) {
        let (clip, end) = (ui.clip_rect(), ui.min_rect().bottom());
        for (i, (r, text, detail)) in self.0.iter().enumerate() {
            let next = self.0.get(i + 1).map_or(end, |n| n.0.top());
            let y = r.top().max(clip.top()).min((next - r.height()).max(r.top()));
            let pinned = y > r.top();
            let r = Rect::from_min_size(pos2(r.left(), y), r.size());
            let id = ui.id().with(("heading", i));
            let resp = ui.interact(r, id, Sense { click: true, drag: false, focusable: false });
            resp.widget_info(|| WidgetInfo::labeled(WidgetType::Label, true, text));
            let p = ui.painter();
            // Leaves the outline of the row below alone, unless rows pass underneath.
            let bottom = if pinned { r.bottom() } else { r.bottom() - 6.0 };
            p.rect_filled(r.expand2(vec2(4.0, 0.0)).with_max_y(bottom), 0.0, SIDE);
            if r.top() > ui.min_rect().top() + 20.0 || pinned {
                p.rect_filled(r.with_max_y(r.top() + 1.0).shrink2(vec2(2.0, 0.0)), 0.0, LINE);
            }
            let y = r.center().y + 1.0;
            put(ui, pos2(r.left() + 12.0, y), Align2::LEFT_CENTER, text, bold(sz(18.0, 20.0)), TEXT);
            put(ui, pos2(r.right() - 12.0, y), Align2::RIGHT_CENTER, detail, body(sz(14.0, 16.0)), SOFT);
        }
    }
}

/// The row above the games that stands for all of them.
pub fn everything_row(ui: &mut Ui, name: &str, detail: &str, on: bool, live: bool) -> bool {
    ui.add_space(10.0);
    let (r, hit) = list_row(ui, Id::new(("everything", name)), name, on, live);
    let pic = list_picture(r);
    ui.painter().rect_filled(pic, Rounding::same(3.0), RAISED);
    icon(ui, pic.center(), 20.0, Icon::Grid, SOFT);
    let x = pic.right() + 12.0;
    let y = r.center().y;
    put(ui, pos2(x, y - 10.0), Align2::LEFT_CENTER, name, semi(sz(17.0, 18.0)), TEXT);
    put(ui, pos2(x, y + 11.0), Align2::LEFT_CENTER, detail, body(sz(15.0, 17.0)), SOFT);
    hit
}

pub fn list_picture(row: Rect) -> Rect {
    let s = vec2(sz(75.0, 80.0), sz(35.0, 37.0));
    Rect::from_min_size(pos2(row.left() + 12.0, row.center().y - s.y / 2.0), s)
}

/// Below the name in a list.
pub enum Under<'a> {
    Meter(u64, u64),
    Text(&'a str, Color32),
    Progress(f32),
}

pub struct Item<'a> {
    pub on: bool,
    pub live: bool,
    pub faded: bool,
    pub tag: &'a str,
    pub under: Under<'a>,
}

impl FgSlimApp {
    pub fn draw(&mut self, ctx: &egui::Context) {
        let view = self.view();
        let slice = std::mem::take(&mut self.slice);
        self.top_bar(ctx);
        let running = self.job.as_ref().is_some_and(|j| !j.kind.in_background());
        if running {
            self.running(ctx);
        } else if self.outcome.is_some() {
            self.finished(ctx, &view);
        } else if self.page == Page::Settings {
            self.settings(ctx);
        } else if !view.games.iter().any(|g| installed(g) || g.has_backup) {
            self.nothing_yet(ctx, &view);
        } else if self.page == Page::Restore {
            self.restore(ctx, &view);
        } else {
            self.library(ctx, &view, slice);
        }
        if self.slice != slice {
            // The bar at the bottom is drawn before the choices, so it catches up now.
            ctx.request_repaint();
        }
        self.dialogs(ctx, &view);
    }

    fn top_bar(&mut self, ctx: &egui::Context) {
        let still = !self.job.as_ref().is_some_and(|j| !j.kind.in_background()) && self.outcome.is_none();
        zone(Zone::Top);
        let frame = Frame::none().fill(EDGE);
        TopBottomPanel::top("tabs").exact_height(sz(54.0, 66.0)).frame(frame).show(ctx, |ui| {
            let r = ui.max_rect();
            let mut x = r.left() + 12.0;
            if nav::pad() && still {
                x += key(ui, pos2(x, r.center().y), "L1", SOFT) + 6.0;
            }
            for (page, name, glyph) in [
                (Page::Games, "Games", Icon::List),
                (Page::Restore, "Restore", Icon::Undo),
                (Page::Settings, "Settings", Icon::Sliders),
            ] {
                let font = semi(sz(16.0, 19.0));
                let words = ui.painter().layout_no_wrap(name.to_owned(), font.clone(), TEXT).size().x;
                let tab = Rect::from_min_size(pos2(x, r.top()), vec2(words + 64.0, r.height()));
                x = tab.right();
                let sense = if still { Sense::click() } else { Sense::hover() };
                let resp = ui.interact(tab, Id::new(name), sense);
                let on = self.heading_for() == page;
                let t = ctx.animate_bool(resp.id, on || (still && resp.hovered()));
                let color = mix(SOFT, TEXT, t);
                let color = if still { color } else { mix(EDGE, color, 0.5) };
                icon(ui, pos2(tab.left() + 26.0, tab.center().y), 20.0, glyph, color);
                put(ui, pos2(tab.left() + 46.0, tab.center().y), Align2::LEFT_CENTER, name, font, color);
                if on {
                    let line = Rect::from_min_max(
                        pos2(tab.left() + 16.0, tab.bottom() - 3.0),
                        pos2(tab.right() - 16.0, tab.bottom()),
                    );
                    ui.painter().rect_filled(line, 0.0, if still { ACCENT } else { mix(EDGE, ACCENT, 0.5) });
                }
                resp.widget_info(|| WidgetInfo::selected(WidgetType::SelectableLabel, still, on, name));
                if still && nav::add(ui, &resp, nav::What::Button, false) {
                    self.open_page(page);
                }
                if still {
                    resp.on_hover_cursor(CursorIcon::PointingHand);
                }
            }
            if nav::pad() && still {
                key(ui, pos2(x + 6.0, r.center().y), "R1", SOFT);
            }
            if still {
                self.check_again(ui, r);
            }
        });
    }

    fn check_again(&mut self, ui: &Ui, r: Rect) {
        let waiting = match &self.job {
            Some(j) => Some(match j.kind {
                JobKind::RemoveCopy => "Removing safety copies".to_string(),
                JobKind::SteamSetup => "Restarting Steam".to_string(),
                _ => "Opening Steam".to_string(),
            }),
            None if self.loading => Some(match self.checked {
                (0, _) | (_, 0) => "Checking your games".to_string(),
                (n, all) => format!("Checking your games, {n} of {all}"),
            }),
            None => None,
        };
        let font = body(sz(15.0, 17.0));
        if let Some(text) = waiting {
            let w = put(ui, pos2(r.right() - 24.0, r.center().y), Align2::RIGHT_CENTER, &text, font, SOFT);
            spinner(ui, pos2(r.right() - 24.0 - w - 19.0, r.center().y), 8.0);
            return;
        }
        let b = Button { kind: Kind::Quiet, icon: Some(Icon::Refresh), ..plain("Check again") }.key("Y");
        let s = b.size(ui);
        let at = Rect::from_min_size(pos2(r.right() - s.x - 24.0, r.center().y - s.y / 2.0), s);
        if b.at(ui, at) {
            self.act = Some(Act::Rescan);
        }
        let Some(when) = self.checked_at else { return };
        let text = match when.elapsed().as_secs() / 60 {
            0 => "Checked just now".to_string(),
            1 => "Checked a minute ago".to_string(),
            m if m < 90 => format!("Checked {m} minutes ago"),
            _ => "Checked a while ago".to_string(),
        };
        put(ui, pos2(at.left() - 12.0, r.center().y), Align2::RIGHT_CENTER, &text, body(sz(13.0, 15.0)), DIM);
    }

    /// The bar at the bottom. `add` gets the space inside it.
    pub fn footer(&mut self, ctx: &egui::Context, add: impl FnOnce(&mut Self, &mut Ui, Rect)) {
        zone(Zone::Main);
        TopBottomPanel::bottom("footer")
            .exact_height(80.0)
            .show_separator_line(false)
            .frame(Frame::none().fill(EDGE))
            .show(ctx, |ui| {
                let r = ui.max_rect();
                ui.painter().rect_filled(r.with_max_y(r.top() + 1.0), 0.0, LINE);
                ui.multiply_opacity(self.shown);
                add(self, ui, Rect::from_min_max(pos2(r.left() + 22.0, r.top()), pos2(r.right() - 24.0, r.bottom())));
            });
    }

    /// The list on the left.
    pub fn side(&mut self, ctx: &egui::Context, id: &str, add: impl FnOnce(&mut Self, &mut Ui)) {
        nav::scrolling_zone(Zone::List);
        SidePanel::left("side")
            .exact_width(sz(400.0, 396.0))
            .resizable(false)
            .show_separator_line(false)
            .frame(Frame::none().fill(SIDE))
            .show(ctx, |ui| {
                let r = ui.max_rect();
                ui.painter().rect_filled(r.with_min_x(r.right() - 1.0), 0.0, LINE);
                ui.multiply_opacity(self.shown);
                ScrollArea::vertical().id_salt(id).auto_shrink(false).show(ui, |ui| {
                    Frame::none().inner_margin(Margin::symmetric(10.0, 0.0)).show(ui, |ui| {
                        ui.set_width(ui.available_width());
                        add(self, ui);
                        ui.add_space(14.0);
                    });
                });
            });
        zone(Zone::Main);
    }

    /// The page itself, which scrolls. `middle` centres it in the window.
    pub fn pane(&mut self, ctx: &egui::Context, max_w: f32, middle: bool, add: impl FnOnce(&mut Self, &mut Ui)) {
        nav::scrolling_zone(Zone::Main);
        CentralPanel::default().frame(Frame::none().fill(GROUND)).show(ctx, |ui| {
            ui.multiply_opacity(self.shown);
            let mut area = ScrollArea::vertical().id_salt("page").auto_shrink(false);
            if std::mem::take(&mut self.fresh) {
                area = area.vertical_scroll_offset(0.0);
            }
            area.show(ui, |ui| {
                if self.dialog.is_none() {
                    let by = nav::take_scroll();
                    if by != 0.0 {
                        ui.scroll_with_delta(vec2(0.0, by));
                    }
                }
                let full = ui.available_width();
                let w = (full - 68.0).min(max_w);
                let left = if middle { (full - w) / 2.0 } else { 34.0 };
                let top = sz(24.0, 14.0);
                let at = ui.cursor().min + vec2(left, top);
                let max = Rect::from_min_size(at, vec2(w, f32::INFINITY));
                let inner = ui.allocate_new_ui(UiBuilder::new().max_rect(max), |ui| {
                    ui.set_width(w);
                    self.show_note(ui);
                    add(self, ui);
                });
                ui.advance_cursor_after_rect(inner.response.rect);
                ui.add_space(28.0);
            });
        });
    }

    fn show_note(&mut self, ui: &mut Ui) {
        let error = self.load_error.clone().map(|e| Note { text: format!("Couldn't check your games. {e}"), bad: true });
        let Some(note) = error.or(self.note.take()) else { return };
        let w = ui.available_width();
        let g = wrap(ui, &note.text, body(sz(16.0, 18.0)), TEXT, w - 64.0);
        let (r, resp) = ui.allocate_exact_size(vec2(w, g.size().y + 24.0), Sense::hover());
        ui.painter().rect_filled(r, Rounding::same(R), PANEL);
        let edge = if note.bad { WARN } else { ACCENT };
        ui.painter().rect_stroke(r.shrink(0.5), Rounding::same(R), Stroke::new(1.0_f32, mix(PANEL, edge, 0.6)));
        let glyph = if note.bad { Icon::Warn } else { Icon::Check };
        icon(ui, pos2(r.left() + 26.0, r.center().y), 20.0, glyph, edge);
        galley(ui, pos2(r.left() + 48.0, r.top() + 12.0), g);
        resp.widget_info(|| WidgetInfo::labeled(WidgetType::Label, true, &note.text));
        ui.add_space(18.0);
        if self.load_error.is_none() {
            self.note = Some(note);
        }
    }

    /// One game in the list on the left. True when it was picked.
    pub fn game_row(&mut self, ui: &mut Ui, g_id: &str, name: &str, art: &str, item: Item) -> bool {
        let tex = self.texture(art);
        let before = ui.opacity();
        if self.waits(g_id) {
            ui.multiply_opacity(0.4);
        }
        let hit = self.paint_row(ui, tex, g_id, name, item);
        ui.set_opacity(before);
        hit
    }

    /// This game still has to be checked, so the list is not up to date yet.
    fn waits(&self, g_id: &str) -> bool {
        self.loading && self.job.is_none() && self.outcome.is_none() && !self.seen.contains(g_id)
    }

    fn paint_row(&self, ui: &mut Ui, tex: Option<TextureHandle>, g_id: &str, name: &str, item: Item) -> bool {
        let (r, hit) = list_row(ui, Id::new(("game", g_id)), name, item.on, item.live);
        if !ui.is_rect_visible(r) {
            return hit;
        }
        let pic = list_picture(r);
        let light = if item.faded { 0.5 } else { 1.0 };
        picture(ui, tex.as_ref(), pic, light);
        let back = if item.on { LINE } else { SIDE };
        let (x, y, right) = (pic.right() + 12.0, r.center().y, r.right() - 12.0);
        let mut w = right - x;
        if !item.tag.is_empty() {
            let font = semi(sz(14.0, 16.0));
            w -= put(ui, pos2(right, y - 11.0), Align2::RIGHT_CENTER, item.tag, font, ACCENT) + 8.0;
        }
        let font = semi(sz(16.0, 18.0));
        let color = if item.faded { mix(back, TEXT, 0.6) } else { TEXT };
        let g = line(ui, name, font.clone(), color, w);
        put_galley(ui, pos2(x, y - 11.0), g, font);
        let below = Rect::from_min_max(pos2(x, y + 1.0), pos2(right, y + 21.0));
        match item.under {
            Under::Meter(from, to) => mini(ui, below, from, to, back),
            Under::Text(text, color) => {
                let font = body(sz(15.0, 17.0));
                let g = line(ui, text, font.clone(), color, below.width());
                put_galley(ui, below.left_center(), g, font);
            }
            Under::Progress(done) => {
                let text = format!("{:.0}%", (done * 100.0).floor());
                put(ui, below.right_center(), Align2::RIGHT_CENTER, &text, semi(sz(15.0, 17.0)), TEXT);
                let bar = Rect::from_center_size(below.center(), vec2(below.width(), 7.0));
                progress(ui, bar.with_max_x(bar.right() - 52.0), done, ACCENT);
            }
        }
        hit
    }

    /// Instead of a page while the games are being checked.
    pub fn checking(&mut self, ctx: &egui::Context, title: &str, text: &str) {
        self.pane(ctx, 560.0, true, |app, ui| {
            ui.add_space((ctx.screen_rect().height() * 0.24).max(20.0));
            let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 44.0), Sense::hover());
            spinner(ui, pos2(r.left() + 16.0, r.center().y), 16.0);
            put(ui, pos2(r.left() + 48.0, r.center().y), Align2::LEFT_CENTER, title, semi(sz(28.0, 30.0)), TEXT);
            ui.add_space(8.0);
            label(ui, text, body(sz(16.0, 18.0)), SOFT);
            ui.add_space(22.0);
            let (n, all) = app.checked;
            let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 10.0), Sense::hover());
            progress(ui, r, n as f32 / all.max(1) as f32, BLUE);
            ui.add_space(10.0);
            let count = if n > 0 { format!("{n} of {all} games checked") } else { "Reading your Steam library".to_string() };
            label(ui, &count, body(sz(15.0, 17.0)), SOFT);
        });
    }

    /// Before the first check is done, or when there is nothing to work with.
    fn nothing_yet(&mut self, ctx: &egui::Context, view: &View) {
        if self.loading {
            let text = "The first check takes about a minute. After that, only games that changed are checked again.";
            return self.checking(ctx, "Looking for your games", text);
        }
        zone(Zone::Main);
        self.pane(ctx, 620.0, true, |app, ui| {
            let room = ctx.screen_rect().height();
            ui.add_space((room * 0.22).max(20.0));
            let failed = app.load_error.is_some();
            let title = if failed { "That didn't work" } else { "No supported games found" };
            label(ui, title, semi(sz(28.0, 30.0)), TEXT);
            ui.add_space(6.0);
            let text = if failed {
                "Your games couldn't be checked. Nothing was changed."
            } else {
                "Install one of these in Steam, or add the Steam folder your games are in."
            };
            label(ui, text, body(sz(16.0, 18.0)), SOFT);
            if !failed && !view.games.is_empty() {
                ui.add_space(12.0);
                let names: Vec<String> = view.games.iter().map(|g| g.name.clone()).collect();
                label(ui, &format!("{}.", friendly::join(&names)), body(sz(16.0, 18.0)), SOFT);
            }
            ui.add_space(22.0);
            ui.horizontal(|ui| {
                ui.spacing_mut().item_spacing.x = 10.0;
                if primary("Try again").show(ui) {
                    app.act = Some(Act::Rescan);
                }
                if plain("Add a folder").show(ui) {
                    app.act = Some(Act::AddGameFolder);
                }
            });
        });
    }
}

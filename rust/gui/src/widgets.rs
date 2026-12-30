//! Small hand-painted controls shared by every page.

use crate::friendly::size;
use crate::nav::{self, What};
use crate::theme::*;
use eframe::egui::{
    self, pos2, text::LayoutJob, vec2, Align2, Color32, CursorIcon, FontId, Galley, Id, Pos2, Rect,
    Response, Rounding, Sense, Shape, Stroke, TextFormat, Ui, Vec2, WidgetInfo, WidgetType,
};
use std::sync::Arc;

// ---------- Text ----------

/// Lines of about the same length, so no word is left alone on the last one.
pub fn wrap(ui: &Ui, text: &str, font: FontId, color: Color32, width: f32) -> Arc<Galley> {
    let lay = |w: f32| ui.painter().layout(text.to_owned(), font.clone(), color, w);
    let width = width.max(20.0);
    let full = lay(width);
    let rows = full.rows.len();
    if !(2..=4).contains(&rows) {
        return full;
    }
    let (mut low, mut high) = (width * 0.5, width);
    for _ in 0..6 {
        let mid = (low + high) / 2.0;
        if lay(mid).rows.len() <= rows {
            high = mid;
        } else {
            low = mid;
        }
    }
    lay(high)
}

/// One line, cut with an ellipsis when it does not fit.
pub fn line(ui: &Ui, text: &str, font: FontId, color: Color32, width: f32) -> Arc<Galley> {
    let mut job = LayoutJob::single_section(text.to_owned(), TextFormat::simple(font, color));
    job.wrap.max_width = width.max(20.0);
    job.wrap.max_rows = 1;
    job.wrap.break_anywhere = true;
    ui.fonts(|f| f.layout_job(job))
}

/// Pieces of text in different styles on one line.
pub fn pieces(ui: &Ui, parts: &[(&str, FontId, Color32)]) -> Arc<Galley> {
    let mut job = LayoutJob::default();
    for (text, font, color) in parts {
        job.append(text, 0.0, TextFormat::simple(font.clone(), *color));
    }
    ui.fonts(|f| f.layout_job(job))
}

/// A line of text by the middle of its capital letters, which is where it looks centred.
/// Returns how wide it is.
pub fn put(ui: &Ui, at: Pos2, align: Align2, text: &str, font: FontId, color: Color32) -> f32 {
    let g = ui.painter().layout_no_wrap(text.to_owned(), font.clone(), color);
    let x = align.anchor_size(at, g.size()).left();
    let w = g.size().x;
    put_galley(ui, pos2(x, at.y), g, font);
    w
}

/// Same, for one line that is already laid out. `at` is the middle of its left side.
pub fn put_galley(ui: &Ui, at: Pos2, g: Arc<Galley>, font: FontId) {
    let caps = ui.painter().layout_no_wrap("H".to_owned(), font, TEXT);
    ui.painter().galley(pos2(at.x, at.y - caps.mesh_bounds.center().y), g, TEXT);
}

pub fn galley(ui: &Ui, at: Pos2, g: Arc<Galley>) {
    ui.painter().galley(at, g, TEXT);
}

pub fn label(ui: &mut Ui, text: &str, font: FontId, color: Color32) -> Response {
    let g = wrap(ui, text, font, color, ui.available_width());
    let (r, resp) = ui.allocate_exact_size(g.size(), Sense::hover());
    galley(ui, r.min, g);
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Label, true, text));
    resp
}

/// Lines that each start with a word saying what the rest is about.
pub struct Labeled(Vec<(Arc<Galley>, Arc<Galley>)>);

impl Labeled {
    pub fn new(ui: &Ui, lines: &[(&str, String)], width: f32) -> Self {
        let font = body(sz(14.5, 16.5));
        let lay = |text: &str, color, w: f32| ui.painter().layout(text.to_owned(), font.clone(), color, w);
        let indent = Self::indent();
        let line = |(label, text): &(&str, String)| {
            (lay(label, DIM, indent), lay(text, SOFT, (width - indent).max(20.0)))
        };
        Self(lines.iter().map(line).collect())
    }

    fn indent() -> f32 {
        sz(68.0, 76.0)
    }

    pub fn height(&self) -> f32 {
        self.0.iter().map(|l| l.1.size().y).sum()
    }

    pub fn paint(self, ui: &Ui, mut at: Pos2) {
        for (label, text) in self.0 {
            let h = text.size().y;
            galley(ui, at, label);
            galley(ui, at + vec2(Self::indent(), 0.0), text);
            at.y += h;
        }
    }
}

/// A thin line across the page.
pub fn rule(ui: &mut Ui) {
    let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 1.0), Sense::hover());
    ui.painter().rect_filled(r, 0.0, LINE);
}

// ---------- Icons ----------

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Icon {
    List,
    Undo,
    Sliders,
    Refresh,
    Grid,
    Check,
    Warn,
}

/// Drawn from lines on a 20 by 20 grid, so they are sharp at any size and need no icon font.
pub fn icon(ui: &Ui, center: Pos2, size: f32, which: Icon, color: Color32) {
    let k = size / 20.0;
    let stroke = Stroke::new(if which == Icon::Check { 1.9 } else { 1.6 } * k.max(0.8), color);
    let p = ui.painter();
    let at = |x: f32, y: f32| center + vec2(x - 10.0, y - 10.0) * k;
    let path = |points: &[(f32, f32)]| {
        p.add(Shape::line(points.iter().map(|(x, y)| at(*x, *y)).collect(), stroke));
    };
    let arc = |cx: f32, cy: f32, r: f32, from: f32, sweep: f32| {
        let points = (0..=32).map(|i| {
            let a = (from + sweep * i as f32 / 32.0).to_radians();
            at(cx + r * a.cos(), cy + r * a.sin())
        });
        p.add(Shape::line(points.collect(), stroke));
    };
    match which {
        Icon::List => {
            for y in [4.5, 10.0, 15.5] {
                path(&[(3.0, y), (17.0, y)]);
            }
        }
        Icon::Undo => {
            path(&[(4.0, 4.0), (4.0, 9.0), (9.0, 9.0)]);
            arc(10.4, 11.5, 6.5, -157.5, 327.5);
        }
        Icon::Refresh => {
            path(&[(16.0, 4.0), (16.0, 8.5), (11.5, 8.5)]);
            arc(10.0, 11.2, 6.3, -25.3, -336.4);
        }
        Icon::Sliders => {
            path(&[(3.0, 6.0), (10.0, 6.0)]);
            path(&[(14.0, 6.0), (17.0, 6.0)]);
            path(&[(3.0, 14.0), (6.0, 14.0)]);
            path(&[(10.0, 14.0), (17.0, 14.0)]);
            p.circle_stroke(at(12.0, 6.0), 2.0 * k, stroke);
            p.circle_stroke(at(8.0, 14.0), 2.0 * k, stroke);
        }
        Icon::Grid => {
            for (x, y) in [(3.5, 3.5), (11.5, 3.5), (3.5, 11.5), (11.5, 11.5)] {
                p.rect_stroke(Rect::from_min_max(at(x, y), at(x + 5.0, y + 5.0)), 0.5, stroke);
            }
        }
        Icon::Check => path(&[(4.0, 10.5), (8.0, 14.5), (16.0, 5.5)]),
        Icon::Warn => {
            path(&[(10.0, 3.5), (17.5, 16.5), (2.5, 16.5), (10.0, 3.5), (10.4, 4.2)]);
            path(&[(10.0, 8.5), (10.0, 12.3)]);
            p.circle_filled(at(10.0, 14.4), 0.95 * k, color);
        }
    }
}

/// A tick in a filled circle.
pub fn tick(ui: &Ui, center: Pos2, radius: f32) {
    ui.painter().circle_filled(center, radius, BLUE);
    icon(ui, center, radius * 1.25, Icon::Check, Color32::WHITE);
}

// ---------- Movement ----------

/// Shortens to nothing when Windows is set to show no animations.
pub fn secs(ctx: &egui::Context, wanted: f32) -> f32 {
    if ctx.style().animation_time == 0.0 { 0.0 } else { wanted }
}

/// Goes from 0 to 1 each time something comes on screen.
pub fn appear(ctx: &egui::Context, id: Id, wanted: f32) -> f32 {
    entrance(ctx, id, wanted, true)
}

/// Goes from 1 to 0 for something that is on its way out since `since`.
pub fn fade_out(ctx: &egui::Context, since: f64, wanted: f32) -> f32 {
    let wanted = secs(ctx, wanted);
    let past = (ctx.input(|i| i.time) - since) as f32;
    if past >= wanted {
        return 0.0;
    }
    ctx.request_repaint();
    1.0 - (past / wanted).clamp(0.0, 1.0)
}

/// A turning ring, for work that is going on. Stands still without animations.
pub fn spinner(ui: &Ui, center: Pos2, r: f32) {
    let ctx = ui.ctx();
    let mut from = -90.0_f32;
    if secs(ctx, 1.0) > 0.0 {
        from += (ctx.input(|i| i.time) * 300.0 % 360.0) as f32;
        // Smooth enough for something this small, at a fraction of the work.
        ctx.request_repaint_after(std::time::Duration::from_millis(40));
    }
    let w = (r * 0.24).max(2.0);
    let p = ui.painter();
    p.circle_stroke(center, r - w / 2.0, Stroke::new(w, LINE));
    let points = (0..=20).map(|i| {
        let a = (from + 100.0 * i as f32 / 20.0).to_radians();
        center + (r - w / 2.0) * vec2(a.cos(), a.sin())
    });
    p.add(Shape::line(points.collect(), Stroke::new(w, ACCENT)));
}

fn entrance(ctx: &egui::Context, id: Id, wanted: f32, every_time: bool) -> f32 {
    let (now, pass) = (ctx.input(|i| i.time), ctx.cumulative_pass_nr());
    let start = ctx.data_mut(|d| {
        let seen = d.get_temp_mut_or(id, (now, pass));
        if every_time && pass > seen.1 + 1 {
            seen.0 = now;
        }
        seen.1 = pass;
        seen.0
    });
    let wanted = secs(ctx, wanted);
    let past = (now - start) as f32;
    if past >= wanted {
        return 1.0;
    }
    ctx.request_repaint();
    1.0 - (1.0 - (past / wanted).clamp(0.0, 1.0)).powi(3)
}

pub fn mix(a: Color32, b: Color32, t: f32) -> Color32 {
    let f = |x: u8, y: u8| (x as f32 + (y as f32 - x as f32) * t).round() as u8;
    Color32::from_rgb(f(a.r(), b.r()), f(a.g(), b.g()), f(a.b(), b.b()))
}

fn glow(ui: &Ui, resp: &Response) -> f32 {
    ui.ctx().animate_bool(resp.id, resp.hovered())
}

// ---------- Buttons ----------

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    /// The one main action on a page.
    Main,
    Plain,
    /// Small and dark, for things on the side.
    Quiet,
}

/// The name of a controller button, in a small frame.
pub fn key(ui: &Ui, left: Pos2, name: &str, color: Color32) -> f32 {
    let font = semi(14.0);
    let g = ui.painter().layout_no_wrap(name.to_owned(), font.clone(), color);
    let w = (g.size().x + 12.0).max(26.0);
    let r = Rect::from_min_size(left - vec2(0.0, 13.0), vec2(w, 26.0));
    let round = if name.len() > 1 { R } else { 13.0 };
    ui.painter().rect_stroke(r.shrink(0.75), round, Stroke::new(1.5_f32, color));
    let x = r.center().x - g.size().x / 2.0;
    put_galley(ui, pos2(x, left.y), g, font);
    w
}

/// How a button looks and behaves.
pub struct Button<'a> {
    pub text: &'a str,
    pub kind: Kind,
    /// Shown while a controller is used.
    pub key: Option<&'static str>,
    pub icon: Option<Icon>,
    pub enabled: bool,
    pub large: bool,
    /// Where the outline starts on this page.
    pub first: bool,
}

pub fn plain(text: &str) -> Button<'_> {
    Button {
        text,
        kind: Kind::Plain,
        key: None,
        icon: None,
        enabled: true,
        large: false,
        first: false,
    }
}

pub fn primary(text: &str) -> Button<'_> {
    Button { kind: Kind::Main, first: true, ..plain(text) }
}

impl Button<'_> {
    pub fn on(self, enabled: bool) -> Self {
        Self { enabled, ..self }
    }
    pub fn large(self) -> Self {
        Self { large: true, ..self }
    }
    pub fn key(self, key: &'static str) -> Self {
        Self { key: Some(key), ..self }
    }

    fn font(&self) -> FontId {
        semi(match self.kind {
            Kind::Quiet => sz(14.0, 16.0),
            _ if self.large => sz(17.0, 18.0),
            _ => sz(16.0, 18.0),
        })
    }

    fn lead(&self) -> f32 {
        match (self.key.filter(|_| nav::pad()), self.icon) {
            (Some(k), _) => 36.0 + (k.len() as f32 - 1.0) * 8.0,
            (None, Some(_)) => if self.kind == Kind::Quiet { 23.0 } else { 30.0 },
            _ => 0.0,
        }
    }

    pub fn size(&self, ui: &Ui) -> Vec2 {
        let words = ui.painter().layout_no_wrap(self.text.to_owned(), self.font(), TEXT);
        let (pad, h) = match self.kind {
            Kind::Quiet => (12.0, sz(32.0, 42.0)),
            _ if self.large => (26.0, 48.0),
            _ => (18.0, sz(40.0, 50.0)),
        };
        vec2(words.size().x + self.lead() + pad * 2.0, h)
    }

    /// Takes up room in the layout.
    pub fn show(self, ui: &mut Ui) -> bool {
        let size = self.size(ui);
        let (rect, _) = ui.allocate_exact_size(size, Sense::hover());
        self.at(ui, rect)
    }

    pub fn at(self, ui: &Ui, rect: Rect) -> bool {
        let sense = if self.enabled { Sense::click() } else { Sense::hover() };
        let resp = ui.interact(rect, ui.id().with(("button", self.text)), sense);
        let (fill, hover, fg) = match self.kind {
            Kind::Main => (BLUE, BLUE_HI, Color32::WHITE),
            Kind::Plain => (RAISED, HOVER, TEXT),
            Kind::Quiet => (SIDE, RAISED, mix(SOFT, TEXT, glow(ui, &resp))),
        };
        let t = if self.enabled { glow(ui, &resp) } else { 0.0 };
        let fade = |c: Color32| if self.enabled { c } else { mix(GROUND, c, 0.45) };
        let p = ui.painter();
        p.rect_filled(rect, Rounding::same(R), fade(mix(fill, hover, t)));
        if self.kind != Kind::Main {
            p.rect_stroke(rect.shrink(0.5), Rounding::same(R), Stroke::new(1.0_f32, fade(LINE)));
        }
        let fg = fade(fg);
        let g = p.layout_no_wrap(self.text.to_owned(), self.font(), fg);
        let lead = self.lead();
        let mut at = pos2(rect.center().x - (g.size().x + lead) / 2.0, rect.center().y);
        if let Some(k) = self.key.filter(|_| nav::pad()) {
            key(ui, at, k, fg);
        } else if let Some(i) = self.icon {
            let size = if self.kind == Kind::Quiet { 15.0 } else { 19.0 };
            icon(ui, at + vec2(size / 2.0, 0.0), size, i, fg);
        }
        at.x += lead;
        put_galley(ui, at, g, self.font());
        resp.widget_info(|| WidgetInfo::labeled(WidgetType::Button, self.enabled, self.text));
        if !self.enabled {
            return false;
        }
        let what = if self.first { What::First } else { What::Button };
        nav::add(ui, &resp, what, false)
            | resp.on_hover_cursor(CursorIcon::PointingHand).clicked()
    }
}

pub fn link(ui: &mut Ui, text: &str) -> bool {
    let font = semi(sz(16.0, 18.0));
    let g = ui.painter().layout_no_wrap(text.to_owned(), font, ACCENT);
    let (rect, resp) = ui.allocate_exact_size(g.size(), Sense::click());
    if resp.hovered() {
        let y = rect.bottom() - 2.0;
        ui.painter().hline(rect.x_range(), y, Stroke::new(1.0_f32, ACCENT));
    }
    galley(ui, rect.min, g);
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Link, true, text));
    nav::add(ui, &resp, What::Button, false) | resp.on_hover_cursor(CursorIcon::PointingHand).clicked()
}

// ---------- Choices ----------

/// One row of a few choices, with a block that slides to the picked one. The first choice keeps
/// everything, so the block only turns blue for the others.
pub fn segments(ui: &Ui, rect: Rect, id: Id, names: &[&str], current: usize) -> Option<usize> {
    let p = ui.painter();
    p.rect_filled(rect, Rounding::same(R), WELL);
    let pad = sz(3.0, 4.0);
    let inner = rect.shrink(pad);
    let each = inner.width() / names.len() as f32;
    let spot = |at: f32| {
        Rect::from_min_size(inner.min + vec2(each * at, 0.0), vec2(each, inner.height()))
    };
    let at = ui.ctx().animate_value_with_time(id.with("at"), current as f32, secs(ui.ctx(), 0.11));
    let cut = ui.ctx().animate_bool(id.with("cut"), current > 0);
    p.rect_filled(spot(at), Rounding::same(R - 2.0), mix(HOVER, BLUE, cut));
    let mut picked = None;
    // Only the whole row can have the outline, not each choice.
    let sense = Sense { click: true, drag: false, focusable: false };
    for (i, name) in names.iter().enumerate() {
        let r = spot(i as f32);
        let resp = ui.interact(r, id.with(i), sense);
        let on = i == current;
        let color = if on { Color32::WHITE } else { mix(SOFT, TEXT, glow(ui, &resp)) };
        put(ui, r.center(), Align2::CENTER_CENTER, name, semi(sz(15.0, 17.0)), color);
        resp.widget_info(|| WidgetInfo::selected(WidgetType::RadioButton, true, on, *name));
        if resp.on_hover_cursor(CursorIcon::PointingHand).clicked() {
            picked = Some(i);
        }
    }
    picked
}

/// A row that asks one thing: what it is, the choices, and the space it is about.
pub struct Ask<'a> {
    pub id: Id,
    pub title: &'a str,
    pub detail: &'a str,
    pub names: &'a [&'static str],
    pub current: usize,
    pub bytes: u64,
    /// The space really goes with the current choice.
    pub going: bool,
}

/// Returns the new choice, and whether the row is being looked at.
pub fn ask_row(ui: &mut Ui, a: Ask) -> (Option<usize>, bool) {
    let w = ui.available_width();
    let (gap, amount) = (sz(20.0, 16.0), sz(72.0, 78.0));
    let seg_w = sz(276.0, 300.0);
    let tw = w - amount - seg_w - gap * 2.0;
    let title = wrap(ui, a.title, semi(sz(17.0, 19.0)), TEXT, tw);
    let detail = wrap(ui, a.detail, body(sz(15.0, 17.0)), SOFT, tw);
    let text_h = title.size().y + detail.size().y;
    let h = (text_h + sz(18.0, 14.0)).max(sz(64.0, 66.0));
    let (rect, _) = ui.allocate_exact_size(vec2(w, h), Sense::hover());
    let sense = Sense { click: false, drag: false, focusable: true };
    let resp = ui.interact(rect.expand2(vec2(10.0, 0.0)), a.id, sense);
    ui.painter().rect_filled(rect.with_max_y(rect.top() + 1.0), 0.0, LINE);
    let y = rect.center().y - text_h / 2.0;
    let th = title.size().y;
    galley(ui, pos2(rect.left(), y), title);
    galley(ui, pos2(rect.left(), y + th), detail);

    let seg_h = sz(38.0, 50.0);
    let right = rect.right() - amount - gap;
    let seg = Rect::from_min_size(
        pos2(right - seg_w, rect.center().y - seg_h / 2.0),
        vec2(seg_w, seg_h),
    );
    let mut picked = segments(ui, seg, a.id, a.names, a.current);
    let (text, font, color) = match a.bytes {
        0 => ("Nothing".to_string(), body(sz(16.0, 18.0)), DIM),
        b if a.going => (size(b), semi(sz(16.0, 18.0)), TEXT),
        b => (size(b), body(sz(16.0, 18.0)), DIM),
    };
    let at = pos2(rect.right(), rect.center().y);
    put(ui, at, Align2::RIGHT_CENTER, &text, font, color);

    let choice = a.names[a.current];
    resp.widget_info(|| {
        let text = format!("{}: {choice}. {text}", a.title);
        WidgetInfo::labeled(WidgetType::RadioGroup, true, text)
    });
    nav::add(ui, &resp, What::Choices, false);
    if let Some(by) = nav::turned(a.id) {
        let n = a.names.len() as i32;
        let to = a.current as i32 + if by == 0 { 1 } else { by };
        let to = if by == 0 { to % n } else { to.clamp(0, n - 1) };
        picked = Some(to as usize);
    }
    let looked_at = if nav::keys() { resp.has_focus() } else { resp.contains_pointer() };
    (picked.filter(|p| *p != a.current), looked_at)
}

/// One of a few options with an explanation. True when it was picked.
pub fn option_card(ui: &mut Ui, title: &str, detail: &str, on: bool, width: f32, height: &mut f32) -> bool {
    let tw = width - 16.0 * 2.0 - 30.0;
    let a = wrap(ui, title, semi(sz(16.0, 18.0)), TEXT, tw);
    let b = wrap(ui, detail, body(sz(15.0, 17.0)), SOFT, tw);
    // As tall as the ones before it.
    let h = (a.size().y + b.size().y + 2.0 + 28.0).max(*height);
    *height = h;
    let (rect, resp) = ui.allocate_exact_size(vec2(width, h), Sense::click());
    let t = glow(ui, &resp);
    let fill = if on { RAISED } else { mix(PANEL, RAISED, t) };
    let p = ui.painter();
    p.rect_filled(rect, Rounding::same(R), fill);
    let edge = if on { ACCENT } else { LINE };
    p.rect_stroke(rect.shrink(0.5), Rounding::same(R), Stroke::new(1.0_f32, edge));
    let dot = rect.min + vec2(25.0, 14.0 + a.size().y / 2.0);
    radio(ui, dot, 9.0, on);
    let at = rect.min + vec2(46.0, 14.0);
    let below = at + vec2(0.0, a.size().y + 2.0);
    galley(ui, at, a);
    galley(ui, below, b);
    resp.widget_info(|| WidgetInfo::selected(WidgetType::RadioButton, true, on, title));
    nav::add(ui, &resp, What::Button, on) | resp.on_hover_cursor(CursorIcon::PointingHand).clicked()
}

pub fn radio(ui: &Ui, center: Pos2, r: f32, on: bool) {
    let stroke = if on { Stroke::new(r * 0.55, ACCENT) } else { Stroke::new(2.0_f32, SOFT) };
    ui.painter().circle_stroke(center, r - stroke.width / 2.0, stroke);
}

// ---------- Storage ----------

/// What stays in grey and what goes in blue. `slice` of what goes can be lit up.
pub fn bar(ui: &Ui, rect: Rect, stays: f32, slice: f32, back: Color32) {
    let p = ui.painter();
    let id = ui.id().with(("bar", rect.min.x as i32, rect.min.y as i32));
    let ctx = ui.ctx();
    let stays = ctx.animate_value_with_time(id, stays.clamp(0.0, 1.0), secs(ctx, 0.16));
    p.rect_filled(rect, Rounding::same(2.0), BLUE);
    let split = rect.left() + rect.width() * stays;
    if slice > 0.0 {
        let to = (split + rect.width() * slice).min(rect.right());
        p.rect_filled(rect.with_min_x(split).with_max_x(to), Rounding::ZERO, SLICE);
    }
    if stays > 0.0 {
        p.rect_filled(rect.with_max_x(split), Rounding::same(2.0), STAYS);
    }
    if stays < 0.998 && stays > 0.002 {
        p.rect_filled(rect.with_min_x(split - 1.0).with_max_x(split + 1.0), 0.0, back);
    }
}

/// How far something is.
pub fn progress(ui: &Ui, rect: Rect, done: f32, fill: Color32) {
    let p = ui.painter();
    p.rect_filled(rect, Rounding::same(2.0), WELL);
    let w = rect.width() * done.clamp(0.0, 1.0);
    if w >= 1.0 {
        p.rect_filled(rect.with_max_x(rect.left() + w), Rounding::same(2.0), fill);
    }
}

/// One bar with a line above it, where every number says what it is.
pub struct Meter<'a> {
    pub from: (u64, &'a str),
    pub to: (u64, &'a str),
    pub slice: u64,
    pub font: f32,
    pub thick: f32,
    pub back: Color32,
}

impl Meter<'_> {
    pub fn height(&self) -> f32 {
        self.font * 1.3 + self.thick * 0.5 + self.thick
    }

    pub fn paint(&self, ui: &Ui, at: Pos2, width: f32) {
        let (a, b) = (format!("{} {}", size(self.from.0), self.from.1), format!("{} {}", size(self.to.0), self.to.1));
        let g = if self.from.0 == self.to.0 {
            pieces(ui, &[(&a, bold(self.font), TEXT)])
        } else {
            pieces(ui, &[
                (&a, body(self.font), SOFT),
                ("   →   ", body(self.font), SOFT),
                (&b, bold(self.font), TEXT),
            ])
        };
        let resp = ui.interact(
            Rect::from_min_size(at, vec2(width, self.height())),
            ui.id().with(("meter", self.from.1, at.y as i32)),
            Sense::hover(),
        );
        resp.widget_info(|| WidgetInfo::labeled(WidgetType::Label, true, format!("{a}, {b}")));
        galley(ui, at, g);
        let y = at.y + self.font * 1.3 + self.thick * 0.5;
        let r = Rect::from_min_size(pos2(at.x, y), vec2(width, self.thick));
        let all = self.from.0.max(1) as f32;
        bar(ui, r, self.to.0 as f32 / all, self.slice as f32 / all, self.back);
    }
}

fn number(bytes: u64) -> String {
    let text = size(bytes);
    text.strip_suffix(" GB").map(str::to_owned).unwrap_or(text)
}

/// The small meter in lists: "141 → 60.5 GB" behind a thin bar.
pub fn mini(ui: &Ui, rect: Rect, from: u64, to: u64, back: Color32) {
    let font = sz(15.0, 17.0);
    let words = sz(112.0, 124.0);
    let (a, b) = (format!("{} → ", number(from)), size(to));
    let g = pieces(ui, &[(&a, body(font), SOFT), (&b, semi(font), TEXT)]);
    let x = rect.right() - g.size().x;
    put_galley(ui, pos2(x, rect.center().y), g, body(font));
    let h = sz(7.0, 8.0);
    let r = Rect::from_min_max(
        pos2(rect.left(), rect.center().y - h / 2.0),
        pos2(rect.right() - words - 11.0, rect.center().y + h / 2.0),
    );
    bar(ui, r, to as f32 / from.max(1) as f32, 0.0, back);
}

// ---------- Pictures ----------

/// Crops to fill, so unusual artwork is never stretched.
pub fn picture(ui: &Ui, tex: Option<&egui::TextureHandle>, rect: Rect, light: f32) {
    let rounding = Rounding::same(3.0);
    let Some(t) = tex else {
        ui.painter().rect_filled(rect, rounding, RAISED);
        return;
    };
    let s: Vec2 = t.size_vec2();
    let (want, have) = (rect.width() / rect.height(), s.x / s.y);
    let uv = if have > want {
        let m = (1.0 - want / have) / 2.0;
        Rect::from_min_max(pos2(m, 0.0), pos2(1.0 - m, 1.0))
    } else {
        let m = (1.0 - have / want) / 2.0;
        Rect::from_min_max(pos2(0.0, m), pos2(1.0, 1.0 - m))
    };
    let shown = entrance(ui.ctx(), Id::new(("loaded", t.id())), 0.15, false);
    if shown < 1.0 {
        ui.painter().rect_filled(rect, rounding, RAISED);
    }
    ui.painter().add(egui::epaint::RectShape {
        rect,
        rounding,
        fill: Color32::WHITE.gamma_multiply(shown * light),
        stroke: Stroke::NONE,
        blur_width: 0.0,
        fill_texture_id: t.id(),
        uv,
    });
}

/// A row in the list on the left, without its contents. True when it was picked.
pub fn list_row(ui: &mut Ui, id: Id, name: &str, on: bool, live: bool) -> (Rect, bool) {
    let h = sz(58.0, 67.0);
    let (rect, _) = ui.allocate_exact_size(vec2(ui.available_width(), h), Sense::hover());
    let sense = if live { Sense::click() } else { Sense::hover() };
    let resp = ui.interact(rect, id, sense);
    let t = if live { glow(ui, &resp) } else { 0.0 };
    let fill = if on { LINE } else { mix(SIDE, RAISED, t) };
    ui.painter().rect_filled(rect, Rounding::same(R), fill);
    if on {
        let r = Rect::from_min_max(
            pos2(rect.left(), rect.top() + 13.0),
            pos2(rect.left() + 3.0, rect.bottom() - 13.0),
        );
        ui.painter().rect_filled(r, Rounding::same(2.0), ACCENT);
    }
    if !live {
        resp.widget_info(|| WidgetInfo::labeled(WidgetType::Label, true, name));
        return (rect, false);
    }
    resp.widget_info(|| WidgetInfo::selected(WidgetType::SelectableLabel, true, on, name));
    let hit = nav::add(ui, &resp, What::Button, on);
    (rect, hit | resp.on_hover_cursor(CursorIcon::PointingHand).clicked())
}

//! Small hand-painted controls shared by every screen.

use crate::theme::*;
use eframe::egui::{
    self, pos2, text::LayoutJob, vec2, Align2, Color32, FontId, Galley, Pos2, Rect, Response,
    Rounding, Sense, Shape, Stroke, TextFormat, Ui, Vec2, WidgetInfo, WidgetType,
};
use std::sync::Arc;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    /// The one main action on a screen.
    Primary,
    Quiet,
    Danger,
    /// Dark button for use on a peach or mint field.
    OnColor,
}

pub fn wrap(ui: &Ui, text: &str, font: FontId, color: Color32, width: f32) -> Arc<Galley> {
    ui.painter().layout(text.to_owned(), font, color, width.max(20.0))
}

/// One line, cut with an ellipsis when it does not fit.
pub fn line(ui: &Ui, text: &str, font: FontId, color: Color32, width: f32) -> Arc<Galley> {
    let mut job = LayoutJob::single_section(text.to_owned(), TextFormat::simple(font, color));
    job.wrap.max_width = width.max(20.0);
    job.wrap.max_rows = 1;
    job.wrap.break_anywhere = true;
    ui.fonts(|f| f.layout_job(job))
}

pub fn label(ui: &mut Ui, text: impl Into<String>, font: FontId, color: Color32) -> Response {
    ui.label(egui::RichText::new(text).font(font).color(color))
}

fn focus_ring(ui: &Ui, resp: &Response, rounding: f32) {
    if resp.has_focus() {
        ui.painter().rect_stroke(
            resp.rect.expand(3.0),
            Rounding::same(rounding + 3.0),
            Stroke::new(2.0_f32, TEXT),
        );
    }
}

pub fn button(ui: &mut Ui, kind: Kind, icon: Option<&str>, text: &str, enabled: bool) -> Response {
    let big = matches!(kind, Kind::Primary | Kind::OnColor);
    let (h, pad, font) = if big {
        (48.0, 26.0, semi(17.0))
    } else {
        (38.0, 16.0, semi(14.5))
    };
    let (fill, hover, fg) = match kind {
        Kind::Primary => (PEACH, PEACH_HI, INK),
        Kind::OnColor => (INK, Color32::from_rgb(75, 42, 62), TEXT),
        Kind::Quiet => (RAISED, HOVER, TEXT),
        Kind::Danger => (RAISED, Color32::from_rgb(112, 52, 76), ROSE),
    };
    let (fill, hover, fg) = if enabled {
        (fill, hover, fg)
    } else {
        (RAISED, RAISED, Color32::from_rgb(150, 135, 165))
    };

    let label = ui.painter().layout_no_wrap(text.to_owned(), font, fg);
    let glyph = icon.map(|i| ui.painter().layout_no_wrap(i.to_owned(), icons(15.0), fg));
    let glyph_w = glyph.as_ref().map_or(0.0, |g| g.size().x + 9.0);
    let size = vec2(label.size().x + glyph_w + pad * 2.0, h);
    let sense = if enabled { Sense::click() } else { Sense::hover() };
    let (rect, resp) = ui.allocate_exact_size(size, sense);

    let t = ui.ctx().animate_bool(resp.id, enabled && resp.hovered());
    let r = h / 2.0;
    ui.painter()
        .rect_filled(rect, Rounding::same(r), mix(fill, hover, t));
    let mut x = rect.left() + pad;
    if let Some(g) = glyph {
        ui.painter()
            .galley(pos2(x, rect.center().y - g.size().y / 2.0), g, fg);
        x += glyph_w;
    }
    ui.painter()
        .galley(pos2(x, rect.center().y - label.size().y / 2.0), label, fg);
    focus_ring(ui, &resp, r);
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Button, enabled, text));
    if enabled {
        resp.on_hover_cursor(egui::CursorIcon::PointingHand)
    } else {
        resp
    }
}

pub fn link(ui: &mut Ui, text: &str) -> Response {
    let g = ui.painter().layout_no_wrap(text.to_owned(), semi(14.0), PEACH);
    let (rect, resp) = ui.allocate_exact_size(g.size() + vec2(4.0, 2.0), Sense::click());
    let pos = rect.min + vec2(2.0, 1.0);
    if resp.hovered() {
        let y = pos.y + g.size().y;
        ui.painter()
            .hline(pos.x..=pos.x + g.size().x, y, Stroke::new(1.0_f32, PEACH));
    }
    ui.painter().galley(pos, g, PEACH);
    focus_ring(ui, &resp, 4.0);
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Link, true, text));
    resp.on_hover_cursor(egui::CursorIcon::PointingHand)
}

pub fn mix(a: Color32, b: Color32, t: f32) -> Color32 {
    let f = |x: u8, y: u8| (x as f32 + (y as f32 - x as f32) * t).round() as u8;
    Color32::from_rgb(f(a.r(), b.r()), f(a.g(), b.g()), f(a.b(), b.b()))
}

/// Paints an on/off switch centred on `center`.
pub fn paint_switch(ui: &Ui, id: egui::Id, center: Pos2, on: bool, enabled: bool) {
    let t = ui.ctx().animate_bool(id.with("switch"), on);
    let rect = Rect::from_center_size(center, vec2(44.0, 26.0));
    let track = if enabled { mix(HOVER, PEACH, t) } else { RAISED };
    let knob = if enabled { mix(SOFT, INK, t) } else { LILAC };
    ui.painter().rect_filled(rect, Rounding::same(13.0), track);
    let x = egui::lerp(rect.left() + 13.0..=rect.right() - 13.0, t);
    ui.painter().circle_filled(pos2(x, center.y), 9.0, knob);
}

pub fn paint_radio(ui: &Ui, center: Pos2, on: bool) {
    let p = ui.painter();
    if on {
        p.circle_filled(center, 10.0, PEACH);
        p.circle_filled(center, 4.0, INK);
    } else {
        p.circle_stroke(center, 9.0, Stroke::new(2.0_f32, LILAC));
    }
}

/// A whole-row choice: a radio dot, a title and a line of explanation.
pub fn radio_card(ui: &mut Ui, on: bool, title: &str, detail: &str) -> bool {
    let w = ui.available_width();
    let tw = w - 58.0;
    let a = wrap(ui, title, semi(15.0), TEXT, tw);
    let b = wrap(ui, detail, body(13.5), SOFT, tw);
    let h = a.size().y + b.size().y + 26.0;
    let (rect, resp) = ui.allocate_exact_size(vec2(w, h), Sense::click());
    let t = ui.ctx().animate_bool(resp.id, resp.hovered());
    let base = if on { RAISED } else { SURFACE };
    ui.painter()
        .rect_filled(rect, Rounding::same(12.0), mix(base, HOVER, t * 0.6));
    if on {
        ui.painter().rect_stroke(
            rect.shrink(1.0),
            Rounding::same(11.0),
            Stroke::new(2.0_f32, PEACH),
        );
    }
    paint_radio(ui, pos2(rect.left() + 24.0, rect.top() + 23.0), on);
    let x = rect.left() + 46.0;
    let ay = rect.top() + 12.0;
    let by = ay + a.size().y + 2.0;
    ui.painter().galley(pos2(x, ay), a, TEXT);
    ui.painter().galley(pos2(x, by), b, SOFT);
    focus_ring(ui, &resp, 12.0);
    resp.widget_info(|| WidgetInfo::selected(WidgetType::RadioButton, true, on, title));
    resp.on_hover_cursor(egui::CursorIcon::PointingHand).clicked()
}

/// Equal-width pill switcher.
pub fn segmented(ui: &mut Ui, items: &[&str], current: usize) -> Option<usize> {
    let w = ui.available_width();
    let (rect, _) = ui.allocate_exact_size(vec2(w, 38.0), Sense::hover());
    ui.painter().rect_filled(rect, Rounding::same(19.0), BAR);
    let each = w / items.len() as f32;
    let mut picked = None;
    for (i, item) in items.iter().enumerate() {
        let r = Rect::from_min_size(rect.min + vec2(each * i as f32, 0.0), vec2(each, 38.0));
        let resp = ui.interact(r, ui.id().with(("seg", *item)), Sense::click());
        let on = i == current;
        if on {
            ui.painter()
                .rect_filled(r.shrink(3.0), Rounding::same(16.0), PEACH);
        } else if resp.hovered() {
            ui.painter()
                .rect_filled(r.shrink(3.0), Rounding::same(16.0), RAISED);
        }
        ui.painter().text(
            r.center(),
            Align2::CENTER_CENTER,
            item,
            semi(13.5),
            if on { INK } else { SOFT },
        );
        focus_ring(ui, &resp, 19.0);
        resp.widget_info(|| WidgetInfo::selected(WidgetType::RadioButton, true, on, *item));
        if resp.on_hover_cursor(egui::CursorIcon::PointingHand).clicked() {
            picked = Some(i);
        }
    }
    picked
}

fn slanted(rect: Rect, from: f32, to: f32, color: Color32) -> Shape {
    let skew = rect.height() * 0.55;
    let w = rect.width() - skew;
    let (a, b) = (rect.left() + w * from, rect.left() + w * to);
    Shape::convex_polygon(
        vec![
            pos2(a + skew, rect.top()),
            pos2(b + skew, rect.top()),
            pos2(b, rect.bottom()),
            pos2(a, rect.bottom()),
        ],
        color,
        Stroke::NONE,
    )
}

/// The storage bar, drawn like a fighting-game life bar.
/// `stays` is the first part, `gain` follows it. Both are fractions of the width.
pub fn life_bar(
    ui: &Ui,
    id: egui::Id,
    rect: Rect,
    stays: f32,
    gain: f32,
    colors: (Color32, Color32, Color32),
) {
    let ctx = ui.ctx();
    let stays = ctx.animate_value_with_time(id.with("s"), stays.clamp(0.0, 1.0), 0.25);
    let gain = ctx.animate_value_with_time(id.with("g"), gain.clamp(0.0, 1.0), 0.25);
    let end = (stays + gain).min(1.0);
    let p = ui.painter();
    p.add(slanted(rect, 0.0, 1.0, colors.0));
    if stays > 0.002 {
        p.add(slanted(rect, 0.0, stays, colors.1));
    }
    if end - stays > 0.002 {
        // A small gap keeps the two parts readable without relying on colour.
        let gap = if stays > 0.01 { 3.0 / rect.width() } else { 0.0 };
        p.add(slanted(rect, (stays + gap).min(end), end, colors.2));
    }
}

pub fn panel<R>(ui: &mut Ui, fill: Color32, add: impl FnOnce(&mut Ui) -> R) -> R {
    egui::Frame::none()
        .fill(fill)
        .rounding(Rounding::same(16.0))
        .inner_margin(egui::Margin::same(18.0))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            add(ui)
        })
        .inner
}

pub fn cover(ui: &Ui, tex: Option<&egui::TextureHandle>, rect: Rect, rounding: Rounding, name: &str) {
    match tex {
        Some(t) => {
            // Crop to fill, so unusual artwork is never stretched.
            let s: Vec2 = t.size_vec2();
            let (want, have) = (rect.width() / rect.height(), s.x / s.y);
            let uv = if have > want {
                let m = (1.0 - want / have) / 2.0;
                Rect::from_min_max(pos2(m, 0.0), pos2(1.0 - m, 1.0))
            } else {
                let m = (1.0 - have / want) / 2.0;
                Rect::from_min_max(pos2(0.0, m), pos2(1.0, 1.0 - m))
            };
            ui.painter().add(egui::epaint::RectShape {
                rect,
                rounding,
                fill: Color32::WHITE,
                stroke: Stroke::NONE,
                blur_width: 0.0,
                fill_texture_id: t.id(),
                uv,
            });
        }
        None => {
            ui.painter().rect_filled(rect, rounding, HOVER);
            let g = wrap(ui, name, semi(14.0), SOFT, rect.width() - 16.0);
            if g.size().y < rect.height() {
                ui.painter().galley(rect.center() - g.size() / 2.0, g, SOFT);
            }
        }
    }
}

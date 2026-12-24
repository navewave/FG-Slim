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

/// Shortens to nothing when Windows is set to show no animations.
fn secs(ctx: &egui::Context, wanted: f32) -> f32 {
    if ctx.style().animation_time == 0.0 { 0.0 } else { wanted }
}

fn ease(t: f32) -> f32 {
    1.0 - (1.0 - t.clamp(0.0, 1.0)).powi(3)
}

/// Goes from 0 to 1 each time something comes on screen.
pub fn appear(ctx: &egui::Context, id: egui::Id, wanted: f32) -> f32 {
    entrance(ctx, id, wanted, true)
}

fn entrance(ctx: &egui::Context, id: egui::Id, wanted: f32, every_time: bool) -> f32 {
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
    ease(past / wanted)
}

/// Lets a number run up or down to its new value.
pub fn count_to(ctx: &egui::Context, id: egui::Id, bytes: u64) -> u64 {
    let v = ctx.animate_value_with_time(id, bytes as f32, secs(ctx, 0.25));
    if v == bytes as f32 { bytes } else { v as u64 }
}

/// An arrow that points down when closed (0) and up when open (1).
pub fn chevron(ui: &Ui, center: Pos2, open: f32) {
    let y = 2.6 * (1.0 - 2.0 * open);
    let points = vec![
        center + vec2(-5.0, -y),
        center + vec2(0.0, y),
        center + vec2(5.0, -y),
    ];
    ui.painter().add(Shape::line(points, Stroke::new(1.6_f32, TEXT)));
}

/// How far a control is pushed in, from 0 to 1.
fn pushed(ui: &Ui, resp: &Response) -> f32 {
    let ctx = ui.ctx();
    let id = resp.id.with("down");
    ctx.animate_bool_with_time(id, resp.is_pointer_button_down_on(), secs(ctx, 0.07))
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
    let big = matches!(kind, Kind::Primary);
    let (h, pad, font) = if big {
        (48.0, 26.0, semi(17.0))
    } else {
        (38.0, 16.0, semi(14.5))
    };
    let (fill, hover, fg) = match kind {
        Kind::Primary => (PEACH, PEACH_HI, INK),
        Kind::Quiet => (RAISED, HOVER, TEXT),
        Kind::Danger => (RAISED, Color32::from_rgb(112, 52, 76), ROSE),
    };
    let (fill, hover, fg) = if enabled {
        (fill, hover, fg)
    } else {
        (RAISED, RAISED, Color32::from_rgb(150, 135, 165))
    };

    let label = ui.painter().layout_no_wrap(text.to_owned(), font, fg);
    let busy = icon == Some(icon::BUSY);
    let glyph = icon.filter(|_| !busy).map(|i| ui.painter().layout_no_wrap(i.to_owned(), icons(15.0), fg));
    let glyph_w = if busy { 25.0 } else { glyph.as_ref().map_or(0.0, |g| g.size().x + 9.0) };
    let size = vec2(label.size().x + glyph_w + pad * 2.0, h);
    let sense = if enabled { Sense::click() } else { Sense::hover() };
    let (rect, resp) = ui.allocate_exact_size(size, sense);

    let t = ui.ctx().animate_bool(resp.id, enabled && resp.hovered());
    let r = h / 2.0;
    let body = if enabled { rect.shrink(1.5 * pushed(ui, &resp)) } else { rect };
    ui.painter()
        .rect_filled(body, Rounding::same(r), mix(fill, hover, t));
    let mut x = rect.left() + pad;
    if busy {
        spinner(ui, pos2(x + 8.0, rect.center().y), 7.0);
        x += glyph_w;
    }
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

/// A ring that keeps turning while something is being worked on.
fn spinner(ui: &Ui, center: Pos2, r: f32) {
    let turn = ui.input(|i| i.time % 0.9) as f32 / 0.9 * std::f32::consts::TAU;
    let p = ui.painter();
    p.circle_stroke(center, r, Stroke::new(2.4_f32, PEACH.gamma_multiply(0.25)));
    let points = (0..=16)
        .map(|i| center + Vec2::angled(turn + i as f32 / 16.0 * 1.9) * r)
        .collect();
    p.add(Shape::line(points, Stroke::new(2.4_f32, PEACH)));
    ui.ctx().request_repaint();
}

/// A small button with a word on it, filling a given spot on a tile.
pub fn pill_button(ui: &mut Ui, rect: Rect, kind: Kind, text: &str, enabled: bool) -> Response {
    let sense = if enabled { Sense::click() } else { Sense::hover() };
    let resp = ui.interact(rect, ui.id().with(("pill", text)), sense);
    let t = ui.ctx().animate_bool(resp.id, enabled && resp.hovered());
    let (hover, fg) = match kind {
        Kind::Danger => (Color32::from_rgb(112, 52, 76), ROSE),
        _ => (HOVER, TEXT),
    };
    let fg = if enabled { fg } else { LILAC };
    let body = rect.shrink(pushed(ui, &resp));
    ui.painter()
        .rect_filled(body, Rounding::same(13.0), mix(RAISED, hover, t));
    ui.painter()
        .text(rect.center(), Align2::CENTER_CENTER, text, semi(12.5), fg);
    focus_ring(ui, &resp, 13.0);
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Button, enabled, text));
    resp.on_hover_cursor(egui::CursorIcon::PointingHand)
}

/// A round button with just an icon, for tiles. `text` is its tooltip and spoken name.
pub fn icon_button(
    ui: &mut Ui,
    center: Pos2,
    kind: Kind,
    glyph: &str,
    text: &str,
    enabled: bool,
) -> Response {
    let rect = Rect::from_center_size(center, Vec2::splat(26.0));
    let sense = if enabled { Sense::click() } else { Sense::hover() };
    let resp = ui.interact(rect, ui.id().with(("icon", glyph)), sense);
    let t = ui.ctx().animate_bool(resp.id, enabled && resp.hovered());
    let (hover, fg) = match kind {
        Kind::Danger => (Color32::from_rgb(112, 52, 76), ROSE),
        _ => (HOVER, TEXT),
    };
    let fg = if enabled { fg } else { LILAC };
    let r = 13.0 - pushed(ui, &resp);
    ui.painter().circle_filled(center, r, mix(RAISED, hover, t));
    ui.painter()
        .text(center, Align2::CENTER_CENTER, glyph, icons(12.0), fg);
    focus_ring(ui, &resp, 13.0);
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Button, enabled, text));
    resp.on_hover_cursor(egui::CursorIcon::PointingHand)
        .on_hover_text(text)
}

/// A small gear that only shows up while the pointer is on `row`, for a setting few people
/// need and everyone else shouldn't have to wonder about.
pub fn hidden_gear(ui: &mut Ui, row: Rect, x: f32, text: &str) -> Response {
    let center = pos2(x, row.center().y);
    let spot = Rect::from_center_size(center, Vec2::splat(20.0));
    let resp = ui.interact(spot, ui.id().with("gear"), Sense::click());
    let near = ui.rect_contains_pointer(row.union(spot)) || resp.has_focus();
    let t = ui.ctx().animate_bool(resp.id.with("near"), near && ui.is_enabled());
    if t > 0.0 {
        let color = if resp.hovered() || resp.has_focus() { TEXT } else { LILAC };
        let color = color.gamma_multiply(t);
        ui.painter()
            .text(center, Align2::CENTER_CENTER, icon::GEAR, icons(12.0), color);
    }
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Button, true, text));
    resp.on_hover_cursor(egui::CursorIcon::PointingHand)
        .on_hover_text(text)
}

/// A wall of tilted portrait covers that fades into the dark on the left, behind the text.
pub fn cover_wall(ui: &Ui, rect: Rect, covers: &[egui::TextureHandle], back: Color32) {
    const CARD: Vec2 = vec2(118.0, 177.0);
    const GAP: f32 = 13.0;
    const RADIUS: f32 = 10.0;
    if covers.is_empty() {
        return;
    }
    let n = covers.len() as i32;
    // Far enough apart that the same game doesn't end up next to itself.
    let step = if n > 2 { n / 2 + 1 } else { 1 };
    let turn = egui::emath::Rot2::from_angle(-14.0_f32.to_radians());
    let p = ui.painter().with_clip_rect(rect.intersect(ui.clip_rect()));
    let light = |at: Pos2| {
        let t = ((at.x - rect.left()) / rect.width() - 0.38) / 0.42;
        let t = t.clamp(0.0, 1.0);
        0.13 + 0.82 * t * t * (3.0 - 2.0 * t)
    };
    let pitch = CARD + Vec2::splat(GAP);
    let cols = (rect.width() / 2.0 / pitch.x).ceil() as i32 + 1;
    let rows = ((rect.height() + rect.width() * 0.25) / 2.0 / pitch.y).ceil() as i32 + 1;
    let reach = CARD.length() / 2.0;
    for col in -cols..=cols {
        for row in -rows..=rows {
            let shift = if col.rem_euclid(2) == 1 { 0.4 } else { 0.0 };
            let local = vec2(col as f32 * pitch.x, (row as f32 + shift) * pitch.y);
            let mid = rect.center() + turn * local;
            if !rect.expand(reach).contains(mid) {
                continue;
            }
            let tex = &covers[(col * step + row).rem_euclid(n) as usize];
            let shown = loaded(ui, tex);
            let mut mesh = egui::Mesh::with_texture(tex.id());
            let mut add = |v: Vec2, solid: bool| {
                let pos = mid + turn * v;
                let uv = pos2(
                    (v.x / CARD.x + 0.5).clamp(0.0, 1.0),
                    (v.y / CARD.y + 0.5).clamp(0.0, 1.0),
                );
                let g = (light(pos) * 255.0) as u8;
                let color = if solid {
                    Color32::from_gray(g).gamma_multiply(shown)
                } else {
                    Color32::TRANSPARENT
                };
                mesh.vertices.push(egui::epaint::Vertex { pos, uv, color });
            };
            add(Vec2::ZERO, true);
            // Rounded outline, with a thin fading ring for a smooth edge.
            const ARC: usize = 6;
            let core = CARD / 2.0 - Vec2::splat(RADIUS);
            for (k, (sx, sy)) in [(1.0, 1.0), (-1.0, 1.0), (-1.0, -1.0), (1.0, -1.0)]
                .into_iter()
                .enumerate()
            {
                for s in 0..=ARC {
                    let a = (k as f32 + s as f32 / ARC as f32) * std::f32::consts::FRAC_PI_2;
                    let dir = Vec2::angled(a);
                    let c = vec2(core.x * sx, core.y * sy);
                    add(c + dir * (RADIUS - 0.5), true);
                    add(c + dir * (RADIUS + 0.7), false);
                }
            }
            let ring = 4 * (ARC as u32 + 1);
            for i in 0..ring {
                let (a, b) = (1 + i * 2, 1 + (i + 1) % ring * 2);
                mesh.add_triangle(0, a, b);
                mesh.add_triangle(a, a + 1, b);
                mesh.add_triangle(b, a + 1, b + 1);
            }
            p.add(Shape::mesh(mesh));
        }
    }
    round_off(&p, rect, 24.0, back);
}

/// Covers the four corners, since pictures can only be clipped to a plain rectangle.
fn round_off(p: &egui::Painter, rect: Rect, r: f32, back: Color32) {
    for (corner, sx, sy) in [
        (rect.left_top(), 1.0, 1.0),
        (rect.right_top(), -1.0, 1.0),
        (rect.right_bottom(), -1.0, -1.0),
        (rect.left_bottom(), 1.0, -1.0),
    ] {
        let mid = corner + vec2(sx * r, sy * r);
        let mut mesh = egui::Mesh::default();
        mesh.colored_vertex(corner, back);
        for i in 0..=12 {
            let a = i as f32 / 12.0 * std::f32::consts::FRAC_PI_2;
            mesh.colored_vertex(mid - vec2(sx * a.cos() * r, sy * a.sin() * r), back);
            if i > 0 {
                mesh.add_triangle(0, i, i + 1);
            }
        }
        p.add(Shape::mesh(mesh));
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

/// Equal-width switcher with a pill that slides to the picked side.
/// `current` past the end means nothing is picked yet.
pub fn segmented(ui: &mut Ui, items: &[&str], current: usize) -> Option<usize> {
    let w = ui.available_width();
    let (rect, _) = ui.allocate_exact_size(vec2(w, 38.0), Sense::hover());
    ui.painter().rect_filled(rect, Rounding::same(19.0), GROUND);
    let each = w / items.len() as f32;
    let spot = |at: f32| Rect::from_min_size(rect.min + vec2(each * at, 0.0), vec2(each, 38.0));
    let base = ui.id().with("seg");
    let any = current < items.len();
    let shown = ui.ctx().animate_bool(base.with("any"), any);
    let at = if any {
        let time = secs(ui.ctx(), 0.16);
        ui.ctx().animate_value_with_time(base.with("at"), current as f32, time)
    } else {
        f32::MAX
    };

    let parts: Vec<Response> = (0..items.len())
        .map(|i| ui.interact(spot(i as f32), base.with(items[i]), Sense::click()))
        .collect();
    for (i, resp) in parts.iter().enumerate() {
        let t = ui.ctx().animate_bool(resp.id, resp.hovered() && i != current);
        if t > 0.0 {
            let fill = RAISED.gamma_multiply(t);
            let r = spot(i as f32).shrink(3.0);
            ui.painter().rect_filled(r, Rounding::same(16.0), fill);
        }
    }
    if any {
        let fill = PEACH.gamma_multiply(shown);
        ui.painter()
            .rect_filled(spot(at).shrink(3.0), Rounding::same(16.0), fill);
    }
    let mut picked = None;
    for (i, resp) in parts.into_iter().enumerate() {
        let under = (1.0 - (at - i as f32).abs()).clamp(0.0, 1.0) * shown;
        ui.painter().text(
            spot(i as f32).center(),
            Align2::CENTER_CENTER,
            items[i],
            semi(13.5),
            mix(SOFT, INK, under),
        );
        focus_ring(ui, &resp, 19.0);
        let on = i == current;
        resp.widget_info(|| WidgetInfo::selected(WidgetType::RadioButton, true, on, items[i]));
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
    let stays = ctx.animate_value_with_time(id.with("s"), stays.clamp(0.0, 1.0), secs(ctx, 0.25));
    let gain = ctx.animate_value_with_time(id.with("g"), gain.clamp(0.0, 1.0), secs(ctx, 0.25));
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

/// Pictures fade in the first time they are shown.
fn loaded(ui: &Ui, tex: &egui::TextureHandle) -> f32 {
    entrance(ui.ctx(), egui::Id::new(("loaded", tex.id())), 0.22, false)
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
            let shown = loaded(ui, t);
            if shown < 1.0 {
                ui.painter().rect_filled(rect, rounding, HOVER);
            }
            ui.painter().add(egui::epaint::RectShape {
                rect,
                rounding,
                fill: Color32::WHITE.gamma_multiply(shown),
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

#[cfg(test)]
mod tests {
    use super::*;

    /// Runs a few frames with the pointer at `at`, then clicks there.
    /// Returns whether the gear was drawn and whether it was clicked.
    fn gear_with_pointer(at: Pos2) -> (bool, bool) {
        let ctx = egui::Context::default();
        crate::theme::install(&ctx);
        let (mut drawn, mut clicked) = (false, false);
        for frame in 0..20 {
            let mut input = egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, vec2(400.0, 200.0))),
                time: Some(frame as f64 * 0.05),
                ..Default::default()
            };
            input.events.push(egui::Event::PointerMoved(at));
            if frame >= 15 {
                input.events.push(egui::Event::PointerButton {
                    pos: at,
                    button: egui::PointerButton::Primary,
                    pressed: frame % 2 == 1,
                    modifiers: Default::default(),
                });
            }
            let out = ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    let row = Rect::from_min_size(pos2(20.0, 20.0), vec2(200.0, 24.0));
                    clicked |= hidden_gear(ui, row, 233.0, "Gear").clicked();
                });
            });
            drawn = out.shapes.iter().any(
                |s| matches!(&s.shape, Shape::Text(t) if t.galley.text() == icon::GEAR),
            );
        }
        (drawn, clicked)
    }

    #[test]
    fn the_gear_only_shows_near_the_pointer() {
        assert_eq!(gear_with_pointer(pos2(300.0, 150.0)), (false, false));
        assert_eq!(gear_with_pointer(pos2(60.0, 30.0)), (true, false));
        assert_eq!(gear_with_pointer(pos2(233.0, 32.0)), (true, true));
    }
}

//! The Settings page.

use crate::friendly::plural;
use crate::nav::{self, zone, What, Zone};
use crate::shell::legend;
use crate::theme::*;
use crate::widgets::*;
use crate::*;
use eframe::egui::{pos2, vec2, Rect, Sense, Ui, UiBuilder, WidgetInfo, WidgetType};

/// What a setting is on the left, the setting itself on the right.
fn section(ui: &mut Ui, title: &str, detail: &str, add: impl FnOnce(&mut Ui)) {
    rule(ui);
    ui.add_space(sz(24.0, 20.0));
    let full = Rect::from_min_size(ui.cursor().min, vec2(ui.available_width(), f32::INFINITY));
    let (left, gap) = (300.0, 46.0);
    let a = ui.allocate_new_ui(UiBuilder::new().max_rect(full.with_max_x(full.left() + left)), |ui| {
        label(ui, title, semi(sz(20.0, 23.0)), TEXT);
        if !detail.is_empty() {
            ui.add_space(4.0);
            label(ui, detail, body(sz(16.0, 18.0)), SOFT);
        }
    });
    let b = ui.allocate_new_ui(UiBuilder::new().max_rect(full.with_min_x(full.left() + left + gap)), add);
    ui.advance_cursor_after_rect(a.response.rect.union(b.response.rect));
    ui.add_space(sz(24.0, 20.0));
}

/// A name and a detail, with buttons on the right. Returns the button that was pressed.
fn item(ui: &mut Ui, title: &str, detail: &str, buttons: Vec<Button>) -> Option<usize> {
    let w = ui.available_width();
    let sizes: Vec<_> = buttons.iter().map(|b| b.size(ui)).collect();
    let side: f32 = sizes.iter().map(|s| s.x + 10.0).sum();
    let a = wrap(ui, title, semi(sz(17.0, 19.0)), TEXT, w - side - 10.0);
    let b = wrap(ui, detail, body(sz(15.0, 17.0)), SOFT, w - side - 10.0);
    let (ah, bh) = (a.size().y, b.size().y);
    let (r, _) = ui.allocate_exact_size(vec2(w, (ah + bh).max(44.0)), Sense::hover());
    let y = r.center().y - (ah + bh) / 2.0;
    galley(ui, pos2(r.left(), y), a);
    galley(ui, pos2(r.left(), y + ah), b);
    let mut x = r.right() - side + 10.0;
    let mut hit = None;
    for (i, (b, s)) in buttons.into_iter().zip(sizes).enumerate() {
        let at = Rect::from_min_size(pos2(x, r.center().y - s.y / 2.0), s);
        x += s.x + 10.0;
        if b.at(ui, at) {
            hit = Some(i);
        }
    }
    ui.add_space(14.0);
    hit
}

fn problem(ui: &mut Ui, text: &Option<String>) {
    if let Some(e) = text {
        label(ui, e, body(sz(15.0, 17.0)), WARN);
        ui.add_space(12.0);
    }
}

/// The two ways to go about files that go. True, false, or None when nothing was picked.
pub fn copy_choice(ui: &mut Ui, keep: bool, side_by_side: bool) -> Option<bool> {
    let mut picked = None;
    let gap = 12.0;
    let w = ui.available_width();
    let w = if side_by_side { (w - gap) / 2.0 } else { w };
    // Next to each other, both are as tall as the taller one was in the last frame.
    let id = ui.id().with("choice-height");
    let mut height = if side_by_side { ui.data(|d| d.get_temp(id)).unwrap_or(0.0) } else { 0.0 };
    let mut add = |ui: &mut Ui| {
        ui.spacing_mut().item_spacing = vec2(gap, 10.0);
        for (v, title, text) in [
            (false, "Free the space right away", "To get anything back, Steam downloads it again."),
            (true, "Keep a safety copy first", "Restores in a few minutes, but the space only comes back once you remove the copy."),
        ] {
            let mut each = 0.0;
            if option_card(ui, title, text, keep == v, w, if side_by_side { &mut height } else { &mut each }) {
                picked = Some(v);
            }
        }
    };
    if side_by_side {
        ui.horizontal_top(add);
    } else {
        ui.vertical(|ui| add(ui));
    }
    if side_by_side {
        ui.data_mut(|d| d.insert_temp(id, height));
    }
    picked
}

impl FgSlimApp {
    pub fn settings(&mut self, ctx: &egui::Context) {
        zone(Zone::Main);
        if nav::pad() {
            self.footer(ctx, |_, ui, r| legend(ui, r.left_center(), &[("A", "Select"), ("B", "Back to games")]));
        }
        self.pane(ctx, sz(992.0, 1110.0), true, |app, ui| {
            label(ui, "Settings", semi(sz(28.0, 30.0)), TEXT);
            ui.add_space(18.0);
            let ready = !app.settings_busy && !app.busy();

            section(ui, "After trimming", "What happens to the files that go. You can still change it each time you trim.", |ui| {
                if let Some(keep) = copy_choice(ui, app.keep_copy, true) {
                    app.set_keep_copy(keep);
                }
            });

            section(ui, "Safety copy folder", "Where new safety copies are kept. Another drive works too, but takes longer.", |ui| {
                let own = !app.copy_folder.is_empty();
                let place = if own { app.copy_folder.clone() } else { "Inside each game's folder".to_string() };
                let mut buttons = vec![plain("Choose folder").on(ready)];
                if own {
                    buttons.push(plain("Use default").on(ready));
                }
                if let Some(i) = item(ui, &place, "Copies you already have stay where they are", buttons) {
                    app.act = Some(Act::SetCopyFolder(i == 0));
                }
                problem(ui, &app.copy_folder_error);
            });

            section(ui, "Steam game folders", "Found through Steam. If a game is missing, add the Steam folder it is in.", |ui| {
                for f in &app.folders {
                    let count = match f.games {
                        0 => "No supported games".to_string(),
                        n => plural(n, "supported game"),
                    };
                    let buttons = if f.added { vec![plain("Stop looking here").on(ready)] } else { Vec::new() };
                    if item(ui, &f.path, &count, buttons).is_some() {
                        app.act = Some(Act::RemoveGameFolder(f.path.clone()));
                    }
                }
                problem(ui, &app.folder_error);
                if plain("Add a folder").on(ready).show(ui) {
                    app.act = Some(Act::AddGameFolder);
                }
            });

            section(ui, "Log", "What was done to each game, and what went wrong. It never leaves this device by itself.", |ui| {
                if let Some(folder) = crate::backend::data_dir() {
                    if item(ui, "log.txt", "Send this file along when you report a problem", vec![plain("Open folder")]).is_some() {
                        let _ = std::fs::create_dir_all(&folder);
                        app.act = Some(Act::Open(folder.to_string_lossy().into_owned()));
                    }
                }
            });

            section(ui, "Updates", "New game scripts install by themselves. For a new version of FG-Slim, you're asked first.", |ui| {
                let (mut text, mut color) = (String::new(), SOFT);
                let mut new = None;
                match &app.update {
                    Update::NotAsked => {
                        if !app.scripts_version.is_empty() {
                            text = format!("Game scripts {}", app.scripts_version);
                        }
                    }
                    Update::Checking => text = "Checking".to_string(),
                    Update::Known(Ok(Found { app: Some(v), .. })) => {
                        text = format!("Version {} is available", v.version);
                        new = Some(v.version.clone());
                    }
                    Update::Known(Ok(u)) if u.scripts => {
                        text = "New game scripts are installed and used the next time you open FG-Slim".to_string();
                    }
                    Update::Known(Ok(_)) => text = "You have the newest version".to_string(),
                    Update::Known(Err(e)) => (text, color) = (e.clone(), WARN),
                }
                let own = app.can_update;
                let b = match new {
                    Some(_) if own => primary("Update now").on(ready),
                    Some(_) => primary("Open download page"),
                    None => plain("Check for updates").on(!matches!(app.update, Update::Checking)),
                };
                let failed = color != SOFT;
                let name = format!("FG-Slim {}", update::VERSION);
                if item(ui, &name, if failed { "" } else { &text }, vec![b]).is_some() {
                    app.act = Some(match new {
                        Some(v) if own => Act::UpdateApp(v),
                        Some(_) => Act::Open(update::PAGE.to_owned()),
                        None => Act::CheckUpdate,
                    });
                }
                problem(ui, &failed.then_some(text));

                ui.add_space(6.0);
                let side = vec2(sz(140.0, 170.0), sz(38.0, 50.0));
                let w = ui.available_width();
                let words = wrap(ui, "Update automatically", semi(sz(17.0, 19.0)), TEXT, w - side.x - 20.0);
                let (r, _) = ui.allocate_exact_size(vec2(w, side.y.max(words.size().y)), Sense::hover());
                galley(ui, pos2(r.left(), r.center().y - words.size().y / 2.0), words);
                let at = Rect::from_min_size(pos2(r.right() - side.x, r.center().y - side.y / 2.0), side);
                let id = ui.id().with("auto-update");
                let row = ui.interact(r.expand2(vec2(10.0, 4.0)), id, Sense { click: false, drag: false, focusable: true });
                let on = app.auto_update;
                row.widget_info(|| WidgetInfo::selected(WidgetType::Checkbox, true, on, "Update automatically"));
                let picked = segments(ui, at, id, &["Off", "On"], on as usize).map(|i| i == 1);
                nav::add(ui, &row, What::Choices, false);
                let turned = nav::turned(id).map(|by| if by == 0 { !on } else { by > 0 });
                if let Some(to) = picked.or(turned).filter(|to| *to != on) {
                    app.set_auto_update(to);
                }
            });
        });
    }
}


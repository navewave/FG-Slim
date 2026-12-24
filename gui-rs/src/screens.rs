//! Every screen, in the order people meet them:
//! Library -> Review (or one Game) -> Working -> Done.

use crate::backend::GameFull;
use crate::friendly::{is_eng_voice, is_jpn_voice, join, plural, requires, size, summary, wording};
use crate::backend::SlimOption;
use crate::questions::{at_stake, QUESTIONS};
use crate::theme::*;
use crate::widgets::*;
use crate::*;
use eframe::egui::{
    pos2, vec2, Align, Align2, Color32, Frame, Layout, Margin, Rect, RichText, Rounding,
    ScrollArea, Sense, Stroke, Ui, UiBuilder, Vec2, WidgetInfo, WidgetType,
};

const COVER_RATIO: f32 = 215.0 / 460.0;
const PAGE_W: f32 = 1180.0;
const GUTTER: f32 = 28.0;
const SIDE_W: f32 = 344.0;

/// Centres the page and keeps a comfortable gutter at any window size.
fn page<R>(ui: &mut Ui, max_w: f32, add: impl FnOnce(&mut Ui) -> R) -> R {
    let full = ui.available_rect_before_wrap();
    let w = (full.width() - GUTTER * 2.0).min(max_w);
    let left = full.left() + (full.width() - w) / 2.0;
    let rect = Rect::from_min_size(pos2(left, full.top()), vec2(w, full.height()));
    ui.allocate_new_ui(UiBuilder::new().max_rect(rect), |ui| {
        ui.set_width(w);
        add(ui)
    })
    .inner
}

fn section(ui: &mut Ui, title: &str, detail: &str) {
    ui.horizontal(|ui| {
        label(ui, title, heavy(20.0), TEXT);
        if !detail.is_empty() {
            ui.add_space(4.0);
            label(ui, detail, body(14.0), SOFT);
        }
    });
    ui.add_space(8.0);
}

impl FgSlimApp {
    pub fn draw(&mut self, ctx: &egui::Context) {
        let blocked = self.dialog.is_some();
        match self.screen.clone() {
            Screen::Library => self.library(ctx, blocked),
            Screen::Review => self.review(ctx, blocked),
            Screen::Game(id) => match self.game(&id).cloned() {
                Some(g) => self.game_page(ctx, &g, blocked),
                None => self.screen = Screen::Library,
            },
            Screen::Working => self.working(ctx, blocked),
            Screen::Done => self.done(ctx, blocked),
        }
        self.dialogs(ctx);
    }

    /// Title bar with an optional way back.
    fn top_bar(&mut self, ctx: &egui::Context, title: Option<&str>, blocked: bool) {
        egui::TopBottomPanel::top("top")
            .exact_height(66.0)
            .show_separator_line(false)
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                page(ui, PAGE_W, |ui| {
                    ui.set_height(66.0);
                    ui.horizontal_centered(|ui| {
                        if let Some(title) = title {
                            if button(ui, Kind::Quiet, Some(icon::BACK), "Back", true).clicked() {
                                self.act = Some(Act::Go(Screen::Library));
                            }
                            ui.add_space(8.0);
                            label(ui, title, heavy(22.0), TEXT);
                        } else {
                            let (r, _) = ui.allocate_exact_size(vec2(40.0, 26.0), Sense::hover());
                            for (dy, split) in [(0.0, 0.42), (15.0, 0.68)] {
                                let bar =
                                    Rect::from_min_size(r.min + vec2(0.0, dy), vec2(40.0, 11.0));
                                let id = ui.id().with(("logo", dy as i32));
                                life_bar(ui, id, bar, split, 1.0, (GROUND, TEXT, PEACH));
                            }
                            label(ui, "FG-Slim", heavy(23.0), TEXT);
                            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                let text = if self.loading { "Checking" } else { "Check again" };
                                let b = button(
                                    ui,
                                    Kind::Quiet,
                                    Some(icon::REFRESH),
                                    text,
                                    !self.loading,
                                );
                                if b.clicked() {
                                    self.act = Some(Act::Rescan);
                                }
                            });
                        }
                    });
                });
            });
    }

    fn slim_jobs(&self) -> Vec<(GameFull, BTreeSet<String>, u64)> {
        self.games
            .iter()
            .filter(|g| installed(g))
            .filter_map(|g| {
                let ids = preset(g, &self.answers);
                let bytes = gain(g, &ids);
                (bytes >= WORTH_IT_BYTES).then(|| (g.clone(), ids, bytes))
            })
            .collect()
    }

    // ---------- Library ----------

    fn library(&mut self, ctx: &egui::Context, blocked: bool) {
        self.top_bar(ctx, None, blocked);
        egui::CentralPanel::default()
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                ScrollArea::vertical().auto_shrink(false).show(ui, |ui| {
                    page(ui, PAGE_W, |ui| {
                        ui.add_space(4.0);
                        self.hero(ui);
                        ui.add_space(26.0);
                        self.updated_games(ui);
                        self.questionnaire(ui);
                        self.game_grid(ui);
                        self.copies(ui);
                        self.also_supported(ui);
                        ui.add_space(24.0);
                    });
                });
            });
    }

    fn hero(&mut self, ui: &mut Ui) {
        let mine: Vec<GameFull> = self.games.iter().filter(|g| installed(g)).cloned().collect();
        let wins: Vec<(GameFull, u64)> = mine
            .iter()
            .map(|g| (g.clone(), gain(g, &preset(g, &self.answers))))
            .filter(|(_, b)| *b >= WORTH_IT_BYTES)
            .collect();
        let total: u64 = mine.iter().map(|g| g.total_bytes).sum();
        let free: u64 = wins.iter().map(|(_, b)| b).sum();

        let first_load = self.loading && self.games.is_empty();
        let failed = self.load_error.is_some();
        let answered = self.answers.count() > 0;
        let has_gain = !first_load && !failed && free > 0;
        let (fill, fg) = if has_gain {
            (PEACH, INK)
        } else if first_load || failed || mine.is_empty() {
            (SURFACE, TEXT)
        } else {
            (MINT, INK)
        };

        let w = ui.available_width();
        let h = 262.0;
        let (rect, _) = ui.allocate_exact_size(vec2(w, h), Sense::hover());
        ui.painter().rect_filled(rect, Rounding::same(24.0), fill);

        // Fanned covers of the player's own games.
        let mut covers = Vec::new();
        let by_gain = wins.iter().map(|(g, _)| g).chain(mine.iter());
        for g in by_gain {
            if covers.len() < 3 && !covers.iter().any(|(id, _)| *id == g.id) {
                if let Some(t) = self.texture(ui.ctx(), &g.header_image) {
                    covers.push((g.id.clone(), t));
                }
            }
        }
        let art_w = if covers.is_empty() { 0.0 } else { (w * 0.36).min(400.0) };
        let card = vec2(art_w * 0.74, art_w * 0.74 * COVER_RATIO);
        let clip = ui.painter().with_clip_rect(rect);
        let mid = pos2(rect.right() - art_w * 0.54, rect.center().y);
        let spots = [
            (vec2(-14.0, 58.0), 0.05),
            (vec2(26.0, -4.0), -0.05),
            (vec2(-20.0, -62.0), 0.07),
        ];
        for (i, (_, tex)) in covers.iter().enumerate().rev() {
            let (off, angle) = spots[i];
            let r = Rect::from_center_size(mid + off, card);
            for (rr, uv, color, id) in [
                (
                    r.expand(4.0),
                    Rect::from_min_max(pos2(0.0, 0.0), pos2(0.0, 0.0)),
                    INK,
                    egui::TextureId::default(),
                ),
                (
                    r,
                    Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)),
                    Color32::WHITE,
                    tex.id(),
                ),
            ] {
                let mut mesh = egui::Mesh::with_texture(id);
                mesh.add_rect_with_uv(rr, uv, color);
                mesh.rotate(egui::emath::Rot2::from_angle(angle), r.center());
                clip.add(egui::Shape::mesh(mesh));
            }
        }

        let text_w = w - art_w - 72.0;
        let inner = Rect::from_min_size(rect.min + vec2(34.0, 0.0), vec2(text_w, h));
        let (title, detail) = if first_load {
            (
                "Looking for your games".to_string(),
                "Checking your Steam library. This usually takes a few seconds.".to_string(),
            )
        } else if failed {
            (
                "Couldn't check your games".to_string(),
                "Something went wrong while reading your Steam library.".to_string(),
            )
        } else if mine.is_empty() {
            (
                "No fighting games found yet".to_string(),
                "Install one of the supported games below in Steam, then check again.".to_string(),
            )
        } else if free > 0 {
            let from = if wins.len() == 1 {
                wins[0].0.name.clone()
            } else {
                format!("{} of your games", wins.len())
            };
            let what = if answered {
                format!("Remove what you don't use from {from}.")
            } else {
                format!("Remove story videos, gallery art and other extras from {from}.")
            };
            (
                format!("Free up {}", size(free)),
                format!("{what} Fighters, stages, online play and training mode all stay."),
            )
        } else {
            (
                "Your games are trimmed".to_string(),
                if answered {
                    "There's nothing left to remove with your answers. Change one below, or pick \
                     a game to see its optional extras."
                } else {
                    "There's nothing left we'd suggest removing. Answer the questions below, or \
                     pick a game to see its optional extras."
                }
                .to_string(),
            )
        };

        let big = if has_gain { 50.0 } else { 34.0 };
        let t = wrap(ui, &title, heavy(big), fg, text_w);
        let d = wrap(ui, &detail, body(16.0), fg, text_w.min(560.0));
        let bar_h = if mine.is_empty() || first_load || failed { 0.0 } else { 50.0 };
        let btn_h = if has_gain || failed { 62.0 } else { 0.0 };
        let mut y =
            inner.center().y - (t.size().y + 6.0 + d.size().y + bar_h + btn_h) / 2.0;
        let x = inner.left();
        let (th, dh) = (t.size().y, d.size().y);
        ui.painter().galley(pos2(x, y), t, fg);
        y += th + 6.0;
        ui.painter().galley(pos2(x, y), d, fg);
        y += dh;

        if first_load {
            let bar = Rect::from_min_size(pos2(x, y + 18.0), vec2(text_w.min(420.0), 14.0));
            let t = ui.input(|i| i.time) as f32;
            sweep(ui, bar, ((t * 1.6).sin() * 0.5 + 0.5) * 0.75);
            ui.ctx().request_repaint();
        }
        if bar_h > 0.0 {
            let bar = Rect::from_min_size(pos2(x, y + 14.0), vec2(text_w.min(560.0), 14.0));
            let track = mix(fill, INK, 0.25);
            let share = free as f32 / total.max(1) as f32;
            life_bar(ui, ui.id().with("hero"), bar, 1.0 - share, share, (track, INK, TEXT));
            let note = if has_gain {
                format!("{} now, about {} after", size(total), size(total - free))
            } else {
                format!("{} across {}", size(total), plural(mine.len(), "game"))
            };
            ui.painter()
                .text(pos2(x, y + 32.0), Align2::LEFT_TOP, note, semi(13.5), fg);
            y += bar_h;
        }
        if btn_h > 0.0 {
            let r = Rect::from_min_size(pos2(x, y + 14.0), vec2(text_w, 48.0));
            ui.allocate_new_ui(UiBuilder::new().max_rect(r), |ui| {
                ui.horizontal(|ui| {
                    if failed {
                        if button(ui, Kind::Primary, None, "Try again", !self.loading).clicked() {
                            self.act = Some(Act::Rescan);
                        }
                        ui.add_space(8.0);
                        if link(ui, "Show details").clicked() {
                            self.show_details = !self.show_details;
                        }
                    } else if button(ui, Kind::OnColor, None, "Choose what to trim", !self.loading)
                        .clicked()
                    {
                        self.act = Some(Act::Go(Screen::Review));
                    }
                });
            });
        }
        if failed && self.show_details {
            ui.add_space(10.0);
            let e = self.load_error.clone().unwrap_or_default();
            panel(ui, BAR, |ui| label(ui, e, body(13.0), SOFT));
        }
    }

    /// Games whose trimming was (partly) undone by a Steam update.
    fn updated_games(&mut self, ui: &mut Ui) {
        let list: Vec<_> = self
            .games
            .iter()
            .filter_map(|g| again(g, &self.answers).map(|(job, b)| (g.clone(), job, b)))
            .collect();
        if list.is_empty() {
            return;
        }
        section(ui, "Updated since you slimmed them", "Steam put some trimmed files back.");
        for (g, job, bytes) in list {
            Frame::none()
                .fill(SURFACE)
                .rounding(Rounding::same(14.0))
                .inner_margin(Margin::symmetric(16.0, 12.0))
                .show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    let tex = self.texture(ui.ctx(), &g.icon_image);
                    ui.horizontal(|ui| {
                        let (r, _) = ui.allocate_exact_size(Vec2::splat(38.0), Sense::hover());
                        cover(ui, tex.as_ref(), r, Rounding::same(8.0), "");
                        ui.add_space(6.0);
                        ui.vertical(|ui| {
                            ui.spacing_mut().item_spacing.y = 1.0;
                            label(ui, &g.name, semi(15.0), TEXT);
                            label(ui, again_text(&g, bytes), body(13.5), SOFT);
                        });
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            self.again_button(ui, job);
                        });
                    });
                });
            ui.add_space(2.0);
        }
        ui.add_space(20.0);
    }

    fn again_button(&mut self, ui: &mut Ui, job: SlimJob) {
        // Without anything to trim it only clears out the old copy.
        let (kind, text) = if job.2.is_empty() {
            (Kind::Quiet, "Remove old copy")
        } else {
            (Kind::Primary, "Slim again")
        };
        if button(ui, kind, None, text, !self.loading).clicked() {
            self.act = Some(if self.keep_copy || job.2.is_empty() {
                Act::Slim(vec![job])
            } else {
                Act::Ask(Dialog::SlimWithoutCopy(vec![job]))
            });
        }
    }

    /// How much space one question can still free across the installed games.
    fn stake(&self, question: usize) -> u64 {
        let topic = QUESTIONS[question].topic;
        self.games
            .iter()
            .filter(|g| installed(g))
            .map(|g| at_stake(g, topic))
            .sum()
    }

    fn questionnaire(&mut self, ui: &mut Ui) {
        let done = self.answers.count();
        ui.horizontal(|ui| {
            label(ui, "What do you use?", heavy(20.0), TEXT);
            ui.add_space(4.0);
            let detail = if done == 0 {
                "Your answers decide what goes, in every game.".to_string()
            } else {
                format!("{done} of {} answered.", QUESTIONS.len())
            };
            label(ui, detail, body(14.0), SOFT);
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                let text = if self.show_questions { "Hide questions" } else { "Show questions" };
                if link(ui, text).clicked() {
                    self.show_questions = !self.show_questions;
                }
                if self.show_questions && done > 0 {
                    ui.add_space(8.0);
                    if link(ui, "Clear answers").clicked() {
                        self.answers = Answers::default();
                        self.answers.save();
                    }
                }
            });
        });
        ui.add_space(8.0);
        if self.show_questions {
            let cols = ((ui.available_width() + 16.0) / 266.0).floor().clamp(2.0, 4.0);
            let all: Vec<usize> = (0..QUESTIONS.len()).collect();
            self.question_cards(ui, &all, cols as usize);
            label(
                ui,
                "Skipped questions use our recommendation. Answers don't bring back anything \
                 already removed; use Undo slimming for that.",
                body(13.5),
                SOFT,
            );
        }
        ui.add_space(20.0);
    }

    fn question_cards(&mut self, ui: &mut Ui, which: &[usize], cols: usize) {
        const PAD: f32 = 14.0;
        let gap = 12.0;
        let w = (ui.available_width() - gap * (cols as f32 - 1.0)) / cols as f32;
        let tw = w - PAD * 2.0;
        for row in which.chunks(cols) {
            // Cards in a row share the height of the tallest one.
            let texts: Vec<_> = row
                .iter()
                .map(|i| {
                    let q = &QUESTIONS[*i];
                    (
                        wrap(ui, q.title, semi(15.0), TEXT, tw),
                        wrap(ui, q.detail, body(13.0), SOFT, tw),
                    )
                })
                .collect();
            let text_h = texts
                .iter()
                .map(|(a, b)| a.size().y + b.size().y + 3.0)
                .fold(0.0, f32::max);
            let h = PAD + text_h + 10.0 + 38.0 + 8.0 + 18.0 + PAD - 4.0;
            let (area, _) =
                ui.allocate_exact_size(vec2(ui.available_width(), h), Sense::hover());
            for (n, (i, (title, detail))) in row.iter().zip(texts).enumerate() {
                let min = area.min + vec2((w + gap) * n as f32, 0.0);
                let rect = Rect::from_min_size(min, vec2(w, h));
                ui.painter().rect_filled(rect, Rounding::same(16.0), SURFACE);
                let x = rect.left() + PAD;
                let y = rect.top() + PAD;
                let dy = y + title.size().y + 3.0;
                ui.painter().galley(pos2(x, y), title, TEXT);
                ui.painter().galley(pos2(x, dy), detail, SOFT);

                let sy = y + text_h + 10.0;
                let seg = Rect::from_min_size(pos2(x, sy), vec2(tw, 38.0));
                let choices = QUESTIONS[*i].choices;
                let at = self.answers.get(*i).unwrap_or(usize::MAX);
                let picked = ui
                    .allocate_new_ui(UiBuilder::new().max_rect(seg).id_salt(("q", *i)), |ui| {
                        segmented(ui, choices, at)
                    })
                    .inner;
                if let Some(c) = picked {
                    self.answers.set(*i, c);
                    self.answers.save();
                }

                let stake = self.stake(*i);
                let (text, color) = if self.loading && self.games.is_empty() {
                    (String::new(), SOFT)
                } else if stake > 0 {
                    (format!("Up to {} in your games", size(stake)), PEACH)
                } else {
                    ("Nothing left to trim here".to_string(), LILAC)
                };
                ui.painter()
                    .text(pos2(x, sy + 46.0), Align2::LEFT_TOP, text, semi(12.5), color);
            }
            // allocate_new_ui moves the cursor; continue below the whole row.
            ui.advance_cursor_after_rect(area);
            ui.add_space(gap - ui.spacing().item_spacing.y);
        }
    }

    fn game_grid(&mut self, ui: &mut Ui) {
        let mine: Vec<GameFull> = self.games.iter().filter(|g| installed(g)).cloned().collect();
        if mine.is_empty() {
            return;
        }
        section(ui, "Your games", "Pick one to choose exactly what goes.");
        let w = ui.available_width();
        let gap = 16.0;
        let cols = ((w + gap) / (250.0 + gap)).floor().max(2.0);
        let cw = (w - gap * (cols - 1.0)) / cols;
        for row in mine.chunks(cols as usize) {
            ui.horizontal(|ui| {
                ui.spacing_mut().item_spacing.x = gap;
                for g in row {
                    self.game_card(ui, g, cw);
                }
            });
            ui.add_space(gap - ui.spacing().item_spacing.y);
        }
    }

    fn game_card(&mut self, ui: &mut Ui, g: &GameFull, w: f32) {
        let img_h = w * COVER_RATIO;
        let (rect, resp) = ui.allocate_exact_size(vec2(w, img_h + 86.0), Sense::click());
        if !ui.is_rect_visible(rect) {
            return;
        }
        let tex = self.texture(ui.ctx(), &g.header_image);
        let t = ui.ctx().animate_bool(resp.id, resp.hovered());
        let rect = rect.translate(vec2(0.0, -3.0 * t));
        ui.painter()
            .rect_filled(rect, Rounding::same(16.0), mix(SURFACE, RAISED, t));
        let img = Rect::from_min_size(rect.min, vec2(w, img_h));
        let top = Rounding {
            nw: 16.0,
            ne: 16.0,
            sw: 0.0,
            se: 0.0,
        };
        cover(ui, tex.as_ref(), img, top, &g.name);

        let x = rect.left() + 16.0;
        let tw = w - 32.0;
        let y = img.bottom() + 11.0;
        let sz = ui
            .painter()
            .layout_no_wrap(size(g.total_bytes), body(13.5), SOFT);
        let name = line(ui, &g.name, semi(15.0), TEXT, tw);
        ui.painter()
            .galley(pos2(rect.right() - 16.0 - sz.size().x, y + 44.0), sz, SOFT);
        ui.painter().galley(pos2(x, y), name, TEXT);

        let bytes = gain(g, &preset(g, &self.answers));
        let share = bytes as f32 / g.total_bytes.max(1) as f32;
        let bar = Rect::from_min_size(pos2(x, y + 28.0), vec2(tw, 9.0));
        life_bar(ui, resp.id.with("bar"), bar, 1.0 - share, share, (HOVER, LILAC, PEACH));

        let (text, color) = if again(g, &self.answers).is_some() {
            ("Updated since last trim".to_string(), PEACH)
        } else if bytes >= WORTH_IT_BYTES {
            (format!("Can free {}", size(bytes)), PEACH)
        } else if needs_steam_setup(g) {
            ("Needs a Steam setting".to_string(), PEACH)
        } else if g.options.iter().any(|o| o.size_bytes >= WORTH_IT_BYTES) {
            ("Trimmed, extras left".to_string(), MINT)
        } else {
            ("Nothing more to trim".to_string(), MINT)
        };
        ui.painter().text(
            pos2(x, y + 44.0),
            Align2::LEFT_TOP,
            &text,
            semi(13.5),
            color,
        );
        if resp.has_focus() {
            ui.painter()
                .rect_stroke(rect, Rounding::same(16.0), Stroke::new(2.0_f32, TEXT));
        }
        let spoken = format!("{}, {}. {text}", g.name, size(g.total_bytes));
        resp.widget_info(|| WidgetInfo::labeled(WidgetType::Button, true, &spoken));
        if resp
            .on_hover_cursor(egui::CursorIcon::PointingHand)
            .clicked()
        {
            self.act = Some(Act::Go(Screen::Game(g.id.clone())));
        }
    }

    fn copies(&mut self, ui: &mut Ui) {
        let held: Vec<(GameFull, u64)> = self
            .games
            .iter()
            .map(|g| (g.clone(), g.backup_bytes))
            .filter(|(g, b)| *b >= 1_000_000 || (g.has_backup && installed(g)))
            .collect();
        if held.is_empty() {
            return;
        }
        let total: u64 = held.iter().map(|(_, b)| b).sum();
        ui.add_space(20.0);
        section(
            ui,
            "Safety copies",
            &format!("Using {}. Remove one once you're happy with the game.", size(total)),
        );
        for (g, bytes) in held {
            Frame::none()
                .fill(SURFACE)
                .rounding(Rounding::same(14.0))
                .inner_margin(Margin::symmetric(16.0, 12.0))
                .show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    let tex = self.texture(ui.ctx(), &g.icon_image);
                    ui.horizontal(|ui| {
                        let (r, _) = ui.allocate_exact_size(Vec2::splat(38.0), Sense::hover());
                        cover(ui, tex.as_ref(), r, Rounding::same(8.0), "");
                        ui.add_space(6.0);
                        ui.vertical(|ui| {
                            ui.spacing_mut().item_spacing.y = 1.0;
                            label(ui, &g.name, semi(15.0), TEXT);
                            let state = if installed(&g) && copy_useless(&g) {
                                format!("{}, from before a game update", size(bytes))
                            } else if installed(&g) {
                                size(bytes)
                            } else {
                                format!("{}, left over from a game that isn't installed", size(bytes))
                            };
                            label(ui, state, body(13.5), SOFT);
                        });
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            self.copy_buttons(ui, &g);
                        });
                    });
                });
            ui.add_space(2.0);
        }
    }

    fn copy_buttons(&mut self, ui: &mut Ui, g: &GameFull) {
        let ready = !self.loading;
        if g.has_backup
            && button(ui, Kind::Danger, Some(icon::TRASH), "Remove copy", ready).clicked()
        {
            self.act = Some(Act::Ask(Dialog::RemoveCopy(g.id.clone())));
        }
        if installed(g)
            && !copy_useless(g)
            && button(ui, Kind::Quiet, Some(icon::UNDO), "Undo slimming", ready).clicked()
        {
            self.act = Some(Act::Ask(Dialog::Undo(g.id.clone())));
        }
    }

    fn also_supported(&mut self, ui: &mut Ui) {
        let mut others: Vec<String> = self
            .games
            .iter()
            .filter(|g| !installed(g))
            .map(|g| g.name.clone())
            .collect();
        if others.is_empty() {
            return;
        }
        others.sort();
        ui.add_space(24.0);
        let any = self.games.iter().any(installed);
        section(ui, if any { "Also works with" } else { "Works with" }, "");
        label(ui, join(&others), body(15.0), SOFT);
    }

    // ---------- Review ----------

    fn review(&mut self, ctx: &egui::Context, blocked: bool) {
        self.top_bar(ctx, Some("Choose what to trim"), blocked);
        let jobs = self.slim_jobs();
        let chosen: Vec<_> = jobs
            .iter()
            .filter(|(g, ..)| !self.skipped.contains(&g.id))
            .collect();
        let before: u64 = chosen.iter().map(|(g, ..)| g.total_bytes).sum();
        let free: u64 = chosen.iter().map(|(_, _, b)| b).sum();
        let list: Vec<SlimJob> = chosen
            .iter()
            .map(|(g, ids, _)| (g.id.clone(), g.name.clone(), ids.iter().cloned().collect()))
            .collect();
        self.action_bar(ctx, before, free, list, blocked);

        egui::CentralPanel::default()
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                page(ui, PAGE_W, |ui| {
                    self.two_columns(
                        ui,
                        |app, ui| {
                            if jobs.is_empty() {
                                panel(ui, SURFACE, |ui| {
                                    label(ui, "Nothing to trim with these answers", semi(17.0), TEXT);
                                    label(
                                        ui,
                                        "Try changing an answer, or open a game from the library \
                                         to see everything it offers.",
                                        body(14.5),
                                        SOFT,
                                    );
                                });
                            }
                            for (g, ids, bytes) in &jobs {
                                app.review_row(ui, g, ids, *bytes);
                            }
                        },
                        |app, ui| {
                            app.copy_choice(ui);
                            ui.add_space(14.0);
                            label(ui, "Your answers", semi(15.0), TEXT);
                            let open: Vec<usize> = (0..QUESTIONS.len())
                                .filter(|i| app.stake(*i) > 0)
                                .collect();
                            app.question_cards(ui, &open, 1);
                        },
                    );
                });
            });
    }

    fn two_columns(
        &mut self,
        ui: &mut Ui,
        left: impl FnOnce(&mut Self, &mut Ui),
        right: impl FnOnce(&mut Self, &mut Ui),
    ) {
        let full = ui.available_rect_before_wrap();
        let split = full.right() - SIDE_W;
        let l = Rect::from_min_max(full.min, pos2(split - 10.0, full.bottom()));
        let r = Rect::from_min_max(pos2(split, full.top()), pos2(full.right() + 14.0, full.bottom()));
        ui.allocate_new_ui(UiBuilder::new().max_rect(l).id_salt("left"), |ui| {
            ScrollArea::vertical()
                .id_salt("left")
                .auto_shrink(false)
                .show(ui, |ui| {
                    // Leave room for the floating scroll bar.
                    ui.set_width(ui.available_width() - 14.0);
                    left(self, ui);
                    ui.add_space(16.0);
                });
        });
        ui.allocate_new_ui(UiBuilder::new().max_rect(r).id_salt("right"), |ui| {
            ScrollArea::vertical()
                .id_salt("right")
                .auto_shrink(false)
                .show(ui, |ui| {
                    // Leave room for the floating scroll bar.
                    ui.set_width(ui.available_width() - 14.0);
                    right(self, ui);
                    ui.add_space(16.0);
                });
        });
    }

    fn review_row(&mut self, ui: &mut Ui, g: &GameFull, ids: &BTreeSet<String>, bytes: u64) {
        let on = !self.skipped.contains(&g.id);
        let text = summary(&g.id, g.options.iter().filter(|o| ids.contains(&o.id)));
        let w = ui.available_width();
        let img = vec2(118.0, 118.0 * COVER_RATIO);
        let tx = 16.0 + img.x + 16.0;
        let tw = w - tx - 170.0;
        let name = wrap(ui, &g.name, semi(16.0), TEXT, tw);
        let what = wrap(ui, &text, body(13.5), SOFT, tw);
        let text_h = name.size().y + 3.0 + what.size().y;
        let h = text_h.max(img.y) + 28.0;
        let (rect, resp) = ui.allocate_exact_size(vec2(w, h), Sense::click());
        let t = ui.ctx().animate_bool(resp.id, resp.hovered());
        ui.painter()
            .rect_filled(rect, Rounding::same(16.0), mix(SURFACE, RAISED, t));
        let tex = self.texture(ui.ctx(), &g.header_image);
        let r = Rect::from_min_size(pos2(rect.left() + 16.0, rect.center().y - img.y / 2.0), img);
        cover(ui, tex.as_ref(), r, Rounding::same(8.0), "");
        let ty = rect.center().y - text_h / 2.0;
        let ny = ty + name.size().y + 3.0;
        ui.painter().galley(pos2(rect.left() + tx, ty), name, TEXT);
        ui.painter().galley(pos2(rect.left() + tx, ny), what, SOFT);
        ui.painter().text(
            pos2(rect.right() - 78.0, rect.center().y),
            Align2::RIGHT_CENTER,
            size(bytes),
            heavy(17.0),
            if on { PEACH } else { LILAC },
        );
        paint_switch(ui, resp.id, pos2(rect.right() - 38.0, rect.center().y), on, true);
        if resp.has_focus() {
            ui.painter()
                .rect_stroke(rect, Rounding::same(16.0), Stroke::new(2.0_f32, TEXT));
        }
        resp.widget_info(|| WidgetInfo::selected(WidgetType::Checkbox, true, on, &g.name));
        if resp
            .on_hover_cursor(egui::CursorIcon::PointingHand)
            .clicked()
        {
            if on {
                self.skipped.insert(g.id.clone());
            } else {
                self.skipped.remove(&g.id);
            }
        }
        ui.add_space(4.0);
    }

    fn copy_choice(&mut self, ui: &mut Ui) {
        label(ui, "If you change your mind", semi(15.0), TEXT);
        if radio_card(
            ui,
            self.keep_copy,
            "Keep a safety copy",
            "Undo any time. You get most of the space back when you remove the copy later.",
        ) {
            self.keep_copy = true;
        }
        if radio_card(
            ui,
            !self.keep_copy,
            "Free the space now",
            "No copy. To undo, Steam has to download the files again.",
        ) {
            self.keep_copy = false;
        }
    }

    /// The bar along the bottom with the result and the one main button.
    fn action_bar(
        &mut self,
        ctx: &egui::Context,
        before: u64,
        free: u64,
        jobs: Vec<SlimJob>,
        blocked: bool,
    ) {
        egui::TopBottomPanel::bottom("action")
            .exact_height(92.0)
            .show_separator_line(false)
            .frame(Frame::none().fill(BAR))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                page(ui, PAGE_W, |ui| {
                    ui.set_height(92.0);
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let text = match (free, jobs.len()) {
                            (0, _) => "Nothing selected".to_string(),
                            (_, 1) => "Slim this game".to_string(),
                            (_, n) => format!("Slim {n} games"),
                        };
                        let ready = free > 0 && !self.loading;
                        if button(ui, Kind::Primary, None, &text, ready).clicked() {
                            self.act = Some(if self.keep_copy {
                                Act::Slim(jobs)
                            } else {
                                Act::Ask(Dialog::SlimWithoutCopy(jobs))
                            });
                        }
                        ui.add_space(20.0);
                        let (r, _) =
                            ui.allocate_exact_size(vec2(ui.available_width(), 60.0), Sense::hover());
                        let share = free as f32 / before.max(1) as f32;
                        let title = if free > 0 {
                            format!("{} to free up", size(free))
                        } else {
                            "Pick something to trim".to_string()
                        };
                        ui.painter().text(
                            r.left_top(),
                            Align2::LEFT_TOP,
                            title,
                            heavy(18.0),
                            if free > 0 { PEACH } else { SOFT },
                        );
                        ui.painter().text(
                            r.right_top() + vec2(0.0, 5.0),
                            Align2::RIGHT_TOP,
                            if free > 0 {
                                format!("{} now, about {} after", size(before), size(before - free))
                            } else {
                                String::new()
                            },
                            body(13.5),
                            SOFT,
                        );
                        let bar = Rect::from_min_size(r.min + vec2(0.0, 32.0), vec2(r.width(), 14.0));
                        let stays = if before == 0 { 0.0 } else { 1.0 - share };
                        life_bar(ui, ui.id().with("ab"), bar, stays, share, (RAISED, LILAC, PEACH));
                    });
                });
            });
    }

    // ---------- One game ----------

    fn game_page(&mut self, ctx: &egui::Context, g: &GameFull, blocked: bool) {
        self.top_bar(ctx, Some(&g.name), blocked);
        let free = gain(g, &self.picks);
        let picks: Vec<String> = self.picks.iter().cloned().collect();
        if !g.options.is_empty() {
            let jobs = vec![(g.id.clone(), g.name.clone(), picks)];
            self.action_bar(ctx, g.total_bytes, free, jobs, blocked);
        }

        egui::CentralPanel::default()
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                page(ui, PAGE_W, |ui| {
                    self.two_columns(
                        ui,
                        |app, ui| app.game_options(ui, g),
                        |app, ui| app.game_side(ui, g),
                    );
                });
            });
    }

    fn game_options(&mut self, ui: &mut Ui, g: &GameFull) {
        if g.options.is_empty() {
            panel(ui, SURFACE, |ui| {
                label(ui, "Nothing more to trim", semi(18.0), MINT);
                label(
                    ui,
                    "This game is already as small as FG-Slim can make it.",
                    body(15.0),
                    SOFT,
                );
            });
            return;
        }
        let (mut safe, mut extra) = (Vec::new(), Vec::new());
        for o in &g.options {
            // An option that needs a partner is pointless when that partner is gone.
            if requires(&o.id).is_some_and(|r| !g.options.iter().any(|x| x.id == r)) {
                continue;
            }
            if o.default {
                safe.push(o);
            } else {
                extra.push(o);
            }
        }
        if !safe.is_empty() {
            section(ui, "Recommended", "Not needed for fights, online play or training.");
            for o in safe {
                self.option_row(ui, g, o);
            }
            ui.add_space(18.0);
        }
        if !extra.is_empty() {
            section(ui, "Optional", "You may notice these are gone.");
            let both = self.picks.iter().any(|i| is_eng_voice(i))
                && self.picks.iter().any(|i| is_jpn_voice(i));
            if both {
                notice(ui, "Removing both languages leaves fights without character voices.");
            }
            for o in &extra {
                self.option_row(ui, g, o);
            }
        }
    }

    fn option_row(&mut self, ui: &mut Ui, g: &GameFull, o: &SlimOption) {
        let on = self.picks.contains(&o.id);
        let enabled = requires(&o.id).map_or(true, |r| self.picks.contains(r));
        let words = wording(&g.id, o);
        let w = ui.available_width();
        let tw = w - 210.0;
        let fg = if enabled { TEXT } else { LILAC };
        let a = wrap(ui, &words.title, semi(15.5), fg, tw);
        let b = wrap(ui, &words.effect, body(13.5), if enabled { SOFT } else { LILAC }, tw);
        let h = a.size().y + b.size().y + 26.0;
        let sense = if enabled { Sense::click() } else { Sense::hover() };
        let (rect, resp) = ui.allocate_exact_size(vec2(w, h), sense);
        let t = ui.ctx().animate_bool(resp.id, enabled && resp.hovered());
        ui.painter()
            .rect_filled(rect, Rounding::same(14.0), mix(SURFACE, RAISED, t));
        paint_switch(ui, resp.id, pos2(rect.left() + 38.0, rect.center().y), on, enabled);
        let x = rect.left() + 76.0;
        let by = rect.top() + 14.0 + a.size().y;
        ui.painter().galley(pos2(x, rect.top() + 12.0), a, fg);
        ui.painter().galley(pos2(x, by), b, SOFT);
        ui.painter().text(
            pos2(rect.right() - 20.0, rect.center().y),
            Align2::RIGHT_CENTER,
            size(o.size_bytes),
            semi(15.5),
            if on { PEACH } else { SOFT },
        );
        if resp.has_focus() {
            ui.painter()
                .rect_stroke(rect, Rounding::same(14.0), Stroke::new(2.0_f32, TEXT));
        }
        resp.widget_info(|| {
            WidgetInfo::selected(WidgetType::Checkbox, enabled, on, &words.title)
        });
        if resp.clicked() {
            if on {
                self.picks.remove(&o.id);
                drop_orphans(&mut self.picks);
            } else {
                self.picks.insert(o.id.clone());
            }
        }
        // The worker's own wording, for people who want the technical version.
        if words.title != o.label {
            resp.on_hover_text(RichText::new(format!("{}\n{}", o.label, o.description)).size(13.0));
        }
        ui.add_space(2.0);
    }

    fn game_side(&mut self, ui: &mut Ui, g: &GameFull) {
        let w = ui.available_width();
        let tex = self.texture(ui.ctx(), &g.header_image);
        let (r, _) = ui.allocate_exact_size(vec2(w, w * COVER_RATIO), Sense::hover());
        cover(ui, tex.as_ref(), r, Rounding::same(16.0), &g.name);
        ui.add_space(4.0);
        ui.horizontal(|ui| {
            label(ui, size(g.total_bytes), semi(15.0), TEXT);
            label(ui, "on your drive", body(14.5), SOFT);
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                if link(ui, "Open folder").clicked() {
                    self.act = Some(Act::OpenFolder(g.game_dir.clone()));
                }
            });
        });
        ui.add_space(10.0);

        if let Some((job, bytes)) = again(g, &self.answers) {
            panel(ui, SURFACE, |ui| {
                label(ui, "Updated since last trim", semi(15.5), PEACH);
                label(
                    ui,
                    format!("Steam put some trimmed files back. {}", again_text(g, bytes)),
                    body(13.5),
                    SOFT,
                );
                ui.add_space(6.0);
                self.again_button(ui, job);
            });
            ui.add_space(10.0);
        }

        if g.missing_dll {
            panel(ui, SURFACE, |ui| {
                label(ui, "Some options need another file", semi(15.5), TEXT);
                label(
                    ui,
                    "Shrinking this game's textures needs oo2core_9_win64.dll. FG-Slim can't \
                     include it, but uses the copy from any Steam game that has one. You can also \
                     put it in FG-Slim's tools folder, then check again.",
                    body(13.5),
                    SOFT,
                );
                ui.add_space(6.0);
                let tools = std::env::current_exe().ok().and_then(|p| Some(p.parent()?.join("tools")));
                if let Some(dir) = tools.filter(|d| d.is_dir()) {
                    if button(ui, Kind::Quiet, None, "Open tools folder", true).clicked() {
                        self.act = Some(Act::OpenFolder(dir.to_string_lossy().into_owned()));
                    }
                }
            });
            ui.add_space(10.0);
        }

        if needs_steam_setup(g) {
            panel(ui, SURFACE, |ui| {
                label(ui, "Needs a Steam setting", semi(15.5), PEACH);
                label(
                    ui,
                    "Once slimmed, this game only starts with one extra launch option in Steam. \
                     FG-Slim can add it for you.",
                    body(13.5),
                    SOFT,
                );
                ui.add_space(6.0);
                if button(ui, Kind::Quiet, None, "Set it up", !self.loading).clicked() {
                    self.act = Some(Act::Ask(Dialog::SteamSetup(g.id.clone())));
                }
            });
            ui.add_space(10.0);
        }

        if g.has_backup {
            panel(ui, SURFACE, |ui| {
                label(ui, "Safety copy", semi(15.5), TEXT);
                let text = if copy_useless(g) {
                    format!(
                        "Using {}. It's from before a game update, so it can't undo anything now.",
                        size(g.backup_bytes)
                    )
                } else {
                    format!(
                        "Using {}. Play a few matches first, then remove it to get the space back.",
                        size(g.backup_bytes)
                    )
                };
                label(ui, text, body(13.5), SOFT);
                ui.add_space(6.0);
                ui.horizontal_wrapped(|ui| self.copy_buttons_small(ui, g));
            });
            ui.add_space(10.0);
        }
        if !g.options.is_empty() {
            self.copy_choice(ui);
        }
    }

    fn copy_buttons_small(&mut self, ui: &mut Ui, g: &GameFull) {
        if !copy_useless(g)
            && button(ui, Kind::Quiet, Some(icon::UNDO), "Undo", !self.loading).clicked()
        {
            self.act = Some(Act::Ask(Dialog::Undo(g.id.clone())));
        }
        if g.has_backup
            && button(ui, Kind::Danger, Some(icon::TRASH), "Remove copy", !self.loading).clicked()
        {
            self.act = Some(Act::Ask(Dialog::RemoveCopy(g.id.clone())));
        }
    }

    // ---------- Working ----------

    fn working(&mut self, ctx: &egui::Context, blocked: bool) {
        let Some(job) = &self.job else {
            self.screen = Screen::Library;
            return;
        };
        let count = job.games.len();
        let (id, name) = job
            .games
            .get(job.index)
            .map(|(id, name, _)| (id.clone(), name.clone()))
            .unwrap_or_default();
        let part = if job.steps > 0 {
            (job.step as f32 / job.steps as f32).clamp(0.0, 1.0)
        } else {
            0.0
        };
        let frac = if job.checking {
            1.0
        } else {
            (job.index as f32 + part) / count.max(1) as f32
        };
        let title = if job.checking {
            "Checking the result".to_string()
        } else {
            match job.kind {
                JobKind::Slim => format!("Slimming {name}"),
                JobKind::Undo => format!("Restoring {name}"),
                JobKind::RemoveCopy => "Removing the safety copy".to_string(),
                JobKind::SteamSetup => "Setting up Steam".to_string(),
            }
        };
        let sub = match job.kind {
            _ if job.checking => "Almost done.".to_string(),
            JobKind::SteamSetup => "Steam may close and open again. That's expected.".to_string(),
            _ if count > 1 => format!(
                "Game {} of {count}. Keep FG-Slim open and don't start the game.",
                job.index + 1
            ),
            _ => "Keep FG-Slim open and don't start the game.".to_string(),
        };
        let known = job.checking || (job.steps > 1 || job.index > 0);
        let detail = job.detail.clone();
        let checking = job.checking;
        let tex = self
            .game(&id)
            .map(|g| g.header_image.clone())
            .and_then(|p| self.texture(ctx, &p));

        egui::CentralPanel::default()
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                page(ui, 620.0, |ui| {
                    ui.add_space(((ui.available_height() - 430.0) / 2.0).max(16.0));
                    ui.vertical_centered(|ui| {
                        let (r, _) =
                            ui.allocate_exact_size(vec2(400.0, 400.0 * COVER_RATIO), Sense::hover());
                        cover(ui, tex.as_ref(), r, Rounding::same(18.0), &name);
                        ui.add_space(20.0);
                        label(ui, &title, heavy(27.0), TEXT);
                        label(ui, &sub, body(15.5), SOFT);
                        ui.add_space(18.0);
                        let (r, resp) = ui
                            .allocate_exact_size(vec2(ui.available_width(), 24.0), Sense::hover());
                        if known {
                            life_bar(ui, resp.id, r, 0.0, frac, (RAISED, LILAC, PEACH));
                        } else {
                            // No step count yet: a block slides back and forth.
                            let t = ui.input(|i| i.time) as f32;
                            let at = (t * 1.6).sin() * 0.5 + 0.5;
                            sweep(ui, r, at * 0.75);
                            ui.ctx().request_repaint();
                        }
                        resp.widget_info(|| {
                            WidgetInfo::labeled(
                                WidgetType::ProgressIndicator,
                                true,
                                format!("{:.0}%", frac * 100.0),
                            )
                        });
                        ui.add_space(4.0);
                        if known && !checking {
                            label(ui, format!("{:.0}%", frac * 100.0), semi(16.0), PEACH);
                        }
                        ui.add_space(6.0);
                        let text = if self.show_details { "Hide details" } else { "Show details" };
                        if link(ui, text).clicked() {
                            self.show_details = !self.show_details;
                        }
                        if self.show_details {
                            label(ui, &detail, body(13.5), SOFT);
                        }
                    });
                });
            });
    }

    // ---------- Done ----------

    fn done(&mut self, ctx: &egui::Context, blocked: bool) {
        let Some(out) = self.outcome.take() else {
            self.screen = Screen::Library;
            return;
        };
        egui::CentralPanel::default()
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                ScrollArea::vertical().auto_shrink(false).show(ui, |ui| {
                    page(ui, 700.0, |ui| {
                        ui.add_space(44.0);
                        self.done_body(ui, &out);
                        ui.add_space(24.0);
                    });
                });
            });
        if self.outcome.is_none() {
            self.outcome = Some(out);
        }
    }

    fn done_body(&mut self, ui: &mut Ui, out: &Outcome) {
        let failed = out.failed();
        let all_failed = failed == out.games.len();
        let (freed, held) = (out.freed(), out.held());
        let first = out.games.first().map(|g| g.name.clone()).unwrap_or_default();

        let title = if all_failed {
            match out.kind {
                JobKind::Slim => "Slimming didn't finish",
                JobKind::Undo => "Couldn't undo this",
                JobKind::RemoveCopy => "Couldn't remove the copy",
                JobKind::SteamSetup => "Steam wasn't changed",
            }
            .to_string()
        } else {
            match out.kind {
                _ if !out.measured => "Finished".to_string(),
                JobKind::Slim | JobKind::RemoveCopy if freed >= 1_000_000 => {
                    format!("You freed {}", size(freed))
                }
                JobKind::Slim => "All slimmed".to_string(),
                JobKind::Undo => "Back to how it was".to_string(),
                JobKind::RemoveCopy => "Safety copy removed".to_string(),
                JobKind::SteamSetup => "Steam is ready".to_string(),
            }
        };
        let detail = if all_failed {
            match out.kind {
                JobKind::SteamSetup => {
                    "Close Steam yourself, then try again.".to_string()
                }
                _ => "Close the game if it's running, check that the drive has free space, then \
                      try again."
                    .to_string(),
            }
        } else {
            match out.kind {
                _ if !out.measured => {
                    "The work is done, but the new size couldn't be measured.".to_string()
                }
                JobKind::Slim if failed > 0 => format!(
                    "{} didn't finish. Close the game if it's running, then try that one again.",
                    join(
                        &out.games
                            .iter()
                            .filter(|g| g.error.is_some())
                            .map(|g| g.name.clone())
                            .collect::<Vec<_>>()
                    )
                ),
                JobKind::Slim if held >= 1_000_000 => format!(
                    "Another {} is in safety copies. Play a few matches, then remove the copies \
                     to get that space back.",
                    size(held)
                ),
                JobKind::Slim => "Start a game and play a match to make sure you're happy.".into(),
                JobKind::Undo => format!("{first} has its original files again."),
                JobKind::RemoveCopy => {
                    "If you ever want the original files, Steam can download them again.".into()
                }
                JobKind::SteamSetup => format!("{first} will now start with the right setting."),
            }
        };

        ui.vertical_centered(|ui| {
            let (r, _) = ui.allocate_exact_size(Vec2::splat(76.0), Sense::hover());
            let (color, glyph) = if failed > 0 {
                (ROSE, icon::WARN)
            } else {
                (MINT, icon::CHECK)
            };
            ui.painter().circle_filled(r.center(), 38.0, color);
            ui.painter()
                .text(r.center(), Align2::CENTER_CENTER, glyph, icons(34.0), INK);
            ui.add_space(12.0);
            label(ui, title, heavy(38.0), TEXT);
            let g = {
                let mut job = egui::text::LayoutJob::simple(detail, body(16.0), SOFT, 540.0);
                job.halign = Align::Center;
                job
            };
            ui.label(g);
        });
        ui.add_space(22.0);

        if matches!(out.kind, JobKind::Slim) || failed > 0 {
            for g in &out.games {
                self.result_row(ui, out, g);
            }
        }

        // Slimmed games that won't start until Steam knows about the extra setting.
        for r in &out.games {
            let Some(g) = self.game(&r.id).cloned() else { continue };
            if out.kind == JobKind::Slim && r.error.is_none() && needs_steam_setup(&g) {
                ui.add_space(6.0);
                panel(ui, SURFACE, |ui| {
                    ui.horizontal(|ui| {
                        ui.vertical(|ui| {
                            ui.set_width(ui.available_width() - 130.0);
                            label(
                                ui,
                                format!("One more step for {}", g.name),
                                semi(16.0),
                                PEACH,
                            );
                            label(
                                ui,
                                "It needs a Steam setting before it will start.",
                                body(14.0),
                                SOFT,
                            );
                        });
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            if button(ui, Kind::Quiet, None, "Set it up", true).clicked() {
                                self.act = Some(Act::Ask(Dialog::SteamSetup(g.id.clone())));
                            }
                        });
                    });
                });
            }
        }

        ui.add_space(16.0);
        ui.vertical_centered(|ui| {
            if button(ui, Kind::Primary, None, "Back to my games", true).clicked() {
                self.act = Some(Act::Go(Screen::Library));
            }
        });
    }

    fn result_row(&mut self, ui: &mut Ui, out: &Outcome, g: &GameResult) {
        Frame::none()
            .fill(SURFACE)
            .rounding(Rounding::same(14.0))
            .inner_margin(Margin::symmetric(18.0, 13.0))
            .show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    label(ui, &g.name, semi(15.5), TEXT);
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if g.error.is_some() {
                            label(ui, "Didn't finish", semi(14.5), ROSE);
                        } else if out.measured {
                            label(
                                ui,
                                format!("{} to {}", size(g.before.game), size(g.after.game)),
                                semi(14.5),
                                MINT,
                            );
                        }
                    });
                });
                if let Some(e) = &g.error {
                    let text = if self.show_details { "Hide details" } else { "Show details" };
                    if link(ui, text).clicked() {
                        self.show_details = !self.show_details;
                    }
                    if self.show_details {
                        label(ui, e, body(13.5), SOFT);
                    }
                }
            });
        ui.add_space(2.0);
    }

    // ---------- Questions ----------

    fn dialogs(&mut self, ctx: &egui::Context) {
        let Some(d) = self.dialog.clone() else { return };
        let name = |id: &str| self.game(id).map(|g| g.name.clone()).unwrap_or_default();
        let bytes = |id: &str| self.game(id).map_or(0, |g| g.backup_bytes);
        let (title, text, yes, no, act, danger) = match d {
            Dialog::SlimWithoutCopy(jobs) => (
                "Slim without a safety copy?".to_string(),
                "The files are deleted right away. If you want them back later, Steam has to \
                 download them again. Close the game first if it's running."
                    .to_string(),
                "Slim now",
                "Cancel",
                Act::Slim(jobs),
                false,
            ),
            Dialog::Undo(id) => (
                format!("Undo slimming for {}?", name(&id)),
                format!(
                    "This puts the original files back and the game grows again, using the {} \
                     safety copy. Close the game first if it's running.",
                    size(bytes(&id))
                ),
                "Undo slimming",
                "Cancel",
                Act::Undo(id),
                false,
            ),
            Dialog::RemoveCopy(id) if !self.game(&id).is_some_and(installed) => (
                "Remove this leftover copy?".to_string(),
                format!(
                    "You get {} back. {} isn't installed, so nothing is using these files.",
                    size(bytes(&id)),
                    name(&id)
                ),
                "Remove copy",
                "Keep it",
                Act::RemoveCopy(id),
                true,
            ),
            Dialog::RemoveCopy(id) => (
                "Remove this safety copy?".to_string(),
                format!(
                    "You get {} back. After this, the only way to undo slimming {} is to have \
                     Steam download the files again.",
                    size(bytes(&id)),
                    name(&id)
                ),
                "Remove copy",
                "Keep it",
                Act::RemoveCopy(id),
                true,
            ),
            Dialog::SteamSetup(id) => (
                "Let FG-Slim restart Steam?".to_string(),
                format!(
                    "To add the setting for {}, Steam closes and opens again. Finish any \
                     downloads and quit running games first.",
                    name(&id)
                ),
                "Restart Steam",
                "Not now",
                Act::SteamSetup(id),
                false,
            ),
            Dialog::Quit => (
                "Still working".to_string(),
                "Closing now could leave a game half changed. It's best to wait until this \
                 finishes."
                    .to_string(),
                "Close anyway",
                "Keep working",
                Act::Quit,
                true,
            ),
        };

        let screen = ctx.screen_rect();
        egui::Area::new("dialog".into())
            .order(egui::Order::Foreground)
            .fixed_pos(screen.min)
            .show(ctx, |ui| {
                let outside = ui.allocate_rect(screen, Sense::click());
                ui.painter()
                    .rect_filled(screen, 0.0, Color32::from_black_alpha(165));
                let w = 480.0;
                let t = wrap(ui, &title, heavy(23.0), TEXT, w - 60.0);
                let b = wrap(ui, &text, body(15.5), SOFT, w - 60.0);
                let h = t.size().y + b.size().y + 30.0 + 10.0 + 24.0 + 48.0 + 28.0;
                let card = Rect::from_center_size(screen.center(), vec2(w, h));
                ui.interact(card, ui.id().with("card"), Sense::click());
                ui.painter().rect_filled(card, Rounding::same(22.0), SURFACE);
                ui.painter()
                    .rect_stroke(card, Rounding::same(22.0), Stroke::new(1.0_f32, LINE));
                let at = card.min + vec2(30.0, 30.0);
                let below = at + vec2(0.0, t.size().y + 10.0);
                ui.painter().galley(at, t, TEXT);
                ui.painter().galley(below, b, SOFT);
                let row = Rect::from_min_size(
                    pos2(card.left() + 30.0, card.bottom() - 76.0),
                    vec2(w - 60.0, 48.0),
                );
                ui.allocate_new_ui(UiBuilder::new().max_rect(row), |ui| {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        // For risky choices the safe answer is the highlighted one.
                        let (yes_kind, no_kind) = if danger {
                            (Kind::Danger, Kind::Primary)
                        } else {
                            (Kind::Primary, Kind::Quiet)
                        };
                        let (yes_clicked, no_clicked) = if danger {
                            let n = button(ui, no_kind, None, no, true).clicked();
                            (button(ui, yes_kind, None, yes, true).clicked(), n)
                        } else {
                            let y = button(ui, yes_kind, None, yes, true).clicked();
                            (y, button(ui, no_kind, None, no, true).clicked())
                        };
                        if yes_clicked {
                            self.dialog = None;
                            self.act = Some(act);
                        } else if no_clicked {
                            self.act = Some(Act::CloseDialog);
                        }
                    });
                });
                if outside.clicked() || ui.input(|i| i.key_pressed(egui::Key::Escape)) {
                    self.act = Some(Act::CloseDialog);
                }
            });
    }
}

fn again_text(g: &GameFull, bytes: u64) -> String {
    let old = size(g.outdated_backup_bytes);
    match (bytes, g.outdated_backup_bytes) {
        (_, 0) => format!("Free up about {} with the same choices.", size(bytes)),
        (0, _) => format!("Clear out {old} of old safety copy."),
        _ => format!(
            "Free up about {} with the same choices, plus {old} of old safety copy.",
            size(bytes)
        ),
    }
}

fn notice(ui: &mut Ui, text: &str) {
    let w = ui.available_width();
    let g = wrap(ui, text, body(14.0), INK, w - 62.0);
    let (r, _) = ui.allocate_exact_size(vec2(w, g.size().y + 22.0), Sense::hover());
    ui.painter().rect_filled(r, Rounding::same(12.0), PEACH);
    ui.painter().text(
        pos2(r.left() + 25.0, r.center().y),
        Align2::CENTER_CENTER,
        icon::WARN,
        icons(17.0),
        INK,
    );
    ui.painter().galley(pos2(r.left() + 46.0, r.top() + 11.0), g, INK);
    ui.add_space(2.0);
}

fn sweep(ui: &Ui, rect: Rect, at: f32) {
    let id = ui.id().with("sweep-track");
    life_bar(ui, id, rect, 0.0, 0.0, (RAISED, LILAC, PEACH));
    let w = rect.width() * 0.25;
    let r = Rect::from_min_size(
        rect.min + vec2(at * (rect.width() - 13.0), 0.0),
        vec2(w, rect.height()),
    );
    life_bar(ui, ui.id().with("sweep"), r, 1.0, 0.0, (PEACH, PEACH, PEACH));
}

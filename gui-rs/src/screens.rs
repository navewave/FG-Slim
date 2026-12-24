//! Every screen, in the order people meet them:
//! Library -> Review (or one Game) -> Working -> Done.

use crate::backend::GameFull;
use crate::friendly::{is_eng_voice, is_jpn_voice, plural, requires, size, summary, wording};
use crate::backend::SlimOption;
use crate::pace::{clock, left_text};
use crate::questions::{at_stake, cut, QUESTIONS};
use crate::theme::*;
use crate::widgets::*;
use crate::*;
use eframe::egui::collapsing_header::CollapsingState;
use eframe::egui::{
    pos2, vec2, Align, Align2, Color32, Frame, Layout, Margin, Rect, RichText, Rounding,
    ScrollArea, Sense, Stroke, Ui, UiBuilder, Vec2, WidgetInfo, WidgetType,
};

const COVER_RATIO: f32 = 215.0 / 460.0;
const PAGE_W: f32 = 1180.0;
const GUTTER: f32 = 28.0;
const SIDE_W: f32 = 344.0;
const FOOTER_H: f32 = 90.0;
/// For pages with little on them.
const NARROW_W: f32 = 920.0;
/// The least room the storage meter in the footer needs.
const METER_W: f32 = 290.0;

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

/// One question across all games: the most it can free, what it frees right now, and what
/// the answers alone would free (games with too little to gain are left out of `cut`).
#[derive(Default)]
struct Effect {
    stake: u64,
    cut: u64,
    wanted: u64,
}

/// What the storage meter in the footer shows.
struct Storage {
    now: u64,
    free: u64,
    /// Shown on hover.
    hint: String,
}

/// Space used now and after trimming, at the left of the footer. Fills the rest of the row.
fn meter(ui: &mut Ui, s: &Storage) {
    let (area, resp) =
        ui.allocate_exact_size(vec2(ui.available_width(), 62.0), Sense::hover());
    let r = area.with_max_x(area.left() + area.width().min(380.0));
    let ctx = ui.ctx();
    let free = count_to(ctx, egui::Id::new("meter-free"), s.free).min(s.now);
    let now = count_to(ctx, egui::Id::new("meter-now"), s.now);
    let (title, note, color) = if s.free > 0 {
        let after = now.saturating_sub(free);
        (
            format!("{} to free up", size(free)),
            format!("{} now, about {} after", size(now), size(after)),
            PEACH,
        )
    } else {
        ("Nothing picked to trim".to_string(), format!("{} now", size(now)), SOFT)
    };
    let p = ui.painter();
    p.text(r.left_top(), Align2::LEFT_TOP, &title, heavy(17.0), color);
    p.text(r.left_bottom(), Align2::LEFT_BOTTOM, &note, body(13.0), SOFT);
    let bar = Rect::from_min_size(r.min + vec2(0.0, 28.0), vec2(r.width(), 10.0));
    let share = s.free as f32 / s.now.max(1) as f32;
    let id = egui::Id::new("meter");
    life_bar(ui, id, bar, 1.0 - share, share, (RAISED, LILAC, PEACH));
    let spoken = format!("{title}. {note}");
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Label, true, &spoken));
    resp.on_hover_text(&s.hint);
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

    /// Pages fade in and settle into place.
    fn enter(&self, ui: &mut Ui) {
        let id = egui::Id::new(("enter", format!("{:?}", self.screen)));
        let t = appear(ui.ctx(), id, 0.2);
        ui.set_opacity(t);
        ui.add_space(12.0 * (1.0 - t));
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
                                let (glyph, text) = if self.loading {
                                    (icon::BUSY, "Checking")
                                } else {
                                    (icon::REFRESH, "Check again")
                                };
                                let b = button(
                                    ui,
                                    Kind::Quiet,
                                    Some(glyph),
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

    /// Every game on the review page. One stays listed when all its changes were switched
    /// off by hand, so they can be switched on again.
    fn reviewed(&self) -> Vec<(GameFull, BTreeSet<String>, u64)> {
        self.games
            .iter()
            .filter(|g| installed(g) && !g.options.is_empty())
            .filter_map(|g| {
                let ids = self.chosen(g);
                let bytes = gain(g, &ids);
                let keep = bytes > 0 || self.custom.contains_key(&g.id);
                keep.then(|| (g.clone(), ids, bytes))
            })
            .collect()
    }

    // ---------- Library ----------

    fn library(&mut self, ctx: &egui::Context, blocked: bool) {
        self.top_bar(ctx, None, blocked);
        self.next_step(ctx, blocked);
        egui::CentralPanel::default()
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                self.enter(ui);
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
                        let mut text = format!("FG-Slim {}", env!("CARGO_PKG_VERSION"));
                        if !self.scripts_version.is_empty() {
                            text += &format!(", game scripts {}", self.scripts_version);
                        }
                        label(ui, text, body(12.5), LILAC);
                        ui.add_space(16.0);
                    });
                });
            });
    }

    /// Disk use of all installed games together.
    fn storage(&self, free: u64) -> Storage {
        let mine = self.games.iter().filter(|g| installed(g));
        let (mut count, mut now, mut copies) = (0, 0, 0);
        for g in mine {
            count += 1;
            now += g.total_bytes;
            copies += g.backup_bytes;
        }
        let mut hint = format!("All {} together", plural(count, "game"));
        if copies >= 1_000_000 {
            hint += &format!(". Safety copies use another {}", size(copies));
        }
        Storage { now, free, hint }
    }

    /// The bar along the bottom of the front page that leads on to the review.
    fn next_step(&mut self, ctx: &egui::Context, blocked: bool) {
        if !self.games.iter().any(installed) {
            return;
        }
        let jobs = self.reviewed();
        let on = jobs.iter().filter(|(g, ..)| !self.skipped.contains(&g.id));
        let free: u64 = on.map(|(_, _, b)| b).sum();
        let left = QUESTIONS.len() - self.answers.count();
        let detail = match left {
            0 if free > 0 => "All questions answered. Next, check what goes.".to_string(),
            0 => "Change an answer, or pick a game to see its extras.".to_string(),
            n => format!("{} left. Skipped ones use our recommendation.", plural(n, "question")),
        };
        let storage = self.storage(free);
        egui::TopBottomPanel::bottom("footer")
            .exact_height(FOOTER_H)
            .show_separator_line(false)
            .frame(Frame::none().fill(BAR))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                page(ui, PAGE_W, |ui| {
                    ui.set_height(FOOTER_H);
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let ready = !jobs.is_empty() && !self.loading;
                        let (glyph, text) = if self.loading {
                            (Some(icon::BUSY), "Checking your games")
                        } else {
                            (None, "Choose what to trim")
                        };
                        if button(ui, Kind::Primary, glyph, text, ready).clicked() {
                            self.act = Some(Act::Go(Screen::Review));
                        }
                        ui.add_space(12.0);
                        let room = ui.available_width() - METER_W - 24.0;
                        let g = wrap(ui, &detail, body(13.5), SOFT, room.min(320.0));
                        let (r, _) = ui.allocate_exact_size(g.size(), Sense::hover());
                        ui.painter().galley(r.min, g, SOFT);
                        ui.add_space(12.0);
                        meter(ui, &storage);
                    });
                });
            });
    }

    fn hero(&mut self, ui: &mut Ui) {
        let mine: Vec<GameFull> = self.games.iter().filter(|g| installed(g)).cloned().collect();
        let wins: Vec<(GameFull, u64)> = mine
            .iter()
            .map(|g| (g.clone(), gain(g, &self.planned(g))))
            .filter(|(_, b)| *b > 0)
            .collect();
        // Every game with something to trim may be switched off on the review page.
        let all_off = wins.is_empty() && mine.iter().any(|g| gain(g, &self.chosen(g)) > 0);
        let free: u64 = wins.iter().map(|(_, b)| b).sum();

        let first_load = self.loading && self.games.is_empty();
        let failed = self.load_error.is_some();
        let answered = self.answers.count() > 0;
        let checking = self.loading;
        let has_gain = !checking && !failed && (free > 0 || all_off);
        let fg = TEXT;
        let title_color = if has_gain {
            PEACH
        } else if checking || failed || mine.is_empty() {
            TEXT
        } else {
            MINT
        };

        let w = ui.available_width();
        let h = 226.0;
        let (rect, _) = ui.allocate_exact_size(vec2(w, h), Sense::hover());
        ui.painter().rect_filled(rect, Rounding::same(24.0), BAR);

        // The player's own library, the way Steam shows it.
        let paths: Vec<String> = mine.iter().map(|g| g.cover_image.clone()).collect();
        let covers: Vec<_> = paths.iter().filter_map(|p| self.texture(p)).collect();
        cover_wall(ui, rect, &covers, GROUND);

        let text_w = if covers.is_empty() { w - 72.0 } else { w * 0.56 };
        let inner = Rect::from_min_size(rect.min + vec2(34.0, 0.0), vec2(text_w, h));
        let (title, detail) = if first_load {
            (
                "Looking for your games".to_string(),
                "Checking your Steam library. This usually takes a few seconds.".to_string(),
            )
        } else if checking {
            (
                "Checking your games".to_string(),
                "Looking for changes since last time. You can already answer the questions below."
                    .to_string(),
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
                format!("Free up {}", size(count_to(ui.ctx(), ui.id().with("free"), free))),
                format!("{what} Fighters, stages, online play and training mode all stay."),
            )
        } else if all_off {
            (
                "No games selected".to_string(),
                "You switched every game off. Choose which ones to trim to continue.".to_string(),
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

        let big = if has_gain && free > 0 { 50.0 } else { 34.0 };
        let t = wrap(ui, &title, heavy(big), title_color, text_w);
        let d = wrap(ui, &detail, body(16.0), fg, text_w.min(560.0));
        let bar_h = if checking { 32.0 } else { 0.0 };
        let btn_h = if failed { 62.0 } else { 0.0 };
        let mut y =
            inner.center().y - (t.size().y + 6.0 + d.size().y + bar_h + btn_h) / 2.0;
        let x = inner.left();
        let (th, dh) = (t.size().y, d.size().y);
        ui.painter().galley(pos2(x, y), t, title_color);
        y += th + 6.0;
        ui.painter().galley(pos2(x, y), d, fg);
        y += dh;

        if checking {
            let bar = Rect::from_min_size(pos2(x, y + 18.0), vec2(text_w.min(420.0), 14.0));
            let t = ui.input(|i| i.time) as f32;
            sweep(ui, bar, ((t * 1.6).sin() * 0.5 + 0.5) * 0.75);
            ui.ctx().request_repaint();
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
        section(ui, "Updated since you trimmed them", "Steam put some trimmed files back.");
        for (g, job, bytes) in list {
            Frame::none()
                .fill(SURFACE)
                .rounding(Rounding::same(14.0))
                .inner_margin(Margin::symmetric(16.0, 12.0))
                .show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    let tex = self.texture(&g.icon_image);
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
            (Kind::Primary, "Trim again")
        };
        if button(ui, kind, None, text, !self.loading).clicked() {
            self.act = Some(if self.keep_copy || job.2.is_empty() {
                Act::Slim(vec![job])
            } else {
                Act::Ask(Dialog::SlimWithoutCopy(vec![job]))
            });
        }
    }

    /// What one question does across the installed games.
    fn effect(&self, question: usize) -> Effect {
        let topic = QUESTIONS[question].topic;
        let mut e = Effect::default();
        for g in self.games.iter().filter(|g| installed(g)) {
            e.stake += at_stake(g, topic);
            e.cut += cut(g, &self.planned(g), topic);
            e.wanted += cut(g, &preset(g, &self.answers), topic);
        }
        e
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
                        self.set_answers(Answers::default());
                    }
                }
            });
        });
        ui.add_space(8.0);
        let id = ui.id().with("questions");
        let mut fold = CollapsingState::load_with_default_open(ui.ctx(), id, false);
        fold.set_open(self.show_questions);
        fold.show_body_unindented(ui, |ui| {
            let cols = ((ui.available_width() + 16.0) / 266.0).floor().clamp(2.0, 4.0);
            let all: Vec<usize> = (0..QUESTIONS.len()).collect();
            self.question_cards(ui, &all, cols as usize);
            label(
                ui,
                "Skipped questions use our recommendation. Answers don't bring back anything \
                 already removed; use Restore under Safety copies for that.",
                body(13.5),
                SOFT,
            );
        });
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
            let h = PAD + text_h + 10.0 + 38.0 + 8.0 + 28.0 + PAD;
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
                    let mut new = self.answers.clone();
                    new.set(*i, c);
                    self.set_answers(new);
                }

                let e = self.effect(*i);
                let fy = sy + 46.0;
                if self.loading && self.games.is_empty() {
                    continue;
                }
                let (left, right, color) = if e.stake == 0 {
                    ("Nothing left to trim here".to_string(), String::new(), LILAC)
                } else if e.cut > 0 {
                    let cut = count_to(ui.ctx(), ui.id().with(("cut-n", *i)), e.cut);
                    (format!("Cutting {}", size(cut)), format!("of {}", size(e.stake)), PEACH)
                } else if e.wanted > 0 && e.wanted < WORTH_IT_BYTES {
                    (format!("Only {}, not worth a run", size(e.wanted)), String::new(), LILAC)
                } else {
                    ("Cutting nothing".to_string(), format!("of {}", size(e.stake)), SOFT)
                };
                let p = ui.painter();
                p.text(pos2(x, fy), Align2::LEFT_TOP, left, semi(13.0), color);
                p.text(pos2(x + tw, fy), Align2::RIGHT_TOP, right, body(13.0), SOFT);
                if e.stake > 0 {
                    let bar = Rect::from_min_size(pos2(x, fy + 21.0), vec2(tw, 7.0));
                    let share = e.cut as f32 / e.stake as f32;
                    let id = ui.id().with(("cut", *i));
                    life_bar(ui, id, bar, 0.0, share, (RAISED, LILAC, PEACH));
                }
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
        let tex = self.texture(&g.header_image);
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

        let bytes = gain(g, &self.planned(g));
        let share = bytes as f32 / g.total_bytes.max(1) as f32;
        let bar = Rect::from_min_size(pos2(x, y + 28.0), vec2(tw, 9.0));
        life_bar(ui, resp.id.with("bar"), bar, 1.0 - share, share, (HOVER, LILAC, PEACH));

        let (text, color) = if again(g, &self.answers).is_some() {
            ("Updated since last trim".to_string(), PEACH)
        } else if bytes > 0 {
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
        let head = ui.horizontal(|ui| {
            label(ui, "Safety copies", heavy(20.0), TEXT);
            ui.add_space(4.0);
            let text = format!("Using {}. Remove one once you're happy with the game.", size(total));
            label(ui, text, body(14.0), SOFT);
        });
        let r = head.response.rect;
        self.folder_gear(ui, r.with_max_x(r.right() + 24.0), r.right() + 13.0);
        ui.add_space(8.0);

        let gap = 10.0;
        let w = ui.available_width();
        let cols = ((w + gap) / (126.0 + gap)).floor().max(2.0);
        let side = (w - gap * (cols - 1.0)) / cols;
        for row in held.chunks(cols as usize) {
            ui.horizontal(|ui| {
                ui.spacing_mut().item_spacing.x = gap;
                for (g, bytes) in row {
                    ui.push_id(&g.id, |ui| self.copy_tile(ui, g, *bytes, side));
                }
            });
            ui.add_space(gap - ui.spacing().item_spacing.y);
        }

        let ids: Vec<String> =
            held.iter().filter(|(g, _)| g.has_backup).map(|(g, _)| g.id.clone()).collect();
        if ids.len() > 1 {
            ui.add_space(6.0);
            let text = "Remove all safety copies";
            if button(ui, Kind::Danger, Some(icon::TRASH), text, !self.loading).clicked() {
                self.act = Some(Act::Ask(Dialog::RemoveAllCopies(ids)));
            }
        }
    }

    fn folder_gear(&mut self, ui: &mut Ui, row: Rect, x: f32) {
        if hidden_gear(ui, row, x, "Where safety copies go").clicked() {
            self.act = Some(Act::Ask(Dialog::CopyFolder));
        }
    }

    /// The game's icon on its own main colour, with what can be done underneath.
    fn copy_tile(&mut self, ui: &mut Ui, g: &GameFull, bytes: u64, w: f32) {
        const PAD: f32 = 9.0;
        const BACK_H: f32 = 46.0;
        let (rect, resp) = ui.allocate_exact_size(vec2(w, 160.0), Sense::hover());
        if !ui.is_rect_visible(rect) {
            return;
        }
        let t = ui.ctx().animate_bool(resp.id, ui.rect_contains_pointer(rect));
        let fill = mix(SURFACE, RAISED, t * 0.35);
        ui.painter().rect_filled(rect, Rounding::same(16.0), fill);

        let back = Rect::from_min_size(rect.min, vec2(w, BACK_H));
        let top = Rounding { nw: 16.0, ne: 16.0, sw: 0.0, se: 0.0 };
        ui.painter().rect_filled(back, top, RAISED);
        if let Some(tint) = self.texture(&format!("{TINT}{}", g.icon_image)) {
            cover(ui, Some(&tint), back, top, "");
        }
        let img = Rect::from_center_size(pos2(rect.center().x, back.bottom() - 7.0), Vec2::splat(46.0));
        ui.painter().rect_filled(img.expand(3.0), Rounding::same(13.0), fill);
        let tex = self.texture(&g.icon_image);
        cover(ui, tex.as_ref(), img, Rounding::same(10.0), "");

        let (state, more) = if !installed(g) {
            ("leftover", "Left over from a game that isn't installed any more.")
        } else if copy_useless(g) {
            ("outdated", "From before a game update, so it can't restore anything.")
        } else {
            ("", "")
        };
        let mut note = size(bytes);
        if !state.is_empty() {
            note += &format!(", {state}");
        }
        let mid = rect.center().x;
        let mut job =
            egui::text::LayoutJob::simple(g.name.clone(), semi(13.0), TEXT, w - PAD * 2.0);
        job.halign = Align::Center;
        job.wrap.max_rows = 2;
        let name = ui.fonts(|f| f.layout_job(job));
        // Name and size share the space between the icon and the buttons.
        let p = ui.painter();
        let top = img.bottom() + 3.0;
        let room = rect.bottom() - PAD - 26.0 - top;
        let y = top + (room - name.size().y - 17.0) / 2.0;
        let size_y = y + name.size().y;
        p.galley(pos2(mid, y), name, TEXT);
        p.text(pos2(mid, size_y), Align2::CENTER_TOP, &note, body(12.5), SOFT);

        let ready = !self.loading;
        let row = Rect::from_min_max(
            pos2(rect.left() + PAD, rect.bottom() - PAD - 26.0),
            rect.max - Vec2::splat(PAD),
        );
        if installed(g) && !copy_useless(g) {
            let spot = row.with_max_x(row.right() - 32.0);
            if pill_button(ui, spot, Kind::Quiet, "Restore", ready)
                .on_hover_text("Put the original files back")
                .clicked()
            {
                self.act = Some(Act::Ask(Dialog::Undo(g.id.clone())));
            }
            let at = pos2(row.right() - 13.0, row.center().y);
            let text = "Remove this safety copy to free its space";
            if icon_button(ui, at, Kind::Danger, icon::TRASH, text, ready).clicked() {
                self.act = Some(Act::Ask(Dialog::RemoveCopy(g.id.clone())));
            }
        } else if g.has_backup
            && pill_button(ui, row, Kind::Danger, "Remove", ready)
                .on_hover_text("Remove this safety copy to free its space")
                .clicked()
        {
            self.act = Some(Act::Ask(Dialog::RemoveCopy(g.id.clone())));
        }
        let spoken = format!("{}, safety copy, {note}", g.name);
        resp.widget_info(|| WidgetInfo::labeled(WidgetType::Label, true, &spoken));
        let hint = if more.is_empty() { g.name.clone() } else { format!("{}\n{more}", g.name) };
        resp.on_hover_text(hint);
    }

    /// Supported games that aren't installed, each leading to its page in Steam.
    fn also_supported(&mut self, ui: &mut Ui) {
        let mut others: Vec<GameFull> =
            self.games.iter().filter(|g| !installed(g)).cloned().collect();
        if others.is_empty() {
            return;
        }
        others.sort_by(|a, b| a.name.cmp(&b.name));
        ui.add_space(28.0);
        let any = self.games.iter().any(installed);
        let title = if any { "More games FG-Slim can trim" } else { "Games FG-Slim can trim" };
        section(ui, title, "Install one in Steam and it shows up here.");
        ui.horizontal_wrapped(|ui| {
            ui.spacing_mut().item_spacing = vec2(10.0, 10.0);
            for g in &others {
                self.steam_chip(ui, g);
            }
        });
    }

    fn steam_chip(&mut self, ui: &mut Ui, g: &GameFull) {
        let name = ui.painter().layout_no_wrap(g.name.clone(), semi(14.0), TEXT);
        let (nw, nh) = (name.size().x, name.size().y);
        let (rect, resp) = ui.allocate_exact_size(vec2(nw + 98.0, 50.0), Sense::click());
        let t = ui.ctx().animate_bool(resp.id, resp.hovered());
        ui.painter()
            .rect_filled(rect, Rounding::same(14.0), mix(SURFACE, RAISED, t));
        let img = Rect::from_min_size(rect.min + Vec2::splat(9.0), Vec2::splat(32.0));
        match self.texture(&g.icon_image) {
            Some(tex) => cover(ui, Some(&tex), img, Rounding::same(8.0), ""),
            None => {
                let first = g.name.chars().next().unwrap_or(' ');
                let p = ui.painter();
                p.rect_filled(img, Rounding::same(8.0), HOVER);
                p.text(img.center(), Align2::CENTER_CENTER, first, heavy(15.0), SOFT);
            }
        }
        let p = ui.painter();
        p.galley(pos2(img.right() + 11.0, rect.center().y - nh / 2.0), name, TEXT);
        p.text(
            pos2(rect.right() - 14.0, rect.center().y),
            Align2::RIGHT_CENTER,
            icon::OPEN,
            icons(13.0),
            mix(LILAC, PEACH, t),
        );
        if resp.has_focus() {
            p.rect_stroke(rect, Rounding::same(14.0), Stroke::new(2.0_f32, TEXT));
        }
        resp.widget_info(|| WidgetInfo::labeled(WidgetType::Link, true, &g.name));
        let resp = resp.on_hover_cursor(egui::CursorIcon::PointingHand);
        if resp.on_hover_text("Show in Steam").clicked() {
            self.act = Some(Act::OpenFolder(format!("steam://store/{}", g.app_id)));
        }
    }

    // ---------- Review ----------

    fn review(&mut self, ctx: &egui::Context, blocked: bool) {
        self.top_bar(ctx, Some("Choose what to trim"), blocked);
        let games = self.reviewed();
        let chosen: Vec<_> = games
            .iter()
            .filter(|(g, _, b)| *b > 0 && !self.skipped.contains(&g.id))
            .collect();
        let free: u64 = chosen.iter().map(|(_, _, b)| b).sum();
        let list: Vec<SlimJob> = chosen
            .iter()
            .map(|(g, ids, _)| (g.id.clone(), g.name.clone(), ids.iter().cloned().collect()))
            .collect();
        self.action_bar(ctx, self.storage(free), list, blocked);

        egui::CentralPanel::default()
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                self.enter(ui);
                ScrollArea::vertical().auto_shrink(false).show(ui, |ui| {
                    page(ui, PAGE_W, |ui| {
                        ui.horizontal(|ui| {
                            let hint = "These follow your answers. Open a game to change what goes.";
                            label(ui, hint, body(14.5), SOFT);
                            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                if link(ui, "Change answers").clicked() {
                                    self.show_questions = true;
                                    self.act = Some(Act::Go(Screen::Library));
                                }
                            });
                        });
                        ui.add_space(6.0);
                        if games.is_empty() {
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
                        for (g, ids, bytes) in &games {
                            self.review_row(ui, g, ids, *bytes);
                        }
                        ui.add_space(16.0);
                    });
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

    /// One game: its total, an on/off switch, and a drop-down with every single change.
    fn review_row(&mut self, ui: &mut Ui, g: &GameFull, ids: &BTreeSet<String>, bytes: u64) {
        let on = bytes > 0 && !self.skipped.contains(&g.id);
        let open = self.expanded.contains(&g.id);
        let mut text = summary(&g.id, g.options.iter().filter(|o| ids.contains(&o.id)));
        if text.is_empty() {
            text = "Nothing picked.".to_string();
        }
        let list = offered(g);
        let picked = list.iter().filter(|o| ids.contains(&o.id)).count();
        let pill = format!("{picked} of {}", plural(list.len(), "change"));

        let fold_id = ui.id().with(("fold", &g.id));
        let mut fold = CollapsingState::load_with_default_open(ui.ctx(), fold_id, false);
        fold.set_open(open);

        // The card is drawn behind its contents once the height is known.
        let back = ui.painter().add(egui::Shape::Noop);
        let outer = ui.vertical(|ui| {
            ui.spacing_mut().item_spacing.y = 0.0;
            let w = ui.available_width();
            let img = vec2(118.0, 118.0 * COVER_RATIO);
            let tx = 16.0 + img.x + 16.0;
            let tw = w - tx - 330.0;
            let name = wrap(ui, &g.name, semi(16.0), TEXT, tw);
            let what = wrap(ui, &text, body(13.5), SOFT, tw);
            let quiet = "Removing both languages leaves fights without voices.";
            let quiet = no_voices(ids).then(|| wrap(ui, quiet, semi(13.0), PEACH, tw));
            let quiet_h = quiet.as_ref().map_or(0.0, |q| q.size().y + 3.0);
            let text_h = name.size().y + 3.0 + what.size().y + quiet_h;
            let h = text_h.max(img.y) + 28.0;
            let (rect, resp) = ui.allocate_exact_size(vec2(w, h), Sense::click());
            let tex = self.texture(&g.header_image);
            let r =
                Rect::from_min_size(pos2(rect.left() + 16.0, rect.center().y - img.y / 2.0), img);
            cover(ui, tex.as_ref(), r, Rounding::same(8.0), "");
            let ty = rect.center().y - text_h / 2.0;
            let ny = ty + name.size().y + 3.0;
            ui.painter().galley(pos2(rect.left() + tx, ty), name, TEXT);
            let qy = ny + what.size().y + 3.0;
            ui.painter().galley(pos2(rect.left() + tx, ny), what, SOFT);
            if let Some(q) = quiet {
                ui.painter().galley(pos2(rect.left() + tx, qy), q, PEACH);
            }

            // Size, drop-down button and switch, from right to left.
            let cy = rect.center().y;
            let knob = Rect::from_center_size(pos2(rect.right() - 38.0, cy), vec2(56.0, 40.0));
            let pill_r = Rect::from_center_size(pos2(rect.right() - 154.0, cy), vec2(148.0, 34.0));
            let t = ui.ctx().animate_bool(resp.id, resp.hovered());
            ui.painter()
                .rect_filled(pill_r, Rounding::same(17.0), mix(RAISED, HOVER, t));
            ui.painter().text(
                pos2(pill_r.left() + 16.0, cy),
                Align2::LEFT_CENTER,
                &pill,
                semi(13.5),
                TEXT,
            );
            chevron(ui, pos2(pill_r.right() - 19.0, cy), fold.openness(ui.ctx()));
            ui.painter().text(
                pos2(pill_r.left() - 16.0, cy),
                Align2::RIGHT_CENTER,
                size(count_to(ui.ctx(), resp.id.with("size"), bytes)),
                heavy(17.0),
                if on { PEACH } else { LILAC },
            );
            if resp.has_focus() {
                ui.painter()
                    .rect_stroke(rect, Rounding::same(16.0), Stroke::new(2.0_f32, TEXT));
            }
            let spoken = format!("{}, {pill}", g.name);
            resp.widget_info(|| {
                WidgetInfo::selected(WidgetType::CollapsingHeader, true, open, &spoken)
            });
            if resp.on_hover_cursor(egui::CursorIcon::PointingHand).clicked() {
                if open {
                    self.expanded.remove(&g.id);
                } else {
                    self.expanded.insert(g.id.clone());
                }
            }

            let can = bytes > 0;
            let sense = if can { Sense::click() } else { Sense::hover() };
            let sw = ui.interact(knob, ui.id().with(("switch", &g.id)), sense);
            paint_switch(ui, sw.id, knob.center(), on, can);
            if sw.has_focus() {
                ui.painter()
                    .rect_stroke(knob, Rounding::same(18.0), Stroke::new(2.0_f32, TEXT));
            }
            sw.widget_info(|| WidgetInfo::selected(WidgetType::Checkbox, can, on, &g.name));
            if sw.clicked() {
                if on {
                    self.skipped.insert(g.id.clone());
                } else {
                    self.skipped.remove(&g.id);
                }
            }

            fold.show_body_unindented(ui, |ui| {
                Frame::none()
                    .inner_margin(Margin { left: 16.0, right: 16.0, top: 0.0, bottom: 14.0 })
                    .show(ui, |ui| {
                        ui.spacing_mut().item_spacing = vec2(10.0, 4.0);
                        for pair in list.chunks(2) {
                            ui.columns(2, |cols| {
                                for (col, o) in cols.iter_mut().zip(pair) {
                                    self.option_row(col, g, o, RAISED);
                                }
                            });
                        }
                    });
            });
        });
        let shape = egui::Shape::rect_filled(outer.response.rect, Rounding::same(16.0), SURFACE);
        ui.painter().set(back, shape);
        ui.add_space(4.0);
    }

    /// The bar along the bottom with the result and the one main button.
    fn action_bar(
        &mut self,
        ctx: &egui::Context,
        storage: Storage,
        jobs: Vec<SlimJob>,
        blocked: bool,
    ) {
        let free = storage.free;
        egui::TopBottomPanel::bottom("footer")
            .exact_height(FOOTER_H)
            .show_separator_line(false)
            .frame(Frame::none().fill(BAR))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                page(ui, PAGE_W, |ui| {
                    ui.set_height(FOOTER_H);
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let glyph = self.loading.then_some(icon::BUSY);
                        let text = match (free, jobs.len()) {
                            _ if self.loading => "Checking".to_string(),
                            (0, _) => "Nothing selected".to_string(),
                            (_, 1) => "Trim this game".to_string(),
                            (_, n) => format!("Trim {n} games"),
                        };
                        let ready = free > 0 && !self.loading;
                        if button(ui, Kind::Primary, glyph, &text, ready).clicked() {
                            self.act = Some(if self.keep_copy {
                                Act::Slim(jobs)
                            } else {
                                Act::Ask(Dialog::SlimWithoutCopy(jobs))
                            });
                        }
                        ui.add_space(18.0);
                        ui.allocate_ui_with_layout(
                            vec2(330.0, 62.0),
                            Layout::top_down(Align::Center),
                            |ui| {
                                ui.spacing_mut().item_spacing.y = 5.0;
                                let at = usize::from(!self.keep_copy);
                                let names = ["Keep a safety copy", "Free the space now"];
                                if let Some(i) = segmented(ui, &names, at) {
                                    self.keep_copy = i == 0;
                                }
                                let hint = if self.keep_copy {
                                    "Restore any time. Remove the copy later for the space."
                                } else {
                                    "Can't be restored, only downloaded again in Steam."
                                };
                                let r = label(ui, hint, body(12.5), SOFT).rect;
                                self.folder_gear(ui, r, r.right() + 12.0);
                            },
                        );
                        ui.add_space(18.0);
                        meter(ui, &storage);
                    });
                });
            });
    }

    // ---------- One game ----------

    fn game_page(&mut self, ctx: &egui::Context, g: &GameFull, blocked: bool) {
        self.top_bar(ctx, Some(&g.name), blocked);
        let ids = self.chosen(g);
        let free = gain(g, &ids);
        let picks: Vec<String> = ids.into_iter().collect();
        if !g.options.is_empty() {
            let jobs = vec![(g.id.clone(), g.name.clone(), picks)];
            let storage = Storage {
                now: g.total_bytes,
                free,
                hint: format!("{} only", g.name),
            };
            self.action_bar(ctx, storage, jobs, blocked);
        }

        egui::CentralPanel::default()
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                self.enter(ui);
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
        let (safe, extra): (Vec<_>, Vec<_>) = offered(g).into_iter().partition(|o| o.default);
        if !safe.is_empty() {
            section(ui, "Recommended", "Not needed for fights, online play or training.");
            for o in safe {
                self.option_row(ui, g, o, SURFACE);
            }
            ui.add_space(18.0);
        }
        if !extra.is_empty() {
            section(ui, "Optional", "You may notice these are gone.");
            voices_notice(ui, &self.chosen(g));
            for o in &extra {
                self.option_row(ui, g, o, SURFACE);
            }
        }
    }

    fn option_row(&mut self, ui: &mut Ui, g: &GameFull, o: &SlimOption, fill: Color32) {
        let ids = self.chosen(g);
        let on = ids.contains(&o.id);
        let enabled = requires(&o.id).map_or(true, |r| ids.contains(r));
        let words = wording(&g.id, o);
        let w = ui.available_width();
        let tw = w - 166.0;
        let fg = if enabled { TEXT } else { LILAC };
        let a = wrap(ui, &words.title, semi(15.5), fg, tw);
        let b = wrap(ui, &words.effect, body(13.5), if enabled { SOFT } else { LILAC }, tw);
        let h = a.size().y + b.size().y + 26.0;
        let sense = if enabled { Sense::click() } else { Sense::hover() };
        let (rect, resp) = ui.allocate_exact_size(vec2(w, h), sense);
        let t = ui.ctx().animate_bool(resp.id, enabled && resp.hovered());
        ui.painter()
            .rect_filled(rect, Rounding::same(14.0), mix(fill, HOVER, t * 0.6));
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
            self.toggle(g, &o.id);
        }
        // The worker's own wording, for people who want the technical version.
        if words.title != o.label {
            resp.on_hover_text(RichText::new(format!("{}\n{}", o.label, o.description)).size(13.0));
        }
        ui.add_space(2.0);
    }

    fn game_side(&mut self, ui: &mut Ui, g: &GameFull) {
        let w = ui.available_width();
        let tex = self.texture(&g.header_image);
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
                    "Once trimmed, this game only starts with one extra launch option in Steam. \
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
                        "Using {}. It's from before a game update, so it can't restore anything now.",
                        size(g.backup_bytes)
                    )
                } else {
                    format!(
                        "Using {}. Play a few matches to verify it's to your liking, then remove it to get the space back.",
                        size(g.backup_bytes)
                    )
                };
                label(ui, text, body(13.5), SOFT);
                ui.add_space(6.0);
                ui.horizontal_wrapped(|ui| self.copy_buttons_small(ui, g));
            });
            ui.add_space(10.0);
        }
    }

    fn copy_buttons_small(&mut self, ui: &mut Ui, g: &GameFull) {
        if !copy_useless(g)
            && button(ui, Kind::Quiet, Some(icon::UNDO), "Restore", !self.loading).clicked()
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
        let Some(mut job) = self.job.take() else {
            self.screen = Screen::Library;
            return;
        };
        self.footer(ctx, blocked, |app, ui| {
            let text = if app.show_details { "Hide details" } else { "Show details" };
            if link(ui, text).clicked() {
                app.show_details = !app.show_details;
            }
            ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
                label(ui, icon::WARN, icons(17.0), PEACH);
                ui.add_space(4.0);
                let text = "Keep FG-Slim open, and don't start the game yet.";
                label(ui, text, semi(14.5), TEXT);
            });
        });
        egui::CentralPanel::default()
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                self.enter(ui);
                self.centred(ui, "working", |app, ui| app.working_body(ui, &mut job));
            });
        // Keeps the clock running between two steps.
        ctx.request_repaint_after(std::time::Duration::from_millis(250));
        self.job = Some(job);
    }

    fn working_body(&mut self, ui: &mut Ui, job: &mut Job) {
        let count = job.games.len();
        let run = &job.games[job.index];
        let title = match job.kind {
            JobKind::Slim => format!("Trimming {}", run.name),
            JobKind::Undo => format!("Restoring {}", run.name),
            JobKind::RemoveCopy => format!("Removing the copy of {}", run.name),
            JobKind::SteamSetup => "Setting up Steam".to_string(),
        };
        let now = job.began.elapsed().as_secs_f64();
        let mut sub = format!("Running for {}", clock(now));
        if count > 1 {
            sub = format!("Game {} of {count}. {sub}", job.index + 1);
        }
        if job.kind == JobKind::SteamSetup {
            sub = "Steam may close and open again. That's expected.".to_string();
        }
        let (left, frac) = (job.pace.left(now), job.pace.done(now));
        let note = match (left, job.kind) {
            (Some(s), JobKind::Slim | JobKind::Undo) => left_text(s),
            (None, JobKind::Slim) => "Working out the time left".to_string(),
            _ => String::new(),
        };
        let detail = self.show_details.then(|| job.detail.clone());

        self.stage(ui, &[run.id.clone()], |_, ui, area| {
            let t = wrap(ui, &title, heavy(30.0), TEXT, area.width());
            let extra = if detail.is_some() { 22.0 } else { 0.0 };
            let h = t.size().y + 26.0 + 26.0 + 22.0 + 30.0 + extra;
            let mut y = area.center().y - h / 2.0;
            let x = area.left();
            let th = t.size().y;
            ui.painter().galley(pos2(x, y), t, TEXT);
            y += th + 4.0;
            ui.painter().text(pos2(x, y), Align2::LEFT_TOP, &sub, body(15.0), SOFT);
            y += 48.0;
            let bar = Rect::from_min_size(pos2(x, y), vec2(area.width(), 22.0));
            let resp = ui.interact(bar, ui.id().with("progress"), Sense::hover());
            // Without any steps or time to go by, a block slides back and forth.
            let known = left.is_some() || frac > 0.01;
            if known {
                life_bar(ui, resp.id, bar, 0.0, frac, (RAISED, LILAC, PEACH));
                let at = pos2(bar.right(), bar.bottom() + 9.0);
                let text = format!("{:.0}%", frac * 100.0);
                ui.painter().text(at, Align2::RIGHT_TOP, text, semi(16.0), PEACH);
            } else {
                let t = ui.input(|i| i.time) as f32;
                sweep(ui, bar, ((t * 1.6).sin() * 0.5 + 0.5) * 0.75);
                ui.ctx().request_repaint();
            }
            let at = pos2(x, bar.bottom() + 9.0);
            ui.painter().text(at, Align2::LEFT_TOP, &note, semi(16.0), TEXT);
            if let Some(d) = detail {
                let g = line(ui, &d, body(13.0), SOFT, area.width());
                ui.painter().galley(at + vec2(0.0, 27.0), g, SOFT);
            }
            resp.widget_info(|| {
                let text = format!("{:.0}%. {note}", frac * 100.0);
                WidgetInfo::labeled(WidgetType::ProgressIndicator, true, text)
            });
        });

        if count > 1 {
            ui.add_space(20.0);
            section(ui, "In this run", "");
            for (i, r) in job.games.iter().enumerate() {
                let (text, color) = match &r.result {
                    Some(res) => result_text(job.kind, res),
                    None if i == job.index => ("Working on it".to_string(), PEACH),
                    None => ("Waiting".to_string(), SOFT),
                };
                self.run_row(ui, &r.id, &r.name, &text, color);
            }
        }

        // Shows what is happening to the current game, in the words used when picking it.
        let Some(g) = self.game(&run.id).cloned() else { return };
        let picked: Vec<_> = g.options.iter().filter(|o| run.picked.contains(&o.id)).collect();
        if !picked.is_empty() {
            ui.add_space(20.0);
            section(ui, "What's being cut", "");
            for pair in picked.chunks(2) {
                ui.columns(2, |cols| {
                    for (col, o) in cols.iter_mut().zip(pair) {
                        let w = col.available_width();
                        let (r, _) = col.allocate_exact_size(vec2(w, 44.0), Sense::hover());
                        let mid = r.center().y;
                        let title = wording(&g.id, o).title;
                        let g = line(col, &title, semi(14.5), TEXT, w - 120.0);
                        let p = col.painter();
                        p.rect_filled(r, Rounding::same(12.0), SURFACE);
                        p.galley(pos2(r.left() + 16.0, mid - g.size().y / 2.0), g, TEXT);
                        let at = pos2(r.right() - 16.0, mid);
                        let text = size(o.size_bytes);
                        p.text(at, Align2::RIGHT_CENTER, text, semi(14.0), PEACH);
                    }
                });
            }
        }
    }

    /// The bar along the bottom of a page, filled from the right.
    fn footer(
        &mut self,
        ctx: &egui::Context,
        blocked: bool,
        add: impl FnOnce(&mut Self, &mut Ui),
    ) {
        egui::TopBottomPanel::bottom("footer")
            .exact_height(FOOTER_H)
            .show_separator_line(false)
            .frame(Frame::none().fill(BAR))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                page(ui, NARROW_W, |ui| {
                    ui.set_height(FOOTER_H);
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| add(self, ui));
                });
            });
    }

    /// A scrolling page that sits in the middle while it is shorter than the window.
    fn centred(&mut self, ui: &mut Ui, name: &str, add: impl FnOnce(&mut Self, &mut Ui)) {
        let id = egui::Id::new(("height", name));
        let room = ui.available_height();
        let last: f32 = ui.ctx().data(|d| d.get_temp(id)).unwrap_or(room);
        ScrollArea::vertical().auto_shrink(false).show(ui, |ui| {
            page(ui, NARROW_W, |ui| {
                ui.add_space(((room - last) * 0.45).max(24.0));
                let h = ui.scope(|ui| add(self, ui)).response.rect.height();
                ui.add_space(24.0);
                if (h - last).abs() > 0.5 {
                    ui.ctx().data_mut(|d| d.insert_temp(id, h));
                    ui.ctx().request_repaint();
                }
            });
        });
    }

    /// The large card both of these pages start with: box art, and room for text beside it.
    fn stage(
        &mut self,
        ui: &mut Ui,
        ids: &[String],
        add: impl FnOnce(&mut Self, &mut Ui, Rect),
    ) {
        const ART: Vec2 = vec2(144.0, 216.0);
        const FAN: f32 = 40.0;
        let (rect, _) =
            ui.allocate_exact_size(vec2(ui.available_width(), ART.y + 56.0), Sense::hover());
        ui.painter().rect_filled(rect, Rounding::same(24.0), BAR);
        let paths: Vec<String> = ids
            .iter()
            .take(3)
            .filter_map(|id| self.game(id))
            .map(|g| g.cover_image.clone())
            .collect();
        let n = paths.len().max(1);
        // Several games lie on top of each other like a hand of cards, the first in front.
        for (i, path) in paths.iter().enumerate().rev() {
            let shrink = i as f32 * 12.0;
            let min = rect.min + vec2(28.0 + FAN * i as f32, 28.0);
            let r = Rect::from_min_size(min, ART).shrink2(vec2(0.0, shrink));
            let tex = self.texture(path);
            ui.painter().rect_filled(r.expand(3.0), Rounding::same(13.0), BAR);
            cover(ui, tex.as_ref(), r, Rounding::same(10.0), "");
            if i > 0 {
                let shade = Color32::from_black_alpha(55 * i as u8);
                ui.painter().rect_filled(r, Rounding::same(10.0), shade);
            }
        }
        let left = rect.left() + 28.0 + ART.x + FAN * (n - 1) as f32 + 32.0;
        let area = Rect::from_min_max(pos2(left, rect.top() + 20.0), rect.max - vec2(34.0, 20.0));
        add(self, ui, area);
    }

    /// One game of a run, with how it went on the right.
    fn run_row(&mut self, ui: &mut Ui, id: &str, name: &str, text: &str, color: Color32) {
        let w = ui.available_width();
        let (r, resp) = ui.allocate_exact_size(vec2(w, 48.0), Sense::hover());
        ui.painter().rect_filled(r, Rounding::same(12.0), SURFACE);
        let img = Rect::from_center_size(pos2(r.left() + 28.0, r.center().y), Vec2::splat(30.0));
        let path = self.game(id).map(|g| g.icon_image.clone()).unwrap_or_default();
        let tex = self.texture(&path);
        cover(ui, tex.as_ref(), img, Rounding::same(7.0), "");
        let g = line(ui, name, semi(15.0), TEXT, w - 290.0);
        let p = ui.painter();
        p.galley(pos2(r.left() + 56.0, r.center().y - g.size().y / 2.0), g, TEXT);
        let at = pos2(r.right() - 18.0, r.center().y);
        p.text(at, Align2::RIGHT_CENTER, text, semi(14.5), color);
        resp.widget_info(|| {
            WidgetInfo::labeled(WidgetType::Label, true, format!("{name}, {text}"))
        });
    }

    // ---------- Done ----------

    fn done(&mut self, ctx: &egui::Context, blocked: bool) {
        let Some(out) = self.outcome.take() else {
            self.screen = Screen::Library;
            return;
        };
        self.footer(ctx, blocked, |app, ui| {
            if button(ui, Kind::Primary, None, "Back to my games", true).clicked() {
                app.act = Some(Act::Go(Screen::Library));
            }
            ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
                let text = if app.loading {
                    "Updating your library in the background."
                } else {
                    "Your library is up to date."
                };
                label(ui, text, body(14.0), SOFT);
            });
        });
        egui::CentralPanel::default()
            .frame(Frame::none().fill(GROUND))
            .show(ctx, |ui| {
                if blocked {
                    ui.disable();
                }
                self.enter(ui);
                self.centred(ui, "done", |app, ui| app.done_body(ui, &out));
            });
        self.outcome = Some(out);
    }

    fn done_body(&mut self, ui: &mut Ui, out: &Outcome) {
        let count = out.games.len();
        let failed = out.failed();
        let good = count - failed;
        let (freed, held) = (out.freed(), out.held());
        let first = out.games.first().map(|g| g.name.clone()).unwrap_or_default();

        let title = match out.kind {
            JobKind::Slim if good == 0 => "Trimming didn't finish".to_string(),
            JobKind::Undo if good == 0 => "Couldn't restore this".to_string(),
            JobKind::RemoveCopy if good == 0 => "Couldn't remove the copy".to_string(),
            JobKind::SteamSetup if good == 0 => "Steam wasn't changed".to_string(),
            JobKind::Slim if failed > 0 => format!("{good} of {count} games trimmed"),
            JobKind::Slim if count > 1 => format!("{count} games trimmed"),
            JobKind::Slim => format!("{first} is trimmed"),
            JobKind::RemoveCopy if freed >= 1_000_000 => format!("You freed {}", size(freed)),
            JobKind::RemoveCopy => "Safety copy removed".to_string(),
            JobKind::Undo => "Back to how it was".to_string(),
            JobKind::SteamSetup => "Steam is ready".to_string(),
        };
        let detail = match out.kind {
            JobKind::SteamSetup if good == 0 => "Close Steam yourself, then try again.".to_string(),
            _ if good == 0 => "Close the game if it's running, check that the drive has free \
                               space, then try again."
                .to_string(),
            JobKind::Slim | JobKind::RemoveCopy if failed > 0 => {
                "Close any game that didn't finish if it's running, then try it again.".to_string()
            }
            JobKind::Slim if held >= 1_000_000 => {
                format!("The cut files, {} in all, are in your safety copies.", size(held))
            }
            JobKind::Slim => format!("You freed {}.", size(freed)),
            JobKind::Undo => format!("{first} has its original files again."),
            JobKind::RemoveCopy => {
                "If you ever want the original files, Steam can download them again.".to_string()
            }
            JobKind::SteamSetup => format!("{first} will now start with the right setting."),
        };
        let (before, after) = (out.before(), out.after());
        let bar = out.kind == JobKind::Slim && good > 0 && before > after;

        let ids: Vec<String> = out.games.iter().map(|g| g.id.clone()).collect();
        self.stage(ui, &ids, |_, ui, area| {
            let pop = appear(ui.ctx(), egui::Id::new("result-badge"), 0.35);
            let (color, glyph) =
                if failed > 0 { (ROSE, icon::WARN) } else { (MINT, icon::CHECK) };
            let tw = area.width() - 72.0;
            let t = wrap(ui, &title, heavy(30.0), TEXT, tw);
            let d = wrap(ui, &detail, body(15.5), SOFT, tw);
            let (th, dh) = (t.size().y, d.size().y);
            let h = th + 4.0 + dh + if bar { 82.0 } else { 0.0 };
            let (x, mut y) = (area.left(), area.center().y - h / 2.0);
            let badge = pos2(area.right() - 26.0, y + 26.0);
            let p = ui.painter();
            p.circle_filled(badge, 16.0 + 10.0 * pop, color);
            p.text(badge, Align2::CENTER_CENTER, glyph, icons(23.0), INK);
            p.galley(pos2(x, y), t, TEXT);
            y += th + 4.0;
            p.galley(pos2(x, y), d, SOFT);
            y += dh + 24.0;
            if bar {
                // Shrinks from full to the new size as the page opens.
                let grow = appear(ui.ctx(), egui::Id::new("result-bar"), 0.9);
                let share = (1.0 - after as f32 / before as f32) * grow;
                let r = Rect::from_min_size(pos2(x, y), vec2(area.width(), 22.0));
                let id = ui.id().with("result-bar");
                life_bar(ui, id, r, 1.0 - share, 0.0, (RAISED, LILAC, PEACH));
                let y = r.bottom() + 9.0;
                let (now, was) = (format!("{} now", size(after)), format!("{} before", size(before)));
                let p = ui.painter();
                p.text(pos2(x, y), Align2::LEFT_TOP, now, semi(16.0), MINT);
                p.text(pos2(r.right(), y), Align2::RIGHT_TOP, was, semi(16.0), SOFT);
            }
        });

        // Nothing is gone for good yet, which is easy to miss.
        if out.kind == JobKind::Slim && held >= 1_000_000 {
            ui.add_space(12.0);
            let start = (count == 1)
                .then(|| self.game(&ids[0]))
                .flatten()
                .filter(|g| !needs_steam_setup(g))
                .map(|g| g.app_id.clone());
            panel(ui, SURFACE, |ui| {
                label(ui, "One thing left: the old files are still on your drive", semi(17.0), PEACH);
                let text = format!(
                    "They're kept in case something isn't right. Once you've seen that {} fine, \
                     come back and remove the {} under Safety copies. That's when you get the {} back.",
                    if good == 1 { "the game runs" } else { "the games run" },
                    if good == 1 { "copy" } else { "copies" },
                    size(held),
                );
                label(ui, text, body(14.5), SOFT);
                if let Some(app_id) = start {
                    ui.add_space(6.0);
                    if button(ui, Kind::Quiet, None, "Start the game", true).clicked() {
                        self.act = Some(Act::OpenFolder(format!("steam://rungameid/{app_id}")));
                    }
                }
            });
        }

        // Trimmed games that won't start until Steam knows about the extra setting.
        for r in &out.games {
            let Some(g) = self.game(&r.id).cloned() else { continue };
            if out.kind == JobKind::Slim && r.error.is_none() && needs_steam_setup(&g) {
                ui.add_space(6.0);
                panel(ui, SURFACE, |ui| {
                    ui.horizontal(|ui| {
                        ui.vertical(|ui| {
                            ui.set_width(ui.available_width() - 130.0);
                            let title = format!("One more step for {}", g.name);
                            label(ui, title, semi(16.0), PEACH);
                            let text = "It needs a Steam setting before it will start.";
                            label(ui, text, body(14.0), SOFT);
                        });
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            let glyph = self.loading.then_some(icon::BUSY);
                            if button(ui, Kind::Quiet, glyph, "Set it up", !self.loading).clicked() {
                                self.act = Some(Act::Ask(Dialog::SteamSetup(g.id.clone())));
                            }
                        });
                    });
                });
            }
        }

        if count > 1 {
            ui.add_space(14.0);
            for g in &out.games {
                let (text, color) = result_text(out.kind, g);
                self.run_row(ui, &g.id, &g.name, &text, color);
            }
        }
        if failed > 0 {
            ui.add_space(6.0);
            let text = if self.show_details { "Hide details" } else { "Show what went wrong" };
            if link(ui, text).clicked() {
                self.show_details = !self.show_details;
            }
            if self.show_details {
                for g in &out.games {
                    if let Some(e) = &g.error {
                        label(ui, format!("{}: {e}", g.name), body(13.5), SOFT);
                    }
                }
            }
        }
    }

    // ---------- Questions ----------

    fn dialogs(&mut self, ctx: &egui::Context) {
        let Some(d) = self.dialog.clone() else { return };
        if matches!(d, Dialog::CopyFolder) {
            return self.copy_folder_dialog(ctx);
        }
        let name = |id: &str| self.game(id).map(|g| g.name.clone()).unwrap_or_default();
        let bytes = |id: &str| self.game(id).map_or(0, |g| g.backup_bytes);
        let (title, text, yes, no, act, danger) = match d {
            Dialog::SlimWithoutCopy(jobs) => (
                "Trim without a safety copy?".to_string(),
                "The files are deleted right away. If you want them back later, Steam has to \
                 download them again. Close the game first if it's running."
                    .to_string(),
                "Trim now",
                "Cancel",
                Act::Slim(jobs),
                false,
            ),
            Dialog::Undo(id) => (
                format!("Restore {}?", name(&id)),
                format!(
                    "This puts the original files back and the game grows again, using the {} \
                     safety copy. Close the game first if it's running.",
                    size(bytes(&id))
                ),
                "Restore",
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
                    "You get {} back. After this, the only way to get the removed files of {} \
                     back is to have Steam download them again.",
                    size(bytes(&id)),
                    name(&id)
                ),
                "Remove copy",
                "Keep it",
                Act::RemoveCopy(id),
                true,
            ),
            Dialog::RemoveAllCopies(ids) => (
                format!("Remove all {} safety copies?", ids.len()),
                format!(
                    "You get {} back. This can't be reversed: after this, the only way to \
                     get the removed files back is to have Steam download them again.",
                    size(ids.iter().map(|id| bytes(id)).sum())
                ),
                "Remove all",
                "Keep them",
                Act::RemoveAllCopies(ids),
                true,
            ),
            Dialog::CopyFolder => return,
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

        self.dialog_card(ctx, &title, &text, 72.0, |app, ui, _| {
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
                app.dialog = None;
                app.act = Some(act);
            } else if no_clicked {
                app.act = Some(Act::CloseDialog);
            }
        });
    }

    /// Where new safety copies go. Reached through a gear that only shows on hover.
    fn copy_folder_dialog(&mut self, ctx: &egui::Context) {
        let text = "New safety copies are saved here. Copies you already have stay where they \
                    are, and still work. On another drive, trimming and restoring take longer.";
        let custom = !self.copy_folder.is_empty();
        let place = if custom {
            self.copy_folder.clone()
        } else {
            "Inside each game's folder (default)".to_string()
        };
        let error = self.copy_folder_error.clone();
        let extra = 72.0 + 56.0 + if error.is_some() { 26.0 } else { 0.0 };
        self.dialog_card(ctx, "Where safety copies go", text, extra, |app, ui, rest| {
            let r = Rect::from_min_size(rest.min, vec2(rest.width(), 42.0));
            ui.painter().rect_filled(r, Rounding::same(12.0), BAR);
            let g = line(ui, &place, semi(14.0), TEXT, r.width() - 32.0);
            let at = pos2(r.left() + 16.0, r.center().y - g.size().y / 2.0);
            ui.painter().galley(at, g, TEXT);
            if let Some(e) = error {
                let g = line(ui, &e, semi(13.0), ROSE, r.width());
                ui.painter().galley(pos2(r.left(), r.bottom() + 8.0), g, ROSE);
            }
            let ready = !app.copy_folder_busy;
            if button(ui, Kind::Primary, None, "Done", ready).clicked() {
                app.act = Some(Act::CloseDialog);
            }
            if button(ui, Kind::Quiet, None, "Choose folder", ready).clicked() {
                app.act = Some(Act::SetCopyFolder(true));
            }
            if custom && button(ui, Kind::Quiet, None, "Use default", ready).clicked() {
                app.act = Some(Act::SetCopyFolder(false));
            }
        });
    }

    /// The card every dialog is drawn on. `add` gets the row for the buttons, right to left,
    /// and the free space below the text, which is `extra` high with that row in it.
    fn dialog_card(
        &mut self,
        ctx: &egui::Context,
        title: &str,
        text: &str,
        extra: f32,
        add: impl FnOnce(&mut Self, &mut Ui, Rect),
    ) {
        let screen = ctx.screen_rect();
        let shown = appear(ctx, egui::Id::new("dialog-in"), 0.16);
        egui::Area::new("dialog".into())
            .order(egui::Order::Foreground)
            .fixed_pos(screen.min)
            .show(ctx, |ui| {
                let outside = ui.allocate_rect(screen, Sense::click());
                ui.set_opacity(shown);
                ui.painter()
                    .rect_filled(screen, 0.0, Color32::from_black_alpha(165));
                let w = 480.0;
                let t = wrap(ui, title, heavy(23.0), TEXT, w - 60.0);
                let b = wrap(ui, text, body(15.5), SOFT, w - 60.0);
                let h = t.size().y + b.size().y + 30.0 + 10.0 + extra + 28.0;
                let middle = screen.center() + vec2(0.0, 14.0 * (1.0 - shown));
                let card = Rect::from_center_size(middle, vec2(w, h));
                ui.interact(card, ui.id().with("card"), Sense::click());
                ui.painter().rect_filled(card, Rounding::same(22.0), SURFACE);
                ui.painter()
                    .rect_stroke(card, Rounding::same(22.0), Stroke::new(1.0_f32, LINE));
                let at = card.min + vec2(30.0, 30.0);
                let below = at + vec2(0.0, t.size().y + 10.0);
                let rest = Rect::from_min_max(
                    below + vec2(0.0, b.size().y + 16.0),
                    card.max - vec2(30.0, 28.0),
                );
                ui.painter().galley(at, t, TEXT);
                ui.painter().galley(below, b, SOFT);
                let row = Rect::from_min_max(pos2(rest.left(), rest.bottom() - 48.0), rest.max);
                ui.allocate_new_ui(UiBuilder::new().max_rect(row), |ui| {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        add(self, ui, rest);
                    });
                });
                let busy = self.copy_folder_busy;
                if !busy && (outside.clicked() || ui.input(|i| i.key_pressed(egui::Key::Escape))) {
                    self.act = Some(Act::CloseDialog);
                }
            });
    }
}

fn result_text(kind: JobKind, r: &GameResult) -> (String, Color32) {
    let text = match kind {
        _ if r.error.is_some() => return ("Didn't finish".to_string(), ROSE),
        JobKind::RemoveCopy => {
            format!("{} freed", size(r.before.copy.saturating_sub(r.after.copy)))
        }
        _ => format!("{} to {}", size(r.before.game), size(r.after.game)),
    };
    (text, MINT)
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

/// The changes that can be switched for a game. One that needs a partner is pointless
/// when that partner is gone.
fn offered(g: &GameFull) -> Vec<&SlimOption> {
    let has = |id: &str| g.options.iter().any(|o| o.id == id);
    g.options
        .iter()
        .filter(|o| requires(&o.id).map_or(true, has))
        .collect()
}

fn no_voices(ids: &BTreeSet<String>) -> bool {
    ids.iter().any(|i| is_eng_voice(i)) && ids.iter().any(|i| is_jpn_voice(i))
}

fn voices_notice(ui: &mut Ui, ids: &BTreeSet<String>) {
    if no_voices(ids) {
        notice(ui, "Removing both languages leaves fights without character voices.");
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

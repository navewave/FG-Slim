//! What is on screen while games are being trimmed or restored, and after that.

use crate::friendly::{mid_sentence, ongoing, plural, size};
use crate::games::big_meter;
use crate::job::{merged, State};
use crate::nav::{zone, Zone};
use crate::pace::{clock, left_text};
use crate::restore::result_row;
use crate::shell::*;
use crate::theme::*;
use crate::widgets::*;
use crate::*;
use eframe::egui::{pos2, vec2, Align2, Rect, Rounding, Sense, Stroke, Ui, WidgetInfo, WidgetType};
use std::time::Duration;

fn thousands(n: u64) -> String {
    let digits = n.to_string();
    let mut out = String::new();
    for (i, c) in digits.chars().enumerate() {
        if i > 0 && (digits.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(c);
    }
    out
}

/// A few numbers next to each other.
fn facts(ui: &mut Ui, list: &[(&str, String)]) {
    ui.add_space(sz(22.0, 14.0));
    let h = sz(74.0, 72.0);
    let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), h), Sense::hover());
    ui.painter().rect_filled(r.with_max_y(r.top() + 1.0), 0.0, LINE);
    ui.painter().rect_filled(r.with_min_y(r.bottom() - 1.0), 0.0, LINE);
    let each = r.width() / list.len() as f32;
    for (i, (name, value)) in list.iter().enumerate() {
        let at = pos2(r.left() + each * i as f32, r.center().y);
        put(ui, at - vec2(0.0, 13.0), Align2::LEFT_CENTER, name, body(sz(16.0, 18.0)), SOFT);
        put(ui, at + vec2(0.0, 12.0), Align2::LEFT_CENTER, value, semi(sz(20.0, 22.0)), TEXT);
    }
}

/// What is being done at this moment, and the file it is about.
fn right_now(ui: &mut Ui, steps: &[(String, u64, State)], file: &str) {
    let at_it = steps.iter().filter(|s| matches!(s.2, State::Now(_)));
    let names: Vec<String> = at_it.map(|s| ongoing(&s.0)).collect();
    let mut text = names.join(", ");
    if let Some((first, rest)) = names.split_first() {
        // The next ones go on in the same sentence.
        text = std::iter::once(first.clone()).chain(rest.iter().map(|r| mid_sentence(r))).collect::<Vec<_>>().join(", ");
    }
    ui.add_space(sz(16.0, 10.0));
    let h = sz(68.0, 70.0);
    let (r, resp) = ui.allocate_exact_size(vec2(ui.available_width(), h), Sense::hover());
    ui.painter().rect_filled(r, Rounding::same(R), PANEL);
    spinner(ui, pos2(r.left() + 32.0, r.center().y), 11.0);
    let x = r.left() + 62.0;
    let (y, w) = (r.center().y, r.right() - 20.0 - x);
    let font = semi(sz(17.0, 19.0));
    let g = line(ui, &text, font.clone(), TEXT, w);
    let one = file.is_empty();
    put_galley(ui, pos2(x, if one { y } else { y - 12.0 }), g, font);
    let font = body(sz(15.0, 17.0));
    let g = line(ui, file, font.clone(), SOFT, w);
    put_galley(ui, pos2(x, y + 13.0), g, font);
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Label, true, format!("Right now: {text}. {file}")));
}

fn step_row(ui: &mut Ui, name: &str, bytes: u64, state: State) {
    let (r, resp) = ui.allocate_exact_size(vec2(ui.available_width(), sz(40.0, 42.0)), Sense::hover());
    if !ui.is_rect_visible(r) {
        return;
    }
    ui.painter().rect_filled(r.with_max_y(r.top() + 1.0), 0.0, LINE);
    let dot = pos2(r.left() + 10.0, r.center().y);
    let font = body(sz(16.0, 18.0));
    let (font, color, status, bright) = match state {
        State::Done => {
            tick(ui, dot, 10.0);
            (font, TEXT, "Done".to_string(), SOFT)
        }
        State::Now(part) => {
            radio(ui, dot, 9.5, true);
            let text = part.map_or("Working".to_string(), |p| format!("{:.0}%", (p * 100.0).floor()));
            (semi(sz(16.0, 18.0)), TEXT, text, FREED)
        }
        State::Waiting => {
            ui.painter().circle_stroke(dot, 9.0, Stroke::new(2.0_f32, HOVER));
            (font, SOFT, "Waiting".to_string(), SOFT)
        }
    };
    let (y, x) = (r.center().y, r.left() + 34.0);
    if bytes > 0 {
        put(ui, r.right_center(), Align2::RIGHT_CENTER, &size(bytes), semi(sz(16.0, 18.0)), color);
    }
    let end = r.right() - 98.0;
    let status_font = if matches!(state, State::Now(_)) { font.clone() } else { body(sz(16.0, 18.0)) };
    put(ui, pos2(end, y), Align2::RIGHT_CENTER, &status, status_font, bright);
    let room = end - 84.0 - x;
    let g = line(ui, name, font.clone(), color, room);
    put_galley(ui, pos2(x, y), g, font);
    resp.widget_info(|| WidgetInfo::labeled(WidgetType::Label, true, format!("{name}, {status}")));
}

impl FgSlimApp {
    pub fn running(&mut self, ctx: &egui::Context) {
        zone(Zone::Main);
        let Some(mut job) = self.job.take() else { return };
        let now = job.now();
        let left = job.pace.left(now);
        let (i, count) = (job.index, job.games.len());
        let many = count > 1;
        let trim = job.kind == JobKind::Slim;

        self.footer(ctx, |_, ui, r| {
            if many {
                let w = sz(364.0, 352.0);
                let font = sz(16.0, 18.0);
                let y = r.center().y;
                put(ui, pos2(r.left(), y - 11.0), Align2::LEFT_CENTER, &format!("All {count} games"), bold(font), TEXT);
                let text = left.map_or("Working out the time".to_string(), |l| left_text(l.1));
                put(ui, pos2(r.left() + w, y - 11.0), Align2::RIGHT_CENTER, &text, body(font), SOFT);
                let bar = Rect::from_min_size(pos2(r.left(), y + 5.0), vec2(w, 14.0));
                progress(ui, bar, job.all_done(), BLUE);
            }
            let (a, b) = (
                "Keep FG-Slim open",
                if many { "Don't start these games until it's done." } else { "Don't start the game until it's done." },
            );
            let font = body(sz(16.0, 18.0));
            let w = ui.painter().layout_no_wrap(b.to_owned(), font.clone(), SOFT).size().x;
            let (x, y) = (r.right() - w, r.center().y);
            icon(ui, pos2(x - 26.0, y), 24.0, Icon::Warn, WARN);
            put(ui, pos2(x, y - 11.0), Align2::LEFT_CENTER, a, semi(sz(16.0, 18.0)), TEXT);
            put(ui, pos2(x, y + 11.0), Align2::LEFT_CENTER, b, font, SOFT);
        });

        if many {
            self.side(ctx, "run", |app, ui| {
                let mut headings = Headings::new();
                headings.add(ui, &format!("In this run, {i} of {count} done"), "");
                for (k, run) in job.games.iter().enumerate() {
                    let art = app.games.iter().find(|g| g.id == run.id).map(|g| g.header_image.clone()).unwrap_or_default();
                    let text;
                    let under = match &run.result {
                        Some(r) if r.error.is_some() => Under::Text("Didn't finish", WARN),
                        Some(r) => {
                            text = if job.keep_copy && trim { format!("{} set aside", size(r.held())) } else { format!("{} freed", size(r.freed())) };
                            Under::Text(&text, FREED)
                        }
                        None if k == i => Under::Progress(job.done()),
                        None => {
                            text = format!("Waiting, {} to go", size(run.bytes));
                            Under::Text(&text, SOFT)
                        }
                    };
                    let item = Item { on: k == i, live: false, faded: false, tag: "", under };
                    app.game_row(ui, &run.id, &run.name, &art, item);
                    if k == i && app.fresh {
                        ui.scroll_to_cursor(None);
                    }
                }
                headings.paint(ui);
            });
        }

        self.pane(ctx, DETAIL_W, !many, |app, ui| {
            let run = &job.games[i];
            let art = app.games.iter().find(|g| g.id == run.id).map(|g| g.header_image.clone()).unwrap_or_default();
            let picture = Some(app.texture(&art));
            let title = format!("{} {}", if trim { "Trimming" } else { "Restoring" }, run.name);
            let mut text = if many { format!("Game {} of {count}. ", i + 1) } else { String::new() };
            text += &if trim {
                let now = run.before.game;
                format!("{} now, about {} when it's done.", size(now), size(now.saturating_sub(run.bytes)))
            } else {
                format!("Putting {} of original files back from the safety copy.", size(run.bytes))
            };
            head(ui, Head { picture, title: &title, text: &text, meter: None }, None);

            let done = job.done();
            let (r, resp) = ui.allocate_exact_size(vec2(ui.available_width(), 18.0), Sense::hover());
            progress(ui, r, done, BLUE);
            let percent = format!("{:.0}%", (done * 100.0).floor());
            resp.widget_info(|| WidgetInfo::labeled(WidgetType::ProgressIndicator, true, &percent));
            let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 34.0), Sense::hover());
            let font = semi(sz(17.0, 19.0));
            let text = match left {
                Some((game, _)) => format!("{}{}", left_text(game), if many { " for this game" } else { "" }),
                None => "Working out the time".to_string(),
            };
            let y = r.center().y + 2.0;
            put(ui, pos2(r.left(), y), Align2::LEFT_CENTER, &text, font.clone(), TEXT);
            put(ui, pos2(r.right(), y), Align2::RIGHT_CENTER, &percent, font, TEXT);

            let so_far = match (job.kind, job.keep_copy) {
                (JobKind::Undo, _) => "Put back so far",
                (_, true) => "Set aside so far",
                _ => "Freed so far",
            };
            let steps = job.shown_steps();
            let at = steps.iter().filter(|s| s.2 == State::Done).count();
            let files = if trim && job.at.total >= 10 {
                ("Files in this step", format!("{} of {}", thousands(job.at.current.min(job.at.total)), thousands(job.at.total)))
            } else {
                ("Step", format!("{} of {}", (at + 1).min(steps.len()), steps.len()))
            };
            // Restores put the amount in front, which is shown below already.
            let file = job.at.message.split_once("Now: ").map_or(job.at.message.as_str(), |d| d.1);
            right_now(ui, &steps, file);
            facts(ui, &[("Running for", clock(now)), files, (so_far, size(job.so_far()))]);

            heading(ui, "Steps", if trim && job.keep_copy { "The original files are saved in the safety copy along the way." } else { "" });
            for (name, bytes, state) in steps {
                step_row(ui, &name, bytes, state);
            }
            rule(ui);
        });
        // Keeps the clock running between two steps.
        ctx.request_repaint_after(Duration::from_secs(1));
        self.job = Some(job);
    }

    // ---------- After a run ----------

    pub fn finished(&mut self, ctx: &egui::Context, view: &View) {
        zone(Zone::Main);
        let Some(out) = self.outcome.take() else { return };
        let mut leave = None;
        self.footer(ctx, |_, ui, r| {
            let b = primary("Back to my games").large();
            let s = b.size(ui);
            let at = Rect::from_min_size(pos2(r.right() - s.x, r.center().y - s.y / 2.0), s);
            if b.at(ui, at) {
                leave = Some(Page::Games);
            }
            if out.kind == JobKind::Slim {
                let b = plain("Open Restore").large();
                let s = b.size(ui);
                let at = Rect::from_min_size(pos2(at.left() - 10.0 - s.x, r.center().y - s.y / 2.0), s);
                if b.at(ui, at) {
                    leave = Some(Page::Restore);
                }
            }
        });
        self.pane(ctx, DETAIL_W, true, |app, ui| app.result(ui, view, &out));
        match leave {
            Some(page) => {
                self.restore_sel = None;
                self.open_page(page);
            }
            None => {}
        }
        self.outcome = Some(out);
    }

    fn result(&mut self, ui: &mut Ui, view: &View, out: &Outcome) {
        let (count, failed) = (out.games.len(), out.failed());
        let good = count - failed;
        let (freed, held) = (out.freed(), out.held());
        let first = out.games.first().map(|g| g.name.as_str()).unwrap_or_default();
        let trim = out.kind == JobKind::Slim;
        let title = match (trim, good) {
            (true, 0) => "Trimming didn't finish".to_string(),
            (false, 0) => format!("Couldn't restore {first}"),
            (true, _) if failed > 0 => format!("{good} of {count} games trimmed"),
            (true, _) if count > 1 => format!("{count} games trimmed"),
            (true, _) => format!("{first} is trimmed"),
            _ => format!("{first} is back to how it was"),
        };
        let took = match (out.secs / 60.0).round() as usize {
            0 => "It took less than a minute.".to_string(),
            m => format!("It took {}.", plural(m, "minute")),
        };
        let detail = if good == 0 {
            "Close the game if it's running, check that the drive has free space, then try again.".to_string()
        } else if !trim {
            format!("All of its original files are in place again. {took}")
        } else if out.keep_copy && held >= 1_000_000 {
            format!("{} is set aside in safety copies. {took}", size(held))
        } else {
            format!("You freed {}. {took}", size(freed))
        };

        if !trim || good == 0 {
            // Little else to show, so not all the way at the top.
            ui.add_space(ui.ctx().screen_rect().height() * 0.2);
        }
        let w = ui.available_width();
        let a = wrap(ui, &title, semi(sz(28.0, 30.0)), TEXT, w - 64.0);
        let b = wrap(ui, &detail, body(sz(16.0, 18.0)), SOFT, w - 64.0);
        let (ah, bh) = (a.size().y, b.size().y);
        let (r, _) = ui.allocate_exact_size(vec2(w, (ah + bh + 3.0).max(62.0)), Sense::hover());
        let badge = pos2(r.left() + 22.0, r.center().y);
        if failed > 0 {
            icon(ui, badge, 38.0, Icon::Warn, WARN);
        } else {
            tick(ui, badge, 22.0);
        }
        let y = r.center().y - (ah + bh + 3.0) / 2.0;
        galley(ui, pos2(r.left() + 64.0, y), a);
        galley(ui, pos2(r.left() + 64.0, y + ah + 3.0), b);
        ui.add_space(20.0);

        if trim && good > 0 && out.before() > out.after() {
            big_meter(ui, out.before(), out.after());
        }
        if trim && good > 0 {
            self.what_now(ui, view, out, held);
        }
        // Trimmed games that won't start until Steam knows about the extra setting.
        let ok = out.games.iter().filter(|r| trim && r.error.is_none());
        let steam: Vec<_> = ok.filter_map(|r| view.find(&r.id)).filter(|(g, _)| needs_steam_setup(g) || self.steam_last.contains(&g.id)).collect();
        if !steam.is_empty() {
            let list: Vec<String> = steam.iter().map(|(g, _)| g.name.clone()).collect();
            let running = self.job.as_ref().is_some_and(|j| j.kind == JobKind::SteamSetup);
            let adds = format!("That adds the setting {} can't start without.", names(&list));
            if !self.steam_last.is_empty() {
                action(ui, &self.steam_soon(), &format!("{adds} FG-Slim closes for it."), None);
            } else if running {
                action(ui, "Steam is restarting", &adds, None);
            } else {
                let text = format!("{} won't start before that.", names(&list));
                let b = plain("Restart Steam").on(!self.busy());
                if action(ui, "Steam has to restart once", &text, Some(b)) {
                    self.dialog = Some(Dialog::SteamSetup(steam.iter().map(|(g, _)| g.id.clone()).collect()));
                }
            }
        }

        if trim && count > 1 {
            heading(ui, "What happened to each game", "");
            for r in &out.games {
                let art = view.find(&r.id).map(|(g, _)| g.header_image.clone()).unwrap_or_default();
                let tex = self.texture(&art);
                let (what, right) = match r.error {
                    Some(_) => (vec![("Try", "Close the game if it's running, then trim it again".to_string())], Under::Text("Didn't finish", WARN)),
                    None => (r.brief.clone(), Under::Meter(r.before.game, r.after.game)),
                };
                result_row(ui, tex.as_ref(), &r.name, &what, right);
            }
        } else if let Some(r) = out.games.first().filter(|r| trim && r.error.is_none() && !r.gone.is_empty()) {
            heading(ui, "What was trimmed", "");
            for (name, bytes) in merged(&r.gone) {
                entry(ui, &name, &size(bytes));
            }
        }
        if failed > 0 {
            ui.add_space(20.0);
            if link(ui, if self.show_details { "Hide details" } else { "Show what went wrong" }) {
                self.show_details = !self.show_details;
            }
            for r in out.games.iter().filter(|_| self.show_details) {
                if let Some(e) = &r.error {
                    ui.add_space(6.0);
                    label(ui, &format!("{}: {e}", r.name), body(sz(15.0, 17.0)), SOFT);
                }
            }
        }
    }

    /// Nothing is gone for good with a safety copy, which is easy to miss.
    fn what_now(&mut self, ui: &mut Ui, view: &View, out: &Outcome, held: u64) {
        let many = out.games.len() > 1;
        let (title, text) = if out.keep_copy && held >= 1_000_000 {
            (
                "The old files are still on your drive",
                format!(
                    "Test the game first, then remove the {} under Restore to free {}.",
                    if many { "copies" } else { "copy" },
                    size(held)
                ),
            )
        } else {
            (
                "Test the game",
                format!(
                    "If something isn't right, or you want a mode back, you'll find {} under Restore.",
                    if many { "these games" } else { "it" }
                ),
            )
        };
        let start = view.find(&out.games[0].id).filter(|(g, _)| !many && !needs_steam_setup(g) && !self.steam_last.contains(&g.id));
        if action(ui, title, &text, start.map(|_| plain("Start the game"))) {
            if let Some((g, _)) = start {
                self.act = Some(Act::Open(format!("steam://rungameid/{}", g.app_id)));
            }
        }
    }
}


#[cfg(test)]
mod tests {
    #[test]
    fn large_counts_are_readable() {
        assert_eq!(super::thousands(999), "999");
        assert_eq!(super::thousands(1234567), "1,234,567");
    }
}

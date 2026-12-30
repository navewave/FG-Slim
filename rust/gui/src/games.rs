//! The Games page: what to keep, for all games or for one.

use crate::friendly::{plural, shrinks, size, takes_long, wording};
use crate::nav::{self};
use crate::questions::{at_stake, cut, extras};
use crate::shell::*;
use crate::theme::*;
use crate::widgets::*;
use crate::*;
use eframe::egui::{pos2, vec2, Align2, Id, Rect, Sense, Ui};

impl FgSlimApp {
    pub fn library(&mut self, ctx: &egui::Context, view: &View, slice: u64) {
        if self.sel.as_ref().is_some_and(|id| view.find(id).is_none()) {
            self.sel = None;
        }
        if !self.loading {
            self.plan_bar(ctx, view, slice);
        }
        self.side(ctx, "games", |app, ui| app.game_list(ui, view));
        if self.loading {
            return self.checking(ctx, "Checking your games", "Working out what each one can free up. The list unlocks when this is done.");
        }
        self.pane(ctx, DETAIL_W, false, |app, ui| {
            match app.sel.clone().and_then(|id| view.find(&id)) {
                Some((g, row)) => app.one_game(ui, g, row),
                None => app.all_games(ui, view),
            }
        });
    }

    /// What the whole plan comes to.
    fn plan_bar(&mut self, ctx: &egui::Context, view: &View, slice: u64) {
        let plan = view.plan();
        let free: u64 = view.iter().filter(|(_, r)| r.going()).map(|(_, r)| r.gain).sum();
        let now: u64 = view.games.iter().filter(|g| installed(g)).map(|g| g.total_bytes).sum();
        self.footer(ctx, |app, ui, r| {
            let m = Meter {
                from: (now, "now"),
                to: (now - free, "after"),
                slice,
                font: sz(16.0, 18.0),
                thick: 14.0,
                back: EDGE,
            };
            let w = sz(364.0, 352.0);
            m.paint(ui, pos2(r.left(), r.center().y - m.height() / 2.0), w);

            let text = match plan.len() {
                0 => "Review".to_string(),
                n => format!("Review {}", plural(n, "game")),
            };
            let b = primary(&text).large().key("X").on(free > 0 && !app.busy());
            let b = Button { first: false, ..b };
            let s = b.size(ui);
            let at = Rect::from_min_size(pos2(r.right() - s.x, r.center().y - s.y / 2.0), s);
            if b.at(ui, at) {
                app.dialog = Some(Dialog::Review(plan));
            }
            let (x, y) = (at.left() - 24.0, r.center().y);
            let room = x - (r.left() + w + 24.0);
            let font = body(sz(16.0, 18.0));
            let free_text = format!("{} to free", size(free));
            if free == 0 {
                put(ui, pos2(x, y), Align2::RIGHT_CENTER, "Nothing picked to trim.", font, SOFT);
            } else if nav::pad() || room < 380.0 {
                put(ui, pos2(x, y), Align2::RIGHT_CENTER, &free_text, semi(sz(18.0, 20.0)), FREED);
            } else {
                put(ui, pos2(x, y - 11.0), Align2::RIGHT_CENTER, &free_text, semi(sz(18.0, 20.0)), FREED);
                let more = "Nothing changes yet. You'll see the full list first.";
                put(ui, pos2(x, y + 11.0), Align2::RIGHT_CENTER, more, font, SOFT);
            }
            if nav::pad() {
                let keys: &[(&str, &str)] = if nav::at_list() {
                    &[("A", "Open")]
                } else {
                    &[("A", "Change"), ("B", "Back")]
                };
                legend(ui, pos2(r.left() + w + 24.0, y), keys);
            }
        });
    }

    fn game_list(&mut self, ui: &mut Ui, view: &View) {
        let count = view.games.iter().filter(|g| installed(g)).count();
        if everything_row(ui, "All games", &plural(count, "game"), self.sel.is_none(), !self.loading) {
            self.sel = None;
            self.moved();
        }
        let mut headings = Headings::new();
        for (which, name) in [
            (Group::Updated, "Updated by Steam"),
            (Group::Ready, "Ready to trim"),
            (Group::Trimmed, "Already trimmed"),
            (Group::Absent, "Not installed"),
        ] {
            let mut list: Vec<_> = view.iter().filter(|(_, r)| r.group == which).collect();
            if list.is_empty() {
                continue;
            }
            let detail = match which {
                Group::Ready => "Now → after",
                Group::Trimmed if list.iter().any(|(g, _)| g.was_bytes > g.total_bytes) => "Before → now",
                _ => "",
            };
            if which == Group::Absent {
                list.sort_by(|a, b| a.0.name.cmp(&b.0.name));
            }
            headings.add(ui, name, detail);
            for (g, row) in list {
                self.list_game(ui, g, row);
            }
        }
        headings.paint(ui);
    }

    fn list_game(&mut self, ui: &mut Ui, g: &GameFull, row: &Row) {
        let now = g.total_bytes;
        let text;
        let under = match row.group {
            Group::Absent => Under::Text("Show in Steam", SOFT),
            Group::Updated => {
                let back = again(g, &self.answers).map_or(0, |a| a.1);
                text = if back > 0 {
                    format!("{} came back", size(back))
                } else {
                    format!("{} to clear out", size(g.outdated_backup_bytes))
                };
                Under::Text(&text, FREED)
            }
            _ if row.skipped => {
                text = format!("{}, skipped", size(now));
                Under::Text(&text, SOFT)
            }
            _ if row.gain > 0 => Under::Meter(now, now - row.gain),
            Group::Trimmed if g.was_bytes > now => Under::Meter(g.was_bytes, now),
            Group::Trimmed => {
                text = size(now);
                Under::Text(&text, SOFT)
            }
            Group::Ready => {
                text = format!("{}, nothing picked", size(now));
                Under::Text(&text, SOFT)
            }
        };
        let item = Item {
            on: self.sel.as_deref() == Some(&g.id),
            live: !self.loading,
            faded: row.skipped || row.group == Group::Absent,
            tag: if row.own && !row.skipped { "Changed" } else { "" },
            under,
        };
        if self.game_row(ui, &g.id, &g.name, &g.header_image, item) {
            self.sel = Some(g.id.clone());
            self.moved();
        }
    }

    // ---------- All games ----------

    fn all_games(&mut self, ui: &mut Ui, view: &View) {
        let ready = || view.iter().filter(|(_, r)| r.group == Group::Ready);
        if ready().next().is_none() {
            let updated = view.rows.iter().any(|r| r.group == Group::Updated);
            let text = if updated {
                "Steam updated some of your games and put trimmed files back. Pick one on the left to trim it again."
            } else {
                "Every game is trimmed. New or restored games show up here."
            };
            head(ui, Head { picture: None, title: "All games", text, meter: None }, None);
            let known: Vec<_> = view.iter().filter(|(g, r)| r.group == Group::Trimmed && g.was_bytes > g.total_bytes).collect();
            if !known.is_empty() {
                let sum = |f: fn(&GameFull) -> u64| known.iter().map(|(g, _)| f(g)).sum::<u64>();
                big_meter(ui, sum(|g| g.was_bytes), sum(|g| g.total_bytes));
            }
            let more: u64 = view.iter().filter(|(_, r)| r.group == Group::Trimmed)
                .map(|(g, _)| g.options.iter().map(|o| o.size_bytes).sum::<u64>()).sum();
            if more >= WORTH_IT_BYTES {
                let text = format!("Some games have extras that you can still remove, {} in all. You'll find them on each game's own page.", size(more));
                action(ui, "Want to go further?", &text, None);
            }
            return;
        }
        let same = self.answers == Answers::default() && self.own.is_empty();
        let h = Head {
            picture: None,
            title: "All games",
            text: "Choose what to keep in every game. To change just one game, pick it on the left.",
            meter: None,
        };
        let back = Button { kind: Kind::Plain, ..plain("Back to our suggestions") };
        if head(ui, h, (!same).then_some(back)) {
            self.suggest_all();
        }
        columns(ui, if same { "These are our suggestions" } else { "" });
        for (i, q) in QUESTIONS.iter().enumerate() {
            let on = || ready().filter(|(_, r)| !r.skipped);
            let going: u64 = on().map(|(g, r)| cut(g, &r.ids, q.topic)).sum();
            let stake: u64 = on().map(|(g, _)| at_stake(g, q.topic)).sum();
            if let Some(choice) = self.question(ui, Id::new(("all", i)), i, self.answers.get(i), going, stake) {
                self.answer_all(i, choice);
            }
        }
    }

    fn question(&mut self, ui: &mut Ui, id: Id, i: usize, current: usize, going: u64, stake: u64) -> Option<usize> {
        let q = &QUESTIONS[i];
        let (picked, looked_at) = ask_row(ui, Ask {
            id,
            title: q.title,
            detail: q.detail,
            names: q.choices,
            current,
            bytes: if going > 0 { going } else { stake },
            going: going > 0,
        });
        if looked_at {
            self.slice = going;
        }
        picked
    }

    // ---------- One game ----------

    fn one_game(&mut self, ui: &mut Ui, g: &GameFull, row: &Row) {
        let picture = Some(self.texture(&g.header_image));
        let title = g.name.as_str();
        match row.group {
            Group::Absent => {
                let text = "Not installed. Once it is, you can trim it here.";
                let b = primary("Show in Steam");
                if head(ui, Head { picture, title, text, meter: None }, Some(b)) {
                    self.act = Some(Act::Open(format!("steam://store/{}", g.app_id)));
                }
                return;
            }
            Group::Updated => {
                let text = "Trimmed before, but a Steam update put files back.";
                head(ui, Head { picture, title, text, meter: None }, None);
                self.trim_again(ui, g);
                self.open_restore(ui, g);
            }
            Group::Trimmed => {
                let meter = game_meter(if row.gain > 0 {
                    (g.total_bytes, "now", g.total_bytes - row.gain, "after")
                } else {
                    (g.was_bytes, "before", g.total_bytes, "now")
                });
                let known = row.gain > 0 || g.was_bytes > g.total_bytes;
                let text = format!("Already trimmed. {} on your drive.", size(g.total_bytes));
                let h = Head { picture, title, text: if known { "" } else { &text }, meter: known.then_some(meter) };
                head(ui, h, None);
                self.open_restore(ui, g);
                if g.options.iter().any(|o| o.size_bytes > 0) {
                    heading(ui, "You can still go further", "These stay unless you remove them yourself.");
                    self.choices(ui, g, row);
                }
            }
            Group::Ready => {
                let text = format!("{}. This game will be left exactly as it is.", size(g.total_bytes));
                let meter = game_meter((g.total_bytes, "now", g.total_bytes - row.gain, "after"));
                let h = Head { picture, title, text: if row.skipped { &text } else { "" }, meter: (!row.skipped).then_some(meter) };
                let b = plain(if row.skipped { "Include this game" } else { "Skip this game" });
                if head(ui, h, Some(b)) && !self.skipped.remove(&g.id) {
                    self.skipped.insert(g.id.clone());
                }
                if !row.skipped {
                    columns(ui, "These only change this game");
                    self.choices(ui, g, row);
                }
            }
        }
        self.game_notices(ui, g);
        self.about(ui, g);
    }

    fn open_restore(&mut self, ui: &mut Ui, g: &GameFull) {
        let b = plain("Open in Restore");
        if action(ui, "Undo or see details", "What was removed, and how to get it back", Some(b)) {
            self.open_page(Page::Restore);
            self.restore_sel = Some(g.id.clone());
        }
    }

    fn trim_again(&mut self, ui: &mut Ui, g: &GameFull) {
        let Some((job, bytes)) = again(g, &self.answers) else { return };
        let old = size(g.outdated_backup_bytes);
        let text = match (bytes, g.outdated_backup_bytes) {
            (_, 0) => format!("Frees about {} with the same choices as last time.", size(bytes)),
            (0, _) => format!("Clears out {old} of safety copy that no longer fits the game."),
            _ => format!("Frees about {} with the same choices as last time, plus {old} of safety copy that no longer fits.", size(bytes)),
        };
        let b = primary("Trim again").on(!self.busy());
        if action(ui, "Trim it again", &text, Some(b)) {
            self.dialog = Some(Dialog::Review(vec![job]));
        }
    }

    /// Everything that can go from one game.
    fn choices(&mut self, ui: &mut Ui, g: &GameFull, row: &Row) {
        let answers = self.answers.with(self.own.get(&g.id));
        for (i, q) in QUESTIONS.iter().enumerate() {
            let stake = at_stake(g, q.topic);
            if stake == 0 {
                continue;
            }
            let going = cut(g, &row.ids, q.topic);
            let id = Id::new((&g.id, i));
            if let Some(choice) = self.question(ui, id, i, answers.get(i), going, stake) {
                self.answer_one(&g.id, i, choice);
            }
        }
        let has = |id: &str| g.options.iter().any(|o| o.id == id);
        let more: Vec<_> = extras(g).filter(|o| o.size_bytes > 0 && requires(&o.id).map_or(true, has)).collect();
        if !more.is_empty() && row.group == Group::Ready {
            heading(ui, &format!("Only in {}", g.name), "Not part of the choices for all games.");
        }
        for o in more {
            let words = wording(&g.id, o);
            let mut detail = words.effect;
            if takes_long(&o.id) {
                detail += " Slow to trim.";
            }
            let on = row.ids.contains(&o.id);
            let (picked, looked_at) = ask_row(ui, Ask {
                id: Id::new((&g.id, &o.id)),
                title: &words.title,
                detail: &detail,
                names: if shrinks(&o.id) { &["Leave as is", "Shrink"] } else { &["Keep", "Remove"] },
                current: on as usize,
                bytes: o.size_bytes,
                going: on,
            });
            if looked_at && on {
                self.slice = o.size_bytes;
            }
            if let Some(p) = picked {
                self.answer_extra(&g.id, o, p == 1);
            }
        }
        rule(ui);
        ui.add_space(18.0);
        let h = plain("").size(ui).y;
        let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), h), Sense::hover());
        if row.own {
            let b = plain(if row.group == Group::Ready { "Use the same choices as All games" } else { "Undo these choices" });
            let s = b.size(ui);
            if b.at(ui, Rect::from_min_size(r.min, s)) {
                self.own.remove(&g.id);
            }
        }
        let b = plain("Trim only this game").on(row.gain > 0 && !self.busy());
        let s = b.size(ui);
        if b.at(ui, Rect::from_min_size(pos2(r.right() - s.x, r.top()), s)) {
            let ids = row.ids.iter().cloned().collect();
            self.dialog = Some(Dialog::Review(vec![(g.id.clone(), ids)]));
        }
    }

    /// Things to know about a game before or after trimming it.
    pub fn game_notices(&mut self, ui: &mut Ui, g: &GameFull) {
        if !needs_steam_setup(g) && !g.missing_dll {
            return;
        }
        ui.add_space(26.0);
        if needs_steam_setup(g) {
            let text = "This trimmed game won't start until Steam has one extra setting. FG-Slim adds it for you.";
            if action(ui, "Steam has to restart once", text, Some(plain("Restart Steam").on(!self.busy()))) {
                self.dialog = Some(Dialog::SteamSetup(vec![g.id.clone()]));
            }
        }
        if g.missing_dll {
            let text = "Some options for this game need tools/unkraken.dll, which should be in the FG-Slim folder. \
                        An antivirus program may have removed it. Download FG-Slim again to get it back.";
            action(ui, "A file is missing", text, None);
        }
    }

    fn about(&mut self, ui: &mut Ui, g: &GameFull) {
        ui.add_space(30.0);
        ui.horizontal(|ui| {
            let mut text = String::new();
            if !g.updated_on.is_empty() {
                text += &format!("Updated {}", g.updated_on);
            }
            if !g.build_id.is_empty() {
                text += &format!("{}Build {}", if text.is_empty() { "" } else { "  ·  " }, g.build_id);
            }
            if !text.is_empty() {
                let g = ui.painter().layout_no_wrap(text, body(sz(15.0, 17.0)), DIM);
                let (r, _) = ui.allocate_exact_size(g.size(), Sense::hover());
                galley(ui, r.min, g);
                ui.add_space(18.0);
            }
            if link(ui, "Open folder") {
                self.act = Some(Act::Open(g.game_dir.clone()));
            }
        });
    }
}

/// Above the choices: what they are for, and what the numbers are.
fn columns(ui: &mut Ui, text: &str) {
    let font = body(sz(15.0, 17.0));
    let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 24.0), Sense::hover());
    let y = r.top() + 9.0;
    put(ui, pos2(r.left(), y), Align2::LEFT_CENTER, text, font.clone(), SOFT);
    put(ui, pos2(r.right(), y), Align2::RIGHT_CENTER, "Can free", font, SOFT);
}

pub fn game_meter<'a>((from, a, to, b): (u64, &'a str, u64, &'a str)) -> Meter<'a> {
    Meter { from: (from, a), to: (to, b), slice: 0, font: sz(16.0, 18.0), thick: sz(14.0, 12.0), back: GROUND }
}

pub fn big_meter(ui: &mut Ui, before: u64, now: u64) {
    let m = Meter { font: sz(20.0, 22.0), thick: 18.0, ..game_meter((before, "before", now, "now")) };
    let w = ui.available_width().min(680.0);
    let (r, _) = ui.allocate_exact_size(vec2(w, m.height()), Sense::hover());
    m.paint(ui, r.min, w);
    ui.add_space(26.0);
}

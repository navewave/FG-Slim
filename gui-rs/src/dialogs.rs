//! Questions that have to be answered before something happens.

use crate::friendly::{plural, size};
use crate::nav::{self, zone, Zone};
use crate::questions::brief;
use crate::settings::copy_choice;
use crate::theme::*;
use crate::widgets::*;
use crate::*;
use eframe::egui::{
    pos2, vec2, Align2, Area, Color32, Id, Margin, Order, Rect, Rounding, ScrollArea, Sense, Stroke, Ui,
    UiBuilder,
};

struct Question {
    title: String,
    text: String,
    no: &'static str,
    yes: &'static str,
    act: Act,
    /// The way out is the highlighted button.
    risky: bool,
}

impl FgSlimApp {
    pub fn dialogs(&mut self, ctx: &egui::Context, view: &View) {
        let Some(d) = self.dialog.clone() else {
            // Still drawn while it fades out, but nothing in it does anything any more.
            let Some((d, since)) = self.closing.take() else { return };
            let since = if since.is_nan() { ctx.input(|i| i.time) } else { since };
            let left = fade_out(ctx, since, 0.09);
            if left > 0.0 {
                let act = self.act.take();
                nav::pause(true);
                self.dialog_at(ctx, view, d.clone(), left);
                nav::pause(false);
                (self.dialog, self.act) = (None, act);
                self.closing = Some((d, since));
            }
            return;
        };
        zone(Zone::Dialog);
        let shown = appear(ctx, Id::new("dialog-in"), 0.12);
        self.closing = Some((d.clone(), f64::NAN));
        self.dialog_at(ctx, view, d, shown);
    }

    fn dialog_at(&mut self, ctx: &egui::Context, view: &View, d: Dialog, shown: f32) {
        let screen = ctx.screen_rect();
        Area::new("dialog".into()).order(Order::Foreground).fixed_pos(screen.min).show(ctx, |ui| {
            ui.set_opacity(shown);
            // The page behind doesn't react any more, and a click on it goes back.
            let sense = Sense { click: true, drag: true, focusable: false };
            let outside = ui.allocate_rect(screen, sense);
            ui.painter().rect_filled(screen, 0.0, Color32::from_black_alpha(153));
            match d {
                Dialog::Review(jobs) => self.review(ui, view, screen, jobs),
                Dialog::Updating(version) => self.updating(ui, screen, &version),
                d => {
                    let q = self.question_for(view, d);
                    self.ask(ui, screen, q);
                }
            }
            // A stray click doesn't stop a download.
            if outside.clicked() && !matches!(self.dialog, Some(Dialog::Updating(_))) {
                self.dialog = None;
            }
        });
    }

    fn question_for(&self, view: &View, d: Dialog) -> Question {
        let game = |id: &str| view.games.iter().find(|g| g.id == id);
        let name = |id: &str| game(id).map(|g| g.name.clone()).unwrap_or_default();
        let bytes = |id: &str| game(id).map_or(0, |g| g.backup_bytes);
        match d {
            Dialog::Undo(id) => Question {
                title: format!("Restore {}?", name(&id)),
                text: format!(
                    "The original files come back from the {} safety copy, so the game goes back to its \
                     full size. Make sure the game is closed.",
                    size(bytes(&id))
                ),
                no: "Cancel",
                yes: "Restore",
                act: Act::Undo(id),
                risky: false,
            },
            Dialog::Redownload(id) => {
                let missing = game(&id).map_or(0, |g| g.was_bytes.saturating_sub(g.total_bytes));
                let what = if missing > 0 { format!("the missing {}", size(missing)) } else { "what's missing".to_string() };
                Question {
                    title: format!("Download {} again?", name(&id)),
                    text: format!("Steam opens, checks the game and downloads {what}. You can follow it in Steam."),
                    no: "Cancel",
                    yes: "Download in Steam",
                    act: Act::Redownload(id),
                    risky: false,
                }
            }
            Dialog::RemoveCopy(id) => {
                let after = if game(&id).is_some_and(installed) {
                    "The game stays trimmed. To get anything back after this, Steam has to download it again."
                } else {
                    "The game isn't installed, so nothing uses these files."
                };
                Question {
                    title: "Remove this safety copy?".to_string(),
                    text: format!("This frees {}. {after}", size(bytes(&id))),
                    no: "Keep it",
                    yes: "Remove copy",
                    act: Act::RemoveCopies(vec![id]),
                    risky: true,
                }
            }
            Dialog::RemoveAllCopies(ids) => Question {
                title: format!("Remove all {} safety copies?", ids.len()),
                text: format!(
                    "This frees {}. The games stay trimmed. To get anything back after this, Steam has to \
                     download it again.",
                    size(ids.iter().map(|id| bytes(id)).sum())
                ),
                no: "Keep them",
                yes: "Remove all",
                act: Act::RemoveCopies(ids),
                risky: true,
            },
            Dialog::SteamSetup(ids) => {
                let list: Vec<String> = ids.iter().map(|id| name(id)).collect();
                let it = if ids.len() == 1 { "it" } else { "they" };
                let needs = if ids.len() == 1 { "needs" } else { "need" };
                let mut text = format!("{} {needs} a setting in Steam before {it} will start. ", names(&list));
                text += if backend::opened_from_steam() {
                    "To add it, FG-Slim and Steam close, and Steam opens again by itself. In Gaming Mode the \
                     screen goes dark for a moment. Finish any downloads first."
                } else {
                    "To add it, Steam closes and opens again. Finish any downloads and quit running games first."
                };
                let after_trim = !self.steam_last.is_empty();
                if after_trim {
                    text += "\n\nIf you look at the results first, this happens as soon as FG-Slim closes.";
                }
                Question {
                    title: if after_trim { "Restart Steam to finish" } else { "Let FG-Slim restart Steam?" }.to_string(),
                    text,
                    no: if after_trim { "See the results" } else { "Not now" },
                    yes: "Restart Steam",
                    // After a trim it only waits for FG-Slim to close.
                    act: if after_trim { Act::Quit } else { Act::SteamSetup(ids) },
                    risky: false,
                }
            }
            Dialog::NewVersion(new) => {
                let notes = if new.notes.is_empty() { String::new() } else { format!("{}\n\n", new.notes) };
                Question {
                    title: format!("FG-Slim {} is available", new.version),
                    text: format!(
                        "{notes}FG-Slim downloads the update ({}) and restarts by itself. Your settings and \
                         safety copies stay as they are.",
                        size(new.size)
                    ),
                    no: "Not now",
                    yes: "Update now",
                    act: Act::UpdateApp(new.version),
                    risky: false,
                }
            }
            Dialog::Quit | Dialog::Review(_) | Dialog::Updating(_) => Question {
                title: "Still working".to_string(),
                text: "Closing now could leave a game half changed. It's best to wait until this finishes.".to_string(),
                no: "Keep working",
                yes: "Close anyway",
                act: Act::Quit,
                risky: true,
            },
        }
    }

    fn ask(&mut self, ui: &mut Ui, screen: Rect, q: Question) {
        const PAD: f32 = 28.0;
        let w = sz(480.0, 600.0);
        let title = wrap(ui, &q.title, semi(sz(20.0, 23.0)), TEXT, w - PAD * 2.0);
        let text = wrap(ui, &q.text, body(sz(16.0, 18.0)), SOFT, w - PAD * 2.0);
        let (kind_no, kind_yes) = if q.risky { (Kind::Main, Kind::Plain) } else { (Kind::Plain, Kind::Main) };
        let no = Button { kind: kind_no, first: q.risky, ..plain(q.no) }.key("B");
        let yes = Button { kind: kind_yes, first: !q.risky, ..plain(q.yes) };
        let (a, b) = (no.size(ui), yes.size(ui));
        let (th, bh) = (title.size().y, text.size().y);
        let card = Rect::from_center_size(screen.center(), vec2(w, PAD * 2.0 + th + 10.0 + bh + 26.0 + a.y));
        self.card(ui, card);
        let at = card.min + vec2(PAD, PAD);
        galley(ui, at, title);
        galley(ui, at + vec2(0.0, th + 10.0), text);
        let end = card.max - vec2(PAD, PAD);
        if yes.at(ui, Rect::from_min_max(end - b, end)) {
            self.dialog = None;
            self.act = Some(q.act);
        }
        let end = end - vec2(b.x + 10.0, 0.0);
        if no.at(ui, Rect::from_min_max(end - a, end)) {
            self.dialog = None;
        }
    }

    /// The download of a new version, until FG-Slim restarts.
    fn updating(&mut self, ui: &mut Ui, screen: Rect, version: &str) {
        const PAD: f32 = 28.0;
        let (got, all) = self.fetched;
        let there = all > 0 && got >= all;
        let text = match all {
            0 => "Starting the download".to_string(),
            _ if there => "Putting it in place. FG-Slim restarts in a moment.".to_string(),
            _ => format!("{} of {} downloaded", size(got), size(all)),
        };
        let w = sz(480.0, 600.0);
        let title = wrap(ui, &format!("Updating to FG-Slim {version}"), semi(sz(20.0, 23.0)), TEXT, w - PAD * 2.0);
        let text = wrap(ui, &text, body(sz(16.0, 18.0)), SOFT, w - PAD * 2.0);
        let cancel = plain("Cancel").on(!there).key("B");
        let b = cancel.size(ui);
        let (th, bh) = (title.size().y, text.size().y);
        let card = Rect::from_center_size(screen.center(), vec2(w, PAD * 2.0 + th + 10.0 + bh + 18.0 + 6.0 + 24.0 + b.y));
        self.card(ui, card);
        let at = card.min + vec2(PAD, PAD);
        galley(ui, at, title);
        galley(ui, at + vec2(0.0, th + 10.0), text);
        let line = Rect::from_min_size(at + vec2(0.0, th + 10.0 + bh + 18.0), vec2(w - PAD * 2.0, 6.0));
        progress(ui, line, got as f32 / all.max(1) as f32, ACCENT);
        let end = card.max - vec2(PAD, PAD);
        if cancel.at(ui, Rect::from_min_max(end - b, end)) {
            self.act = Some(Act::CancelUpdate);
        }
    }

    fn card(&self, ui: &Ui, r: Rect) {
        // Clicks between the buttons don't close it.
        ui.interact(r, Id::new("card"), Sense { click: true, drag: true, focusable: false });
        ui.painter().rect_filled(r, Rounding::same(8.0), PANEL);
        ui.painter().rect_stroke(r.shrink(0.5), Rounding::same(8.0), Stroke::new(1.0_f32, LINE));
    }

    /// Everything that is about to happen, before any of it does.
    fn review(&mut self, ui: &mut Ui, view: &View, screen: Rect, jobs: Vec<SlimJob>) {
        let room = screen.size() - vec2(60.0, 60.0);
        let card = Rect::from_center_size(
            screen.center(),
            vec2(room.x.min(sz(1040.0, 1160.0)), room.y.min(sz(640.0, 700.0))),
        );
        self.card(ui, card);
        let split = card.right() - sz(430.0, 480.0);
        ui.painter().rect_filled(card.with_min_x(split).with_max_x(split + 1.0).shrink2(vec2(0.0, 1.0)), 0.0, LINE);

        let mut total = 0;
        let list = Rect::from_min_max(card.min + vec2(1.0, 1.0), pos2(split - 1.0, card.bottom() - 1.0));
        ui.allocate_new_ui(UiBuilder::new().max_rect(list), |ui| {
            ScrollArea::vertical().id_salt("review").auto_shrink(false).show(ui, |ui| {
                let by = nav::take_scroll();
                if by != 0.0 {
                    ui.scroll_with_delta(vec2(0.0, by));
                }
                egui::Frame::none().inner_margin(Margin::symmetric(24.0, 8.0)).show(ui, |ui| {
                    for (i, (id, ids)) in jobs.iter().enumerate() {
                        let Some((g, _)) = view.find(id) else { continue };
                        let bytes = gain(g, &ids.iter().cloned().collect());
                        let old = g.outdated_backup_bytes;
                        total += bytes + old;
                        let mut what = brief(&g.id, g.options.iter().filter(|o| ids.contains(&o.id)));
                        if old > 0 {
                            what.push(("Clears", "Safety copy that no longer fits".to_string()));
                        }
                        let tex = self.texture(&g.header_image);
                        review_row(ui, tex.as_ref(), &g.name, &what, bytes + old, i > 0);
                    }
                });
            });
        });

        const PAD: f32 = 28.0;
        let side = Rect::from_min_max(pos2(split + PAD, card.top() + PAD), card.max - vec2(PAD, PAD));
        let count = jobs.len();
        let name = view.find(&jobs[0].0).map(|(g, _)| g.name.clone()).unwrap_or_default();
        ui.allocate_new_ui(UiBuilder::new().max_rect(side), |ui| {
            let title = if count == 1 { format!("Trim {name}?") } else { format!("Trim {count} games?") };
            label(ui, &title, semi(sz(20.0, 23.0)), TEXT);
            ui.add_space(8.0);
            label(ui, "Fighters, stages, online play and training mode all stay.", body(sz(16.0, 18.0)), SOFT);
            ui.add_space(18.0);
            let big = ui.painter().layout_no_wrap(size(total), bold(40.0), TEXT);
            let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 44.0), Sense::hover());
            let x = r.left() + big.size().x + 9.0;
            galley(ui, pos2(r.left(), r.center().y - big.size().y / 2.0), big);
            let text = if self.keep_copy { "will be set aside" } else { "will be freed" };
            put(ui, pos2(x, r.center().y + 7.0), Align2::LEFT_CENTER, text, semi(18.0), SOFT);
            ui.add_space(14.0);
            if let Some(keep) = copy_choice(ui, self.keep_copy, false) {
                self.set_keep_copy(keep);
            }
        });
        let yes = primary("").size(ui).y;
        let y = side.bottom() - yes;
        let each = (side.width() - 10.0) / 2.0;
        let text = if count == 1 { "Close the game before you start." } else { "Close the games before you start." };
        let mut text = text.to_string();
        let steam = jobs.iter().filter_map(|(id, _)| view.find(id)).filter(|(g, _)| will_need_steam(g));
        let steam: Vec<String> = steam.map(|(g, _)| g.name.clone()).collect();
        if !steam.is_empty() {
            let start = if steam.len() == 1 { "starts" } else { "start" };
            text = format!("{text} Steam restarts once at the end, so {} {start} with the right setting.", names(&steam));
        }
        let text = wrap(ui, &text, body(sz(16.0, 18.0)), SOFT, side.width());
        galley(ui, pos2(side.left(), y - 16.0 - text.size().y), text);
        let no = plain("Go back").key("B");
        if no.at(ui, Rect::from_min_size(pos2(side.left(), y), vec2(each, yes))) {
            self.dialog = None;
        }
        let text = format!("Trim {}", plural(count, "game"));
        let go = Button { first: false, ..primary(&text).on(!self.busy()) };
        if go.at(ui, Rect::from_min_size(pos2(side.left() + each + 10.0, y), vec2(each, yes))) {
            self.dialog = None;
            self.act = Some(Act::Slim(jobs));
        }
    }
}

fn review_row(ui: &mut Ui, tex: Option<&TextureHandle>, name: &str, what: &[(&str, String)], bytes: u64, line: bool) {
    let w = ui.available_width();
    let pic = vec2(sz(75.0, 80.0), sz(35.0, 37.0));
    let tw = w - pic.x - 16.0 * 2.0 - sz(70.0, 78.0);
    let a = wrap(ui, name, semi(sz(17.0, 19.0)), TEXT, tw);
    let b = Labeled::new(ui, what, tw);
    let (ah, bh) = (a.size().y + 2.0, b.height());
    let (r, _) = ui.allocate_exact_size(vec2(w, (ah + bh + 22.0).max(58.0)), Sense::hover());
    if line {
        ui.painter().rect_filled(r.with_max_y(r.top() + 1.0), 0.0, LINE);
    }
    let y = r.center().y - (ah + bh) / 2.0;
    let at = Rect::from_min_size(pos2(r.left(), r.center().y - pic.y / 2.0), pic);
    picture(ui, tex, at, 1.0);
    galley(ui, pos2(at.right() + 16.0, y), a);
    b.paint(ui, pos2(at.right() + 16.0, y + ah));
    put(ui, r.right_center(), Align2::RIGHT_CENTER, &size(bytes), semi(sz(16.0, 18.0)), FREED);
}

//! The Restore page: what was taken out of each game, and how to get it back.

use crate::friendly::{plural, size, title};
use crate::games::{big_meter, game_meter};
use crate::job::merged;
use crate::nav;
use crate::shell::*;
use crate::theme::*;
use crate::widgets::*;
use crate::*;
use eframe::egui::{pos2, vec2, Align2, Rect, Sense, Ui};

/// Well more was taken out than the safety copy holds.
fn copy_is_partial(g: &GameFull) -> bool {
    g.was_bytes > g.total_bytes + g.backup_bytes + 500_000_000
}

fn trimmed(g: &GameFull) -> bool {
    installed(g) && (g.has_backup || g.was_bytes > 0 || !g.last_options.is_empty())
}

impl FgSlimApp {
    pub fn restore(&mut self, ctx: &egui::Context, view: &View) {
        let shown = |g: &GameFull| trimmed(g) || g.has_backup;
        if self.restore_sel.as_ref().is_some_and(|id| !view.games.iter().any(|g| g.id == *id && shown(g))) {
            self.restore_sel = None;
        }
        if nav::pad() && !self.loading {
            self.footer(ctx, |_, ui, r| {
                let list = nav::at_list();
                let keys = [("A", if list { "Open" } else { "Select" }), ("B", if list { "Back to games" } else { "Back" })];
                legend(ui, r.left_center(), &keys);
            });
        }
        self.side(ctx, "restore", |app, ui| app.restore_list(ui, view));
        if self.loading {
            return self.checking(ctx, "Checking your games", "Working out what each one can free up. The list unlocks when this is done.");
        }
        self.pane(ctx, DETAIL_W, false, |app, ui| {
            let game = app.restore_sel.clone().and_then(|id| view.find(&id));
            match game {
                Some((g, _)) => app.restore_one(ui, g),
                None => app.restore_all(ui, view),
            }
        });
    }

    fn restore_list(&mut self, ui: &mut Ui, view: &View) {
        let list: Vec<_> = view.games.iter().filter(|g| trimmed(g)).collect();
        let text = plural(list.len(), "game");
        if everything_row(ui, "All trimmed games", &text, self.restore_sel.is_none(), !self.loading) {
            self.restore_sel = None;
            self.moved();
        }
        let mut headings = Headings::new();
        let left: Vec<_> = view.games.iter().filter(|g| !installed(g) && g.has_backup).collect();
        let (quick, slow): (Vec<_>, Vec<_>) = list.into_iter().partition(|g| copy_works(g));
        for (name, games) in [("Quick restore", quick), ("Needs a download", slow), ("Leftover copies", left)] {
            if games.is_empty() {
                continue;
            }
            let known = games.iter().any(|g| installed(g) && g.was_bytes > g.total_bytes);
            headings.add(ui, name, if known { "Before → now" } else { "" });
            for g in games {
                let text;
                let under = if !installed(g) {
                    text = format!("{}, game not installed", size(g.backup_bytes));
                    Under::Text(&text, SOFT)
                } else if g.was_bytes > g.total_bytes {
                    Under::Meter(g.was_bytes, g.total_bytes)
                } else {
                    text = format!("{} now", size(g.total_bytes));
                    Under::Text(&text, SOFT)
                };
                let on = self.restore_sel.as_deref() == Some(&g.id);
                let item = Item { on, live: !self.loading, faded: false, tag: "", under };
                if self.game_row(ui, &g.id, &g.name, &g.header_image, item) {
                    self.restore_sel = Some(g.id.clone());
                    self.moved();
                }
            }
        }
        headings.paint(ui);
    }

    fn restore_all(&mut self, ui: &mut Ui, view: &View) {
        let any = view.games.iter().any(trimmed);
        let copies: Vec<_> = view.games.iter().filter(|g| g.has_backup).collect();
        if !any && copies.is_empty() {
            let text = "Nothing here yet. A game shows up after you trim it.";
            head(ui, Head { picture: None, title: "Restore", text, meter: None }, None);
            return;
        }
        let text = "See what was taken out of a game, or put it back the way it was. Pick one on the left.";
        head(ui, Head { picture: None, title: "Trimmed games", text, meter: None }, None);
        let known: Vec<_> = view.games.iter().filter(|g| trimmed(g) && g.was_bytes > g.total_bytes).collect();
        if !known.is_empty() {
            big_meter(ui, known.iter().map(|g| g.was_bytes).sum(), known.iter().map(|g| g.total_bytes).sum());
        }
        action(ui, "Quick restore", "These have a safety copy. FG-Slim puts the original files back in a few minutes.", None);
        action(ui, "Needs a download", "These have no safety copy that still fits, so Steam downloads the missing files again.", None);
        if !copies.is_empty() {
            let bytes: u64 = copies.iter().map(|g| g.backup_bytes).sum();
            let text = format!("Your {} use another {}.", if copies.len() == 1 { "safety copy" } else { "safety copies" }, size(bytes)).replace("copy use ", "copy uses ");
            let b = plain(if copies.len() == 1 { "Remove safety copy" } else { "Remove all copies" }).on(!self.busy());
            if action(ui, "Safety copies", &text, Some(b)) {
                self.dialog = Some(match copies.as_slice() {
                    [one] => Dialog::RemoveCopy(one.id.clone()),
                    all => Dialog::RemoveAllCopies(all.iter().map(|g| g.id.clone()).collect()),
                });
            }
        }
    }

    fn restore_one(&mut self, ui: &mut Ui, g: &GameFull) {
        let here = installed(g);
        let (can, known) = (copy_works(g), g.was_bytes > g.total_bytes);
        let picture = Some(self.texture(&g.header_image));
        let text = if here {
            format!("{} on your drive now.", size(g.total_bytes))
        } else {
            "This game isn't installed any more, but its safety copy is still here.".to_string()
        };
        let meter = (known && here).then(|| game_meter((g.was_bytes, "before", g.total_bytes, "now")));
        let h = Head { picture, title: &g.name, text: if meter.is_some() { "" } else { &text }, meter };
        head(ui, h, None);

        let ready = !self.busy();
        if can {
            let text = "The original files come back from the safety copy. No download needed.";
            if action(ui, "Put everything back", text, Some(primary("Restore").on(ready))) {
                self.dialog = Some(Dialog::Undo(g.id.clone()));
            }
        }
        if here && (!can || copy_is_partial(g)) {
            let missing = if known { format!("the missing {}", size(g.was_bytes - g.total_bytes)) } else { "the missing files".to_string() };
            let (name, text) = if can {
                ("Get the rest back", "Part of this game was trimmed without a safety copy. Steam can download everything again.".to_string())
            } else if g.has_backup {
                ("Get everything back", "The safety copy is from before a Steam update and no longer fits this game, so Steam downloads the files again.".to_string())
            } else {
                ("Get everything back", format!("There's no safety copy, so Steam downloads {missing} again."))
            };
            let b = plain("Download again").on(ready);
            let b = if can { b } else { Button { kind: Kind::Main, first: true, ..b } };
            if action(ui, name, &text, Some(b)) {
                self.dialog = Some(Dialog::Redownload(g.id.clone()));
            }
        }
        if g.has_backup {
            let bytes = size(g.backup_bytes);
            let text = if !here {
                format!("Uses {bytes}. Nothing needs these files any more.")
            } else if can {
                format!("Uses {bytes}. Remove it once you're happy with the game.")
            } else {
                format!("Uses {bytes} and can't be used any more.")
            };
            if action(ui, "Safety copy", &text, Some(plain("Remove copy").on(ready))) {
                self.dialog = Some(Dialog::RemoveCopy(g.id.clone()));
            }
        }
        if here {
            self.game_notices(ui, g);
            self.what_went(ui, g);
        }
    }

    fn what_went(&mut self, ui: &mut Ui, g: &GameFull) {
        let name = if g.trimmed_on.is_empty() {
            "What was trimmed".to_string()
        } else {
            format!("Trimmed on {}", g.trimmed_on)
        };
        let known: Vec<_> = g.removed.iter().map(|(id, b)| (title(&g.id, id), *b)).collect();
        let names: Vec<_> = if known.is_empty() {
            g.last_options.iter().map(|id| (title(&g.id, id), 0)).collect()
        } else {
            known
        };
        if names.is_empty() {
            return;
        }
        heading(ui, &name, "");
        for (name, bytes) in merged(&names) {
            let amount = if bytes > 0 { size(bytes) } else { String::new() };
            entry(ui, &name, &amount);
        }
    }
}

/// A row for one finished game: picture, name, what went, and the sizes.
pub fn result_row(ui: &mut Ui, tex: Option<&TextureHandle>, name: &str, what: &[(&str, String)], right: Under) {
    let w = ui.available_width();
    let end = sz(290.0, 300.0);
    let pic = vec2(sz(75.0, 80.0), sz(35.0, 37.0));
    let tw = w - end - pic.x - 40.0;
    let a = wrap(ui, name, semi(sz(17.0, 19.0)), TEXT, tw);
    let b = Labeled::new(ui, what, tw);
    let (ah, bh) = (a.size().y + 2.0, b.height());
    let (r, _) = ui.allocate_exact_size(vec2(w, (ah + bh + 22.0).max(62.0)), Sense::hover());
    ui.painter().rect_filled(r.with_max_y(r.top() + 1.0), 0.0, LINE);
    let at = Rect::from_min_size(pos2(r.left(), r.center().y - pic.y / 2.0), pic);
    picture(ui, tex, at, 1.0);
    let y = r.center().y - (ah + bh) / 2.0;
    galley(ui, pos2(at.right() + 20.0, y), a);
    b.paint(ui, pos2(at.right() + 20.0, y + ah));
    let end = r.with_min_x(r.right() - end);
    match right {
        Under::Meter(from, to) => mini(ui, end, from, to, GROUND),
        Under::Text(text, color) => {
            put(ui, end.right_center(), Align2::RIGHT_CENTER, text, semi(sz(16.0, 18.0)), color);
        }
        Under::Progress(_) => {}
    }
}

//! Saves pictures of the app by going through a list of steps, for checking the look.
//!
//! Only built with `--features shots`. FG_SHOTS names a file with one step per line:
//! `size W H`, `btn Down`, `game ID`, `page games`, `mouse`, `wait MS` or `shot FILE.png`.

use crate::*;
use std::time::Duration;

#[derive(Default)]
pub struct Shots {
    steps: Vec<String>,
    until: Option<Instant>,
    waiting: Option<String>,
}

impl Shots {
    pub fn load() -> Self {
        let text = std::env::var("FG_SHOTS").ok().and_then(|p| std::fs::read_to_string(p).ok());
        let mut steps: Vec<_> = text.unwrap_or_default().lines().map(str::to_owned).collect();
        steps.reverse();
        Self { steps, ..Default::default() }
    }
}

fn button(name: &str) -> Btn {
    match name {
        "Up" => Btn::Up,
        "Down" => Btn::Down,
        "Left" => Btn::Left,
        "Right" => Btn::Right,
        "A" => Btn::A,
        "B" => Btn::B,
        "X" => Btn::X,
        "Y" => Btn::Y,
        "L1" => Btn::TabLeft,
        "R1" => Btn::TabRight,
        _ => Btn::Next,
    }
}

impl FgSlimApp {
    pub fn next_shot(&mut self, ctx: &egui::Context) {
        if self.shots.steps.is_empty() && self.shots.waiting.is_none() {
            return;
        }
        ctx.request_repaint_after(Duration::from_millis(15));
        let image = ctx.input(|i| {
            i.events.iter().find_map(|e| match e {
                egui::Event::Screenshot { image, .. } => Some(image.clone()),
                _ => None,
            })
        });
        if let Some((img, path)) = image.and_then(|i| Some((i, self.shots.waiting.take()?))) {
            let size = img.size.map(|v| v as u32);
            let bytes = img.pixels.iter().flat_map(|p| p.to_array()).collect();
            if let Some(out) = image::RgbaImage::from_raw(size[0], size[1], bytes) {
                let _ = image::DynamicImage::from(out).to_rgb8().save(path);
            }
        } else if self.shots.waiting.is_some() || self.shots.until.is_some_and(|t| Instant::now() < t) {
            return;
        }
        let Some(step) = self.shots.steps.pop() else { return };
        let mut wait = 0;
        let part: Vec<&str> = step.split_whitespace().collect();
        match part.as_slice() {
            ["size", w, h] => {
                let size = egui::vec2(w.parse().unwrap_or(1360.0), h.parse().unwrap_or(860.0));
                ctx.send_viewport_cmd(egui::ViewportCommand::InnerSize(size));
                wait = 400;
            }
            ["btn", name] => {
                nav::from_pad();
                self.pressed.push(button(name));
                wait = 40;
            }
            // Back to how it looks with a mouse, after `btn`.
            ["mouse"] => {
                let click = egui::Event::PointerButton {
                    pos: egui::Pos2::ZERO,
                    button: egui::PointerButton::Primary,
                    pressed: true,
                    modifiers: egui::Modifiers::NONE,
                };
                nav::read_keys(&mut egui::RawInput { events: vec![click], ..Default::default() });
                wait = 250;
            }
            ["page", name] => {
                let page = match *name {
                    "restore" => Page::Restore,
                    "settings" => Page::Settings,
                    _ => Page::Games,
                };
                self.outcome = None;
                self.open_page(page);
                wait = 250;
            }
            ["game", id] => {
                let id = (*id != "all").then(|| id.to_string());
                if self.page == Page::Restore { self.restore_sel = id } else { self.sel = id }
                self.moved();
                wait = 250;
            }
            ["wait", ms] => wait = ms.parse().unwrap_or(0),
            ["shot", path] => {
                self.shots.waiting = Some(path.to_string());
                ctx.send_viewport_cmd(egui::ViewportCommand::Screenshot);
            }
            ["quit"] => {
                self.quitting = true;
                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
            }
            _ => {}
        }
        self.shots.until = Some(Instant::now() + Duration::from_millis(wait));
    }
}

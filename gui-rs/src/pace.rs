//! How far a run is and how long it still takes.
//!
//! Games report their own steps, but many work in several rounds that each start from zero.
//! So the time comes from two sources: the current round, and how long the same game took
//! last time. Times are seconds since the run started.

use std::collections::HashMap;
use std::path::PathBuf;

/// Rough guess for a game never done before, only used to weigh games against each other.
const BYTES_PER_SEC: f64 = 150e6;
/// A round has to be this far along before its speed says anything.
const MIN_PART: f64 = 0.04;
const MIN_SECS: f64 = 4.0;

struct Guess {
    secs: f64,
    /// From an earlier run, so good enough to show.
    known: bool,
}

pub struct Pace {
    games: Vec<Guess>,
    index: usize,
    began: f64,
    /// Time taken by the finished games, against what was guessed for them.
    spent: (f64, f64),
    step: u64,
    steps: u64,
    round_began: f64,
    /// When the run is expected to end, evened out so the text doesn't jump around.
    end: Option<f64>,
    asked: f64,
    best: f64,
}

impl Pace {
    /// Per game: how much there is to do, and how long it took before.
    pub fn new(games: Vec<(u64, Option<f64>)>) -> Self {
        let games = games
            .into_iter()
            .map(|(bytes, before)| Guess {
                secs: before.unwrap_or(bytes as f64 / BYTES_PER_SEC + 5.0).max(1.0),
                known: before.is_some(),
            })
            .collect();
        Self {
            games,
            index: 0,
            began: 0.0,
            spent: (0.0, 0.0),
            step: 0,
            steps: 0,
            round_began: 0.0,
            end: None,
            asked: 0.0,
            best: 0.0,
        }
    }

    pub fn step(&mut self, step: u64, steps: u64, now: f64) {
        if steps != self.steps || step < self.step || step == 0 {
            self.round_began = now;
        }
        (self.step, self.steps) = (step, steps);
    }

    /// Returns how long the game took.
    pub fn game_done(&mut self, now: f64) -> f64 {
        let secs = now - self.began;
        if let Some(g) = self.games.get(self.index) {
            self.spent = (self.spent.0 + secs, self.spent.1 + g.secs);
        }
        self.index += 1;
        self.began = now;
        (self.step, self.steps, self.round_began) = (0, 0, now);
        secs
    }

    fn part(&self) -> f64 {
        if self.steps > 1 {
            (self.step as f64 / self.steps as f64).min(1.0)
        } else {
            0.0
        }
    }

    /// Time left for the current game, if there is anything to go by.
    fn current(&self, now: f64) -> Option<f64> {
        let g = self.games.get(self.index)?;
        let (part, took) = (self.part(), now - self.round_began);
        let live = (part >= MIN_PART && took >= MIN_SECS).then(|| took * (1.0 - part) / part);
        // Without an earlier run, the games finished so far show how fast this PC is.
        let whole = if g.known {
            Some(g.secs)
        } else {
            (self.spent.1 > 0.0).then(|| g.secs * self.spent.0 / self.spent.1)
        };
        let old = whole.map(|s| s - (now - self.began)).filter(|s| *s > 0.0);
        match (live, old) {
            (Some(l), Some(o)) => Some(l * part + o * (1.0 - part)),
            (l, o) => l.or(o),
        }
    }

    /// Seconds left for the whole run, or None while there is nothing to go by.
    pub fn left(&mut self, now: f64) -> Option<f64> {
        let current = self.current(now)?;
        // Games without an earlier run go by how this run compares to the rough guess.
        let g = &self.games[self.index];
        let took = self.spent.0 + now - self.began + current;
        let ratio = took / (self.spent.1 + g.secs);
        let later: f64 = self.games[self.index + 1..]
            .iter()
            .map(|g| if g.known { g.secs } else { g.secs * ratio })
            .sum();
        let target = now + current + later;
        let blend = 1.0 - (-(now - self.asked) / 3.0).exp();
        self.asked = now;
        let end = self.end.map_or(target, |e| e + (target - e) * blend);
        self.end = Some(end);
        Some((end - now).max(0.0))
    }

    /// 0 to 1 for the whole run. Never goes back.
    pub fn done(&mut self, now: f64) -> f32 {
        let f = match self.left(now) {
            Some(left) => now / (now + left).max(0.001),
            None => {
                let all: f64 = self.games.iter().map(|g| g.secs).sum();
                let past: f64 = self.games.iter().take(self.index).map(|g| g.secs).sum();
                let g = self.games.get(self.index).map_or(0.0, |g| g.secs);
                (past + g * self.part() * 0.9) / all.max(1.0)
            }
        };
        self.best = self.best.max(f.min(0.99));
        self.best as f32
    }
}

pub fn left_text(secs: f64) -> String {
    match secs {
        s if s < 50.0 => "Less than a minute left".to_string(),
        s if s < 90.0 => "About a minute left".to_string(),
        s if s < 55.0 * 60.0 => format!("About {} minutes left", (s / 60.0).round()),
        s if s < 90.0 * 60.0 => "About an hour left".to_string(),
        s => format!("About {} hours left", (s / 3600.0).round()),
    }
}

pub fn clock(secs: f64) -> String {
    let s = secs as u64;
    if s >= 3600 {
        format!("{}:{:02}:{:02}", s / 3600, s / 60 % 60, s % 60)
    } else {
        format!("{}:{:02}", s / 60, s % 60)
    }
}

/// How long earlier runs took, with the amount of data they were about.
pub struct Times(HashMap<String, (f64, u64)>);

impl Times {
    fn path() -> Option<PathBuf> {
        Some(PathBuf::from(std::env::var_os("LOCALAPPDATA")?).join("FG-Slim").join("times.json"))
    }

    pub fn load() -> Self {
        let text = Self::path().and_then(|p| std::fs::read_to_string(p).ok());
        Self(text.and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default())
    }

    pub fn get(&self, key: &str, bytes: u64) -> Option<f64> {
        let (secs, before) = self.0.get(key)?;
        let scale = (bytes as f64 / (*before).max(1) as f64).clamp(0.3, 3.0);
        Some(secs * scale)
    }

    /// Failing to save only means a rougher estimate next time.
    pub fn put(&mut self, key: String, secs: f64, bytes: u64) {
        self.0.insert(key, (secs, bytes));
        if let (Some(p), Ok(t)) = (Self::path(), serde_json::to_string(&self.0)) {
            let _ = std::fs::write(p, t);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const GB: u64 = 1_000_000_000;

    #[test]
    fn steady_work_is_estimated_from_its_speed() {
        let mut p = Pace::new(vec![(GB, None)]);
        p.step(0, 100, 0.0);
        assert_eq!(p.left(1.0), None);
        for t in 1..=50 {
            p.step(t, 100, t as f64);
            p.left(t as f64);
        }
        let left = p.left(50.0).unwrap();
        assert!((left - 50.0).abs() < 3.0, "{left}");
        assert!((p.done(50.0) - 0.5).abs() < 0.03);
    }

    #[test]
    fn a_second_round_never_moves_the_bar_back() {
        let mut p = Pace::new(vec![(GB, None)]);
        let mut last = 0.0;
        for t in 0..=40 {
            p.step(t % 20, 20, t as f64);
            let f = p.done(t as f64);
            assert!(f >= last && f < 1.0);
            last = f;
        }
    }

    #[test]
    fn an_earlier_run_gives_an_estimate_right_away() {
        let mut p = Pace::new(vec![(GB, Some(120.0)), (GB, Some(60.0))]);
        assert!((p.left(0.0).unwrap() - 180.0).abs() < 0.1);
        assert_eq!(p.game_done(100.0), 100.0);
        assert!(p.done(100.0) > 0.5);
    }

    #[test]
    fn the_first_game_sets_the_pace_for_the_rest() {
        // Three times slower than the rough guess.
        let mut p = Pace::new(vec![(15 * GB, None), (15 * GB, None)]);
        p.game_done(315.0);
        assert!((p.left(315.0).unwrap() - 315.0).abs() < 0.1);
        p.step(0, 10, 315.0);
        p.step(5, 10, 315.0 + 157.5);
        assert!((p.left(315.0 + 157.5).unwrap() - 157.5).abs() < 2.0);
    }

    #[test]
    fn times_are_worded_roughly() {
        assert_eq!(left_text(20.0), "Less than a minute left");
        assert_eq!(left_text(170.0), "About 3 minutes left");
        assert_eq!(left_text(7300.0), "About 2 hours left");
        assert_eq!(clock(75.0), "1:15");
    }
}

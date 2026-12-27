//! How far a run is and how long it still takes.
//!
//! Games report their own steps, but many work in several rounds that each start from zero.
//! So the time comes from two sources: the current round, and how long the same game took
//! last time. Times are seconds since the run started.

use std::collections::HashMap;
use std::path::PathBuf;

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
    /// A rough guess for what this game still needs after the current round.
    ahead: f64,
    /// The game itself says how far all of its work is, so its speed can be trusted early.
    sure: bool,
    /// When the run is expected to end, evened out so the text doesn't jump around.
    end: Option<f64>,
    asked: f64,
}

impl Pace {
    /// Per game: a rough guess of how long it takes, and how long it took before.
    pub fn new(games: Vec<(f64, Option<f64>)>) -> Self {
        let games = games
            .into_iter()
            .map(|(guess, before)| Guess {
                secs: before.unwrap_or(guess).max(1.0),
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
            ahead: 0.0,
            sure: false,
            end: None,
            asked: 0.0,
        }
    }

    pub fn step(&mut self, step: u64, steps: u64, now: f64) {
        if steps != self.steps || step < self.step || step == 0 {
            self.round_began = now;
        }
        (self.step, self.steps) = (step, steps);
    }

    /// How far the whole game is (0 to 1), going by how long each part takes.
    pub fn whole(&mut self, part: f64, now: f64) {
        self.step((part.clamp(0.0, 1.0) * 100_000.0) as u64, 100_000, now);
        (self.ahead, self.sure) = (0.0, true);
    }

    pub fn ahead(&mut self, secs: f64) {
        self.ahead = secs;
    }

    /// Returns how long the game took.
    pub fn game_done(&mut self, now: f64) -> f64 {
        let secs = now - self.began;
        if let Some(g) = self.games.get(self.index) {
            self.spent = (self.spent.0 + secs, self.spent.1 + g.secs);
        }
        self.index += 1;
        self.began = now;
        (self.step, self.steps, self.round_began, self.ahead, self.sure) = (0, 0, now, 0.0, false);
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
        let live = (part >= MIN_PART && took >= MIN_SECS).then(|| took * (1.0 - part) / part + self.ahead);
        // Without an earlier run, the games finished so far show how fast this PC is.
        let whole = if g.known {
            Some(g.secs)
        } else {
            (self.spent.1 > 0.0).then(|| g.secs * self.spent.0 / self.spent.1)
        };
        let old = whole.map(|s| s - (now - self.began)).filter(|s| *s > 0.0);
        match (live, old) {
            (Some(l), Some(o)) => {
                let trust = if self.sure { (part * 5.0).min(1.0) } else { part };
                Some(l * trust + o * (1.0 - trust))
            }
            // Longer than expected, or between two rounds: go by the rough guess for what is left.
            (l, o) => l.or(o).or((whole.is_some() || self.end.is_some()).then_some(self.ahead)),
        }
    }

    /// Seconds left for this game and for the whole run, or None with nothing to go by.
    pub fn left(&mut self, now: f64) -> Option<(f64, f64)> {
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
        let all = (end - now).max(0.0);
        Some(((all - later).max(0.0), all))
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

    fn all(p: &mut Pace, now: f64) -> f64 {
        p.left(now).unwrap().1
    }

    #[test]
    fn a_time_once_shown_does_not_go_away() {
        let mut p = Pace::new(vec![(10.0, None), (10.0, None)]);
        p.game_done(10.0);
        assert!(p.left(12.0).is_some());
        p.step(0, 0, 25.0);
        assert!(p.left(25.0).is_some());
    }

    #[test]
    fn steady_work_is_estimated_from_its_speed() {
        let mut p = Pace::new(vec![(12.0, None)]);
        p.step(0, 100, 0.0);
        assert_eq!(p.left(1.0), None);
        for t in 1..=50 {
            p.step(t, 100, t as f64);
            p.left(t as f64);
        }
        let left = all(&mut p, 50.0);
        assert!((left - 50.0).abs() < 3.0, "{left}");
    }

    #[test]
    fn work_after_this_round_counts_too() {
        let mut p = Pace::new(vec![(100.0, None)]);
        p.step(0, 100, 0.0);
        p.ahead(30.0);
        p.step(50, 100, 10.0);
        assert!((all(&mut p, 10.0) - 40.0).abs() < 0.1);
    }

    #[test]
    fn a_slow_last_part_is_counted_from_the_start() {
        // An earlier run was much shorter, because it had less to do.
        let mut p = Pace::new(vec![(100.0, Some(60.0))]);
        for t in 1..=300 {
            p.whole(t as f64 / 600.0, t as f64);
            p.left(t as f64);
        }
        let left = all(&mut p, 300.0);
        assert!((left - 300.0).abs() < 5.0, "{left}");
    }

    #[test]
    fn an_earlier_run_gives_an_estimate_right_away() {
        let mut p = Pace::new(vec![(12.0, Some(120.0)), (12.0, Some(60.0))]);
        assert_eq!(p.left(0.0), Some((120.0, 180.0)));
        assert_eq!(p.game_done(100.0), 100.0);
        assert!(all(&mut p, 100.0) < 180.0);
    }

    #[test]
    fn the_first_game_sets_the_pace_for_the_rest() {
        // Three times slower than the rough guess.
        let mut p = Pace::new(vec![(105.0, None), (105.0, None)]);
        p.game_done(315.0);
        assert!((all(&mut p, 315.0) - 315.0).abs() < 0.1);
        p.step(0, 10, 315.0);
        p.step(5, 10, 315.0 + 157.5);
        assert!((all(&mut p, 315.0 + 157.5) - 157.5).abs() < 2.0);
    }

    #[test]
    fn times_are_worded_roughly() {
        assert_eq!(left_text(20.0), "Less than a minute left");
        assert_eq!(left_text(170.0), "About 3 minutes left");
        assert_eq!(left_text(7300.0), "About 2 hours left");
        assert_eq!(clock(75.0), "1:15");
    }
}

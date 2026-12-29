//! A run of the worker over one or more games, and what came of it.

use crate::backend::{Finished, GameFull, Progress};
use crate::friendly::{size, step, takes_long, wording};
use crate::pace::{Pace, Times};
use crate::questions::{brief, past};
use crate::{gain, Note};
use std::collections::{BTreeSet, HashMap};
use std::time::Instant;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum JobKind {
    Slim,
    Undo,
    RemoveCopy,
    Redownload,
    SteamSetup,
}

impl JobKind {
    /// Over in a moment, so the page stays open.
    pub fn in_background(self) -> bool {
        !matches!(self, JobKind::Slim | JobKind::Undo)
    }
}

/// Disk use of one game: the game itself, and its safety copy.
#[derive(Debug, Clone, Copy, Default)]
pub struct Usage {
    pub game: u64,
    pub copy: u64,
}

/// One change to a game.
pub struct Step {
    pub id: String,
    pub name: String,
    pub bytes: u64,
    /// A rough guess, to weigh the steps against each other.
    secs: f64,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum State {
    Waiting,
    /// How far it is, if that is known.
    Now(Option<f32>),
    Done,
}

/// One game in a run.
pub struct Run {
    pub id: String,
    pub name: String,
    pub steps: Vec<Step>,
    /// How much will be freed or put back.
    pub bytes: u64,
    pub before: Usage,
    /// Names and sizes of what goes.
    gone: Vec<(String, u64)>,
    brief: Vec<(&'static str, String)>,
    pub result: Option<GameResult>,
}

#[derive(Clone)]
pub struct GameResult {
    pub id: String,
    pub name: String,
    pub before: Usage,
    pub after: Usage,
    pub gone: Vec<(String, u64)>,
    /// What went, in a line or two.
    pub brief: Vec<(&'static str, String)>,
    pub error: Option<String>,
}

const BYTES_PER_SEC: f64 = 150e6;
/// Every texture has to be read and written again.
const TEXTURE_BYTES_PER_SEC: f64 = 25e6;

impl Run {
    pub fn new(kind: JobKind, g: &GameFull, picked: &[String]) -> Self {
        let going: BTreeSet<String> = picked.iter().cloned().collect();
        let options: Vec<_> = g.options.iter().filter(|o| going.contains(&o.id)).collect();
        let steps = options.iter().map(|o| Step {
            id: o.id.clone(),
            name: step(&g.id, o),
            bytes: o.size_bytes,
            secs: 1.0
                + o.size_bytes as f64
                    / if takes_long(&o.id) { TEXTURE_BYTES_PER_SEC } else { BYTES_PER_SEC },
        });
        Self {
            id: g.id.clone(),
            name: g.name.clone(),
            steps: steps.collect(),
            bytes: if kind == JobKind::Slim { gain(g, &going) } else { g.backup_bytes },
            before: Usage { game: g.total_bytes, copy: g.backup_bytes },
            gone: options.iter().map(|o| (wording(&g.id, o).title, o.size_bytes)).collect(),
            brief: past(brief(&g.id, options.into_iter())),
            result: None,
        }
    }

    fn secs(&self) -> f64 {
        if self.steps.is_empty() {
            self.bytes as f64 / BYTES_PER_SEC + 5.0
        } else {
            self.steps.iter().map(|s| s.secs).sum::<f64>() + 5.0
        }
    }

    pub fn freed(&self) -> u64 {
        self.result.as_ref().map_or(0, GameResult::freed)
    }

    pub fn held(&self) -> u64 {
        self.result.as_ref().map_or(0, GameResult::held)
    }
}

impl GameResult {
    pub fn freed(&self) -> u64 {
        (self.before.game + self.before.copy).saturating_sub(self.after.game + self.after.copy)
    }
    pub fn held(&self) -> u64 {
        self.after.copy.saturating_sub(self.before.copy)
    }
}

pub struct Job {
    pub kind: JobKind,
    pub games: Vec<Run>,
    pub index: usize,
    pub at: Progress,
    pub keep_copy: bool,
    pub began: Instant,
    pub pace: Pace,
    /// How far the current game is. Never goes back.
    best: f64,
}

impl Job {
    pub fn new(kind: JobKind, games: Vec<Run>, keep_copy: bool, times: &Times) -> Self {
        let guesses = games.iter().map(|r| (r.secs(), times.get(&time_key(kind, r), r.bytes)));
        Self {
            pace: Pace::new(guesses.collect()),
            kind,
            games,
            index: 0,
            at: Progress::default(),
            keep_copy,
            began: Instant::now(),
            best: 0.0,
        }
    }

    pub fn now(&self) -> f64 {
        self.began.elapsed().as_secs_f64()
    }

    pub fn step(&mut self, index: usize, at: Progress) {
        self.index = index.min(self.games.len() - 1);
        let now = self.now();
        if at.now != self.at.now {
            let later = |s: &&Step| !at.now.contains(&s.id) && !at.done.contains(&s.id);
            let steps = &self.games[self.index].steps;
            self.pace.ahead(steps.iter().filter(later).map(|s| s.secs).sum());
        }
        match (at.whole, at.part) {
            (Some(p), _) => self.pace.whole(p, now),
            (_, Some(p)) => self.pace.step((p * 1000.0) as u64, 1000, now),
            _ => self.pace.step(at.current, at.total, now),
        }
        let detail = if at.message.is_empty() && at.now == self.at.now {
            std::mem::take(&mut self.at.message)
        } else {
            at.message.clone()
        };
        self.at = Progress { message: detail, ..at };
        self.best = self.best.max(self.reached());
    }

    /// How far the changes being made right now are.
    fn part(&self) -> Option<f64> {
        let count = || (self.at.total > 1).then(|| self.at.current as f64 / self.at.total as f64);
        self.at.part.or_else(count).map(|p| p.clamp(0.0, 1.0))
    }

    fn reached(&self) -> f64 {
        if let Some(p) = self.at.whole {
            return 0.02 + 0.96 * p.clamp(0.0, 1.0);
        }
        let part = self.part().unwrap_or(0.0);
        let steps = &self.games[self.index].steps;
        let all: f64 = steps.iter().map(|s| s.secs).sum();
        if all == 0.0 {
            return part * 0.99;
        }
        // Checking the files before and after takes a moment too.
        if self.at.now.is_empty() && self.at.done.is_empty() {
            return part * 0.02;
        }
        let past: f64 = steps
            .iter()
            .map(|s| match self.state(&s.id) {
                State::Done => s.secs,
                State::Now(p) => s.secs * p.unwrap_or(0.0) as f64,
                State::Waiting => 0.0,
            })
            .sum();
        0.02 + 0.96 * past / all
    }

    pub fn done(&self) -> f32 {
        self.best as f32
    }

    /// The same for all games together.
    pub fn all_done(&self) -> f32 {
        let all: f64 = self.games.iter().map(Run::secs).sum();
        let past: f64 = self.games[..self.index].iter().map(Run::secs).sum();
        let last = self.games[self.index].result.is_some();
        let here = if last { 1.0 } else { self.best };
        ((past + self.games[self.index].secs() * here) / all) as f32
    }

    pub fn state(&self, id: &str) -> State {
        let has = |list: &[String]| list.iter().any(|i| i == id);
        if has(&self.at.now) {
            State::Now(self.part().map(|p| p as f32))
        } else if has(&self.at.done) {
            State::Done
        } else {
            State::Waiting
        }
    }

    /// The steps of the current game as they are shown: name, size and state.
    pub fn shown_steps(&self) -> Vec<(String, u64, State)> {
        let steps = &self.games[self.index].steps;
        let (now, part) = (State::Now(self.part().map(|p| p as f32)), self.part());
        let first = |begun: bool, name: &str| {
            (name.to_string(), 0, if begun { State::Done } else { State::Now(None) })
        };
        if self.kind == JobKind::Undo {
            let begun = self.at.total > 1;
            let full = part.is_some_and(|p| p >= 1.0);
            let copy = match (begun, full) {
                (false, _) => State::Waiting,
                (_, true) => State::Done,
                _ => now,
            };
            let end = if full { State::Now(None) } else { State::Waiting };
            return vec![
                first(begun, "Check the safety copy"),
                ("Put the original files back".to_string(), self.games[self.index].bytes, copy),
                ("Finish up".to_string(), 0, end),
            ];
        }
        let begun = !self.at.now.is_empty() || !self.at.done.is_empty();
        let mut out = vec![first(begun, "Check the game files")];
        out.extend(steps.iter().map(|s| (s.name.clone(), s.bytes, self.state(&s.id))));
        let end = if begun && self.at.now.is_empty() { State::Now(None) } else { State::Waiting };
        out.push(("Finish up".to_string(), 0, end));
        out
    }

    /// Freed, set aside or put back so far, by all games.
    pub fn so_far(&self) -> u64 {
        let run = &self.games[self.index];
        let before = self.games[..self.index].iter().map(|r| if self.keep_copy { r.held() } else { r.freed() });
        let before: u64 = before.sum();
        if run.result.is_some() {
            return before + if self.keep_copy { run.held() } else { run.freed() };
        }
        let here = match self.kind {
            JobKind::Undo => self.part().unwrap_or(0.0) * run.bytes as f64,
            _ => run
                .steps
                .iter()
                .map(|s| match self.state(&s.id) {
                    State::Done => s.bytes as f64,
                    State::Now(p) => s.bytes as f64 * p.unwrap_or(0.0) as f64,
                    State::Waiting => 0.0,
                })
                .sum(),
        };
        before + (here as u64).min(run.bytes)
    }

    /// Notes what one game came to, and updates the library to match.
    pub fn game_done(
        &mut self,
        index: usize,
        res: Result<Finished, String>,
        games: &mut [GameFull],
        times: &mut Times,
    ) {
        let secs = self.pace.game_done(self.now());
        let kind = self.kind;
        (self.at, self.best) = (Progress::default(), 0.0);
        let next = (index + 1).min(self.games.len() - 1);
        self.index = next;
        let Some(run) = self.games.get_mut(index) else { return };
        let mut result = GameResult {
            id: run.id.clone(),
            name: run.name.clone(),
            before: run.before,
            after: run.before,
            gone: std::mem::take(&mut run.gone),
            brief: std::mem::take(&mut run.brief),
            error: None,
        };
        match res {
            // The worker reports "No ... backup found" as a success.
            Ok(f) if kind == JobKind::Undo && f.summary.starts_with("No ") => {
                result.error = Some(f.summary);
            }
            Ok(f) => {
                result.before = Usage { game: f.old_total_bytes, copy: f.old_backup_bytes };
                result.after = Usage { game: f.new_total_bytes, copy: f.backup_bytes };
                if let Some(g) = games.iter_mut().find(|g| g.id == run.id) {
                    // Some games count only their main archive, so carry over the difference.
                    g.total_bytes =
                        (g.total_bytes + f.new_total_bytes).saturating_sub(f.old_total_bytes);
                    (g.has_backup, g.backup_bytes) = (f.has_backup, f.backup_bytes);
                    if kind == JobKind::Slim {
                        let went = |id: &str| run.steps.iter().any(|s| s.id == id);
                        g.options.retain(|o| !went(&o.id));
                        (g.updated, g.outdated_backup_bytes) = (false, 0);
                        // Steam can still know about it from before, but only a restart makes sure.
                        g.launch_options_applied = g.launch_options_note.is_empty();
                        g.last_options.extend(run.steps.iter().map(|s| s.id.clone()));
                    }
                }
                if !kind.in_background() && run.bytes > 0 {
                    times.put(time_key(kind, run), secs, run.bytes);
                }
            }
            Err(e) => result.error = Some(e),
        }
        run.result = Some(result);
    }

    pub fn finish(self) -> Outcome {
        Outcome {
            kind: self.kind,
            secs: self.now(),
            keep_copy: self.keep_copy,
            games: self.games.into_iter().filter_map(|r| r.result).collect(),
        }
    }
}

/// Shrinking textures takes far longer than the rest, so runs with and without it are told apart.
fn time_key(kind: JobKind, run: &Run) -> String {
    let mut slow: Vec<&str> = run.steps.iter().map(|s| s.id.as_str()).filter(|id| takes_long(id)).collect();
    slow.sort();
    match kind {
        JobKind::Slim => format!("Trim:{}:{}", run.id, slow.join("+")),
        _ => format!("{kind:?}:{}", run.id),
    }
}

pub struct Outcome {
    pub kind: JobKind,
    pub secs: f64,
    pub keep_copy: bool,
    pub games: Vec<GameResult>,
}

impl Outcome {
    pub fn before(&self) -> u64 {
        self.games.iter().map(|g| g.before.game).sum()
    }
    pub fn after(&self) -> u64 {
        self.games.iter().map(|g| g.after.game).sum()
    }
    pub fn freed(&self) -> u64 {
        self.games.iter().map(GameResult::freed).sum()
    }
    pub fn held(&self) -> u64 {
        self.games.iter().map(GameResult::held).sum()
    }
    pub fn failed(&self) -> usize {
        self.games.iter().filter(|g| g.error.is_some()).count()
    }

    /// One line for something that was done in the background.
    pub fn note(&self) -> Note {
        let name = self.games.first().map(|g| g.name.as_str()).unwrap_or_default();
        if let Some(e) = self.games.iter().find_map(|g| g.error.as_ref()) {
            let what = match self.kind {
                JobKind::RemoveCopy => "Couldn't remove everything. Close the game if it's running, then try again.",
                JobKind::SteamSetup => "Steam wasn't changed.",
                _ => "Couldn't open Steam. Start it yourself, then try again.",
            };
            return Note { text: format!("{what} ({})", e.trim_end_matches('.')), bad: true };
        }
        let text = match self.kind {
            JobKind::RemoveCopy if self.games.len() > 1 => {
                format!("{} safety copies removed. You freed {}.", self.games.len(), size(self.freed()))
            }
            JobKind::RemoveCopy => format!("Safety copy removed. You freed {}.", size(self.freed())),
            JobKind::SteamSetup => "Steam is ready. Everything you trimmed starts with the right setting.".to_string(),
            _ => format!("Steam is checking {name} and downloads what's missing. Once it's done, press Check again."),
        };
        Note { text, bad: false }
    }
}

/// Changes by name, with the ones that share a name added up.
pub fn merged(list: &[(String, u64)]) -> Vec<(String, u64)> {
    let mut at: HashMap<&str, usize> = HashMap::new();
    let mut out: Vec<(String, u64)> = Vec::new();
    for (name, bytes) in list {
        match at.get(name.as_str()) {
            Some(i) => out[*i].1 += bytes,
            None => {
                at.insert(name, out.len());
                out.push((name.clone(), *bytes));
            }
        }
    }
    out.sort_by(|a, b| b.1.cmp(&a.1));
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn job(ids: &[(&str, u64)]) -> Job {
        let steps = ids.iter().map(|(id, gb)| Step {
            id: id.to_string(),
            name: id.to_string(),
            bytes: gb * 1_000_000_000,
            secs: *gb as f64,
        });
        let run = Run {
            id: "x".into(),
            name: "X".into(),
            steps: steps.collect(),
            bytes: ids.iter().map(|i| i.1).sum::<u64>() * 1_000_000_000,
            before: Usage::default(),
            gone: Vec::new(),
            brief: Vec::new(),
            result: None,
        };
        Job {
            pace: Pace::new(vec![(10.0, None)]),
            kind: JobKind::Slim,
            games: vec![run],
            index: 0,
            at: Progress::default(),
            keep_copy: false,
            began: Instant::now(),
            best: 0.0,
        }
    }

    fn at(now: &[&str], part: Option<f64>, done: &[&str]) -> Progress {
        let own = |l: &[&str]| l.iter().map(|s| s.to_string()).collect();
        Progress { now: own(now), part, done: own(done), ..Default::default() }
    }

    #[test]
    fn steps_go_from_waiting_to_done() {
        let mut j = job(&[("a", 6), ("b", 2)]);
        let states = |j: &Job| j.shown_steps().into_iter().map(|s| s.2).collect::<Vec<_>>();
        use State::*;
        assert_eq!(states(&j), [Now(None), Waiting, Waiting, Waiting]);
        j.step(0, at(&["a"], Some(0.5), &[]));
        assert_eq!(states(&j), [Done, Now(Some(0.5)), Waiting, Waiting]);
        assert_eq!(j.so_far(), 3_000_000_000);
        j.step(0, at(&["b"], None, &["a"]));
        assert_eq!(states(&j), [Done, Done, Now(None), Waiting]);
        j.step(0, at(&[], None, &["a", "b"]));
        assert_eq!(states(&j), [Done, Done, Done, Now(None)]);
        assert_eq!(j.so_far(), 8_000_000_000);
    }

    #[test]
    fn the_bar_never_goes_back() {
        let mut j = job(&[("a", 6), ("b", 2)]);
        let mut last = 0.0;
        let rounds = [at(&["a"], Some(0.9), &[]), at(&["a"], Some(0.1), &[]), at(&["b"], None, &["a"]), at(&[], None, &["a", "b"])];
        for p in rounds {
            j.step(0, p);
            assert!(j.done() >= last && j.done() < 1.0);
            last = j.done();
        }
    }

    #[test]
    fn changes_with_one_name_are_added_up() {
        let list = [("A".to_string(), 1), ("B".to_string(), 5), ("A".to_string(), 2)];
        assert_eq!(merged(&list), [("B".to_string(), 5), ("A".to_string(), 3)]);
    }
}

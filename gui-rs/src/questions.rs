//! What the player wants to keep.
//!
//! Every option a game offers belongs to one or more topics, and each question settles
//! one topic for all games at once. A new option only needs a line in `topics`; without one
//! it is offered separately, on its own game's page.

use crate::backend::{GameFull, SlimOption};
use crate::friendly::{is_eng_voice, is_jpn_voice, mid_sentence, shrunk, wording};
use std::collections::{BTreeMap, BTreeSet};
use std::path::PathBuf;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Topic {
    Story,
    SideModes,
    Extras,
    MoveClips,
    Music,
    Voices,
    Language,
    Detail,
}

pub struct Question {
    pub topic: Topic,
    /// Name in the saved answers file. Don't change it.
    key: &'static str,
    pub title: &'static str,
    pub detail: &'static str,
    /// The first one keeps everything.
    pub choices: &'static [&'static str],
    /// The same choices in the saved answers file. Don't change these either.
    saved: &'static [&'static str],
    suggested: usize,
}

const KEEP: &[&str] = &["Keep", "Remove"];
const YES: &[&str] = &["Yes", "No"];

pub const QUESTIONS: [Question; 8] = [
    Question {
        topic: Topic::Story,
        key: "story",
        title: "Single player",
        detail: "Story mode, arcade mode, cutscenes and endings",
        choices: KEEP,
        saved: YES,
        suggested: 1,
    },
    Question {
        topic: Topic::SideModes,
        key: "side_modes",
        title: "Extra game modes",
        detail: "Grand Bruise, figure studios and World Tour music",
        choices: KEEP,
        saved: YES,
        suggested: 0,
    },
    Question {
        topic: Topic::Extras,
        key: "extras",
        title: "Gallery and extras",
        detail: "Artwork, jukebox, museum and opening videos",
        choices: KEEP,
        saved: YES,
        suggested: 1,
    },
    Question {
        topic: Topic::MoveClips,
        key: "move_clips",
        title: "Move list videos",
        detail: "Short demo clips. The move list itself always stays",
        choices: KEEP,
        saved: YES,
        suggested: 1,
    },
    Question {
        topic: Topic::Music,
        key: "music",
        title: "Music",
        detail: "Fight and menu music. Voices and sound effects stay",
        choices: KEEP,
        saved: YES,
        suggested: 0,
    },
    Question {
        topic: Topic::Voices,
        key: "voices",
        title: "Voices",
        detail: "Any language you drop goes silent during fights",
        choices: &["Both", "English", "Japanese"],
        saved: &["Both", "English", "Japanese"],
        suggested: 0,
    },
    Question {
        topic: Topic::Language,
        key: "language",
        title: "Menu language",
        detail: "English removes the other text languages",
        choices: &["All", "English"],
        saved: &["Another", "English"],
        suggested: 1,
    },
    Question {
        topic: Topic::Detail,
        key: "detail",
        title: "Picture detail",
        detail: "Lower is a little softer on a 4K screen, and slower to trim",
        choices: &["Sharpest", "Balanced", "Smaller"],
        saved: &["Sharpest", "Balanced", "Smaller"],
        suggested: 1,
    },
];

/// What an option takes away. Empty means it costs the player nothing.
fn topics(game_id: &str, opt_id: &str) -> &'static [Topic] {
    use Topic::*;
    match (game_id, opt_id) {
        ("ggst", "tier_1" | "tier_2" | "tier_4") => &[Story],
        ("ggst", "tier_3") => &[SideModes],
        ("ggst", "tier_5") => &[Music],
        ("cotw", "movies") => &[Story, MoveClips],
        ("mbtl", "story_voices") => &[Story, Extras],
        ("bbtag" | "uni2" | "sfv", "movies") => &[Extras],
        ("tekken7", "movies_ui") => &[Story, SideModes, Extras],
        (_, "grand_bruise" | "figure" | "wt_music") => &[SideModes],
        (_, "story_gallery_art") => &[Story, Extras],
        (_, "story" | "story_arcade" | "story_art" | "story_voices" | "story_cutins") => &[Story],
        (_, "story_demos" | "movies" | "movies_story" | "movies_episodes") => &[Story],
        (_, "gallery" | "gallery_art" | "gallery_museum" | "movies_gallery") => &[Extras],
        (_, "movies_opening" | "sound_extras" | "digital_extras" | "shop") => &[Extras],
        (_, "old_music" | "endcards" | "ui_optional") => &[Extras],
        (_, "movies_cmd") => &[MoveClips],
        (_, "music_off") => &[Music],
        ("kofxv", "djs_music") => &[Music, Extras],
        ("kofxv", "gallery_audio") => &[Extras],
        ("ggst", "voice_kor") => &[Voices],
        (_, "unused_langs" | "l10n") => &[Language],
        (_, "resize_ui" | "resize_ui_bc1" | "stages" | "fighters") => &[Detail],
        (_, "mipdrop_stages" | "mipdrop_chara" | "mipdrop_textures" | "textures_1024") => &[Detail],
        (_, "optional_textures" | "mipdrop_chara_512") => &[Detail],
        (_, id) if is_eng_voice(id) || is_jpn_voice(id) => &[Voices],
        _ => &[],
    }
}

/// What happens to a game in a line or two, in the words of the questions: a label and a list.
pub fn brief<'a>(game_id: &str, picked: impl Iterator<Item = &'a SlimOption>) -> Vec<(&'static str, String)> {
    let (mut gone, mut smaller) = (Vec::<String>::new(), Vec::<String>::new());
    let mut packed = None;
    let mut topical: Vec<(usize, String)> = Vec::new();
    for o in picked {
        if o.id == "compact" {
            packed = shrunk(&o.id);
        } else if let Some(what) = shrunk(&o.id) {
            for part in what.split(" and ") {
                let name = match part {
                    "fighters" => "fighter textures",
                    "stages" => "stage textures",
                    other => other,
                };
                if !smaller.iter().any(|s| s == name) {
                    smaller.push(name.to_string());
                }
            }
        } else if topics(game_id, &o.id).is_empty() {
            gone.push(mid_sentence(&wording(game_id, o).title));
        } else {
            for t in topics(game_id, &o.id) {
                let at = QUESTIONS.iter().position(|q| q.topic == *t).unwrap_or(0);
                let name = match t {
                    Topic::Story => "single player",
                    Topic::SideModes => "extra modes",
                    Topic::Extras => "gallery and extras",
                    Topic::MoveClips => "move list videos",
                    Topic::Music => "music",
                    Topic::Voices if is_eng_voice(&o.id) => "English voices",
                    Topic::Voices if is_jpn_voice(&o.id) => "Japanese voices",
                    Topic::Voices => "Korean voices",
                    Topic::Language => "other languages",
                    Topic::Detail => "picture detail",
                };
                if !topical.iter().any(|x| x.1 == name) {
                    topical.push((at, name.to_string()));
                }
            }
        }
    }
    // In the order of the questions, whatever order the game lists them in.
    topical.sort_by_key(|x| x.0);
    let gone: Vec<_> = topical.into_iter().map(|x| x.1).chain(gone).collect();
    smaller.sort();
    smaller.extend(packed.map(str::to_string));
    let list = |names: Vec<String>| {
        let text = names.join(", ");
        let mut c = text.chars();
        c.next().map(|f| f.to_uppercase().collect::<String>() + c.as_str()).unwrap_or_default()
    };
    [("Removes", gone), ("Shrinks", smaller)]
        .into_iter()
        .filter(|l| !l.1.is_empty())
        .map(|(label, names)| (label, list(names)))
        .collect()
}

/// The same labels, once it is done.
pub fn past(brief: Vec<(&'static str, String)>) -> Vec<(&'static str, String)> {
    brief.into_iter().map(|(l, t)| (if l == "Removes" { "Removed" } else { "Shrunk" }, t)).collect()
}

/// The picked choice for each question, in the order of `QUESTIONS`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Answers([usize; QUESTIONS.len()]);

impl Default for Answers {
    /// Our suggestions.
    fn default() -> Self {
        Self(std::array::from_fn(|i| QUESTIONS[i].suggested))
    }
}

/// What the player wants differently for one game.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Own {
    pub topics: BTreeMap<usize, usize>,
    /// Options without a topic: whether each one goes.
    pub extras: BTreeMap<String, bool>,
}

impl Answers {
    pub fn get(&self, question: usize) -> usize {
        self.0[question]
    }

    pub fn set(&mut self, question: usize, choice: usize) {
        self.0[question] = choice;
    }

    /// These answers with one game's own ones in their place.
    pub fn with(&self, own: Option<&Own>) -> Self {
        let mut out = self.clone();
        for (q, choice) in own.iter().flat_map(|o| &o.topics) {
            out.0[*q] = *choice;
        }
        out
    }

    /// Whether this topic's answer removes the option. None leaves the recommendation.
    fn verdict(&self, topic: Topic, opt_id: &str) -> Option<bool> {
        let at = QUESTIONS.iter().position(|q| q.topic == topic)?;
        let choice = self.0[at];
        match topic {
            Topic::Voices => Some(match choice {
                1 => !is_eng_voice(opt_id),
                2 => !is_jpn_voice(opt_id),
                _ => false,
            }),
            Topic::Detail => match choice {
                0 => Some(false),
                1 => None,
                _ => Some(true),
            },
            _ => Some(choice == 1),
        }
    }

    /// An option that touches several topics only goes when none of them is wanted.
    pub fn removes(&self, game_id: &str, opt: &SlimOption) -> bool {
        let verdicts: Vec<_> = topics(game_id, &opt.id)
            .iter()
            .map(|t| self.verdict(*t, &opt.id))
            .collect();
        if verdicts.contains(&Some(false)) {
            false
        } else if verdicts.is_empty() || verdicts.contains(&None) {
            opt.default
        } else {
            true
        }
    }

    fn path() -> Option<PathBuf> {
        let dir = std::env::var_os("LOCALAPPDATA")?;
        Some(PathBuf::from(dir).join("FG-Slim").join("answers.json"))
    }

    pub fn load() -> Self {
        Self::path()
            .and_then(|p| std::fs::read_to_string(p).ok())
            .map(|text| Self::from_json(&text))
            .unwrap_or_default()
    }

    /// Failing to save only means our suggestions are back next time.
    pub fn save(&self) {
        let Some(path) = Self::path() else { return };
        if let Some(dir) = path.parent() {
            let _ = std::fs::create_dir_all(dir);
        }
        let _ = std::fs::write(path, self.to_json());
    }

    /// Stored by name, so reordering questions or choices keeps old answers right.
    fn to_json(&self) -> String {
        let map: serde_json::Map<String, serde_json::Value> = QUESTIONS
            .iter()
            .zip(&self.0)
            .map(|(q, a)| (q.key.to_string(), q.saved[*a].into()))
            .collect();
        serde_json::Value::Object(map).to_string()
    }

    fn from_json(text: &str) -> Self {
        let saved: serde_json::Value = serde_json::from_str(text).unwrap_or_default();
        let read = |q: &Question| {
            let picked = saved.get(q.key)?.as_str()?;
            q.saved.iter().position(|c| *c == picked)
        };
        Self(std::array::from_fn(|i| read(&QUESTIONS[i]).unwrap_or(QUESTIONS[i].suggested)))
    }
}

/// Options that no question is about, offered on the game's own page.
pub fn extras(g: &GameFull) -> impl Iterator<Item = &SlimOption> {
    g.options.iter().filter(|o| topics(&g.id, &o.id).is_empty())
}

/// The option's size as far as this topic goes. An option that belongs to several topics
/// is split between them, so the questions never add up to more than the real total.
fn share(game_id: &str, o: &SlimOption, topic: Topic) -> u64 {
    let all = topics(game_id, &o.id);
    if all.contains(&topic) {
        o.size_bytes / all.len() as u64
    } else {
        0
    }
}

/// How much of what goes (`ids`) from this game is down to one topic.
pub fn cut(g: &GameFull, ids: &BTreeSet<String>, topic: Topic) -> u64 {
    g.options
        .iter()
        .filter(|o| ids.contains(&o.id))
        .map(|o| share(&g.id, o, topic))
        .sum()
}

/// The most space a question can still decide over in this game.
pub fn at_stake(g: &GameFull, topic: Topic) -> u64 {
    let sum = |keep: fn(&str) -> bool| -> u64 {
        let going = g.options.iter().filter(|o| !keep(&o.id));
        going.map(|o| share(&g.id, o, topic)).sum()
    };
    // Either English or Japanese voices always stay.
    if topic == Topic::Voices {
        sum(is_eng_voice).max(sum(is_jpn_voice))
    } else {
        sum(|_| false)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_brief_uses_the_words_of_the_questions() {
        let opt = |id: &str| SlimOption {
            id: id.into(),
            label: String::new(),
            description: String::new(),
            default: true,
            aggressive: false,
            size_bytes: 1,
            count: 1,
        };
        let picked = ["music_off", "compact", "stages", "movies", "fighters", "voice_jpn"].map(opt);
        assert_eq!(brief("sf6", picked.iter()), [
            ("Removes", "Single player, music, Japanese voices".to_string()),
            ("Shrinks", "Fighter textures, stage textures, other files (no loss)".to_string()),
        ]);
        assert!(brief("sf6", [].iter()).is_empty());
        let tekken = ["movies_story", "padding", "replaced"].map(opt);
        assert_eq!(brief("tekken8", tekken.iter()), [(
            "Removes",
            "Single player, empty space in the game files, files left over from old updates".to_string(),
        )]);
    }

    /// Every option of every game: (game, option, recommended).
    const ALL: &[(&str, &str, bool)] = &[
        ("sfv", "movies", true),
        ("sfv", "story", true),
        ("sfv", "gallery", true),
        ("sfv", "shop", true),
        ("sfv", "mipdrop_stages", true),
        ("sfv", "mipdrop_chara", false),
        ("sfv", "mipdrop_chara_512", false),
        ("sfv", "music_off", false),
        ("ggst", "tier_1", true),
        ("ggst", "tier_2", true),
        ("ggst", "tier_3", true),
        ("ggst", "tier_4", true),
        ("ggst", "tier_5", false),
        ("ggst", "mipdrop_stages", true),
        ("ggst", "mipdrop_chara", false),
        ("ggst", "voice_eng", false),
        ("ggst", "voice_jpn", false),
        ("ggst", "voice_kor", false),
        ("gbvsr", "story", true),
        ("gbvsr", "movies_cmd", true),
        ("gbvsr", "movies_story", true),
        ("gbvsr", "grand_bruise", true),
        ("gbvsr", "figure", true),
        ("gbvsr", "ui_optional", true),
        ("gbvsr", "resize_ui", true),
        ("gbvsr", "resize_ui_bc1", false),
        ("gbvsr", "mipdrop_stages", true),
        ("gbvsr", "mipdrop_chara", false),
        ("gbvsr", "voice_eng", false),
        ("gbvsr", "voice_jpn", false),
        ("gbvsr", "music_off", false),
        ("usf4", "movies_story", true),
        ("usf4", "movies_opening", true),
        ("usf4", "voice_eng", false),
        ("usf4", "voice_jpn", false),
        ("usf4", "music_off", false),
        ("usf4", "unused_langs", true),
        ("usf4", "mipdrop_chara", false),
        ("p4au", "movies", true),
        ("p4au", "story_voices", true),
        ("p4au", "story_gallery_art", true),
        ("p4au", "voice_eng", false),
        ("p4au", "voice_jpn", false),
        ("p4au", "music_off", false),
        ("mbtl", "story_art", true),
        ("mbtl", "gallery_art", true),
        ("mbtl", "story_voices", true),
        ("mbtl", "unused_langs", true),
        ("mbtl", "movies", true),
        ("uni2", "gallery_art", true),
        ("uni2", "story_art", true),
        ("uni2", "story_voices", true),
        ("uni2", "unused_langs", true),
        ("uni2", "movies", true),
        ("uni2", "music_off", false),
        ("sf6", "movies", true),
        ("sf6", "movies_cmd", true),
        ("sf6", "old_music", true),
        ("sf6", "endcards", true),
        ("sf6", "wt_music", true),
        ("sf6", "stages", false),
        ("sf6", "fighters", false),
        ("sf6", "music_off", false),
        ("bbtag", "story_voices", true),
        ("bbtag", "story_gallery_art", true),
        ("bbtag", "movies", true),
        ("bbtag", "jp_voices", false),
        ("bbtag", "en_voices", false),
        ("bbtag", "music_off", false),
        ("bbcf", "story", true),
        ("bbcf", "story_arcade", true),
        ("bbcf", "movies", true),
        ("bbcf", "gallery", true),
        ("bbcf", "sound_extras", true),
        ("bbcf", "digital_extras", true),
        ("bbcf", "music_off", false),
        ("kofxv", "movies", true),
        ("kofxv", "optional_textures", true),
        ("kofxv", "djs_music", false),
        ("kofxv", "gallery_audio", false),
        ("kofxv", "music_off", false),
        ("tekken7", "movies_story", true),
        ("tekken7", "movies_gallery", true),
        ("tekken7", "gallery_art", true),
        ("tekken7", "movies_ui", false),
        ("tekken7", "music_off", false),
        ("tekken7", "textures_1024", false),
        ("cotw", "movies", true),
        ("cotw", "optional_textures", false),
        ("tekken8", "movies_story", true),
        ("tekken8", "movies_episodes", true),
        ("tekken8", "movies_gallery", true),
        ("tekken8", "textures_1024", false),
        ("tekken8", "music_off", false),
        ("sc6", "story_cutins", true),
        ("sc6", "movies", true),
        ("sc6", "story_demos", true),
        ("sc6", "gallery_museum", true),
        ("sc6", "mipdrop_textures", false),
        ("sc6", "voice_eng", false),
        ("sc6", "voice_jpn", false),
        ("sc6", "music_off", false),
        ("samsho", "movies", true),
        ("samsho", "l10n", false),
        ("samsho", "mipdrop_textures", false),
        ("samsho", "music_off", false),
    ];

    fn opt(id: &str, default: bool) -> SlimOption {
        SlimOption {
            id: id.into(),
            label: String::new(),
            description: String::new(),
            default,
            aggressive: true,
            size_bytes: 1,
            count: 1,
        }
    }

    fn answered(choices: [usize; 8]) -> Answers {
        Answers(choices)
    }

    #[test]
    fn every_option_has_a_question() {
        for (game, id, _) in ALL {
            assert!(!topics(game, id).is_empty(), "{game}/{id}");
        }
    }

    /// Extra game modes are the exception: our suggestion keeps them.
    #[test]
    fn suggestions_follow_the_scripts() {
        let a = Answers::default();
        let mut other = Vec::new();
        for (game, id, default) in ALL {
            let want = *default && !topics(game, id).contains(&Topic::SideModes);
            if a.removes(game, &opt(id, *default)) != want {
                other.push(format!("{game}/{id}"));
            }
        }
        // Small ones the scripts leave alone, that go along with the same thing in other games.
        assert_eq!(other, ["kofxv/gallery_audio", "samsho/l10n"]);
    }

    #[test]
    fn keeping_everything_removes_nothing_noticeable() {
        let keep = answered([0; 8]);
        for (game, id, default) in ALL {
            assert!(!keep.removes(game, &opt(id, *default)), "{game}/{id}");
        }
        // Free savings still happen.
        assert!(keep.removes("usf4", &opt("compact", true)));
        assert!(keep.removes("samsho", &opt("debug_pdbs", true)));
        assert!(keep.removes("sfv", &opt("shaders", true)));
    }

    /// Costumes, stages, lobbies and commentary only go when they are picked by hand.
    #[test]
    fn answers_never_remove_hand_picked_options() {
        let drop = answered([1, 1, 1, 1, 1, 1, 1, 2]);
        for (game, id) in [
            ("sfv", "alt_costumes"),
            ("sfv", "other_stages"),
            ("gbvsr", "lobbies"),
            ("gbvsr", "partner_navi"),
            ("tekken8", "textures_512"),
            ("sf6", "wt_chars"),
            ("sf6", "avatar"),
        ] {
            assert!(!drop.removes(game, &opt(id, false)), "{game}/{id}");
        }
    }

    #[test]
    fn wanting_nothing_removes_all_but_one_voice_language() {
        let drop = answered([1, 1, 1, 1, 1, 1, 1, 2]);
        for (game, id, default) in ALL {
            let got = drop.removes(game, &opt(id, *default));
            assert_eq!(got, !is_eng_voice(id), "{game}/{id}");
        }
    }

    #[test]
    fn shared_options_stay_if_either_topic_is_wanted() {
        let mut a = answered([1, 1, 0, 1, 1, 0, 1, 1]);
        assert!(!a.removes("p4au", &opt("story_gallery_art", true)));
        assert!(a.removes("p4au", &opt("story_voices", true)));
        a.set(2, 1);
        assert!(a.removes("p4au", &opt("story_gallery_art", true)));
    }

    #[test]
    fn questions_add_up_to_what_goes() {
        let sized = |id: &str, size_bytes| SlimOption { size_bytes, ..opt(id, true) };
        let mut g: GameFull = serde_json::from_str(
            r#"{"id":"p4au","name":"P","app_id":"1","installed":true,"game_dir":"",
                "launch_options_note":"","has_backup":false,"backup_bytes":0,"total_bytes":900}"#,
        )
        .unwrap();
        g.options = vec![
            sized("story_voices", 100),
            sized("story_gallery_art", 60),
            sized("voice_eng", 30),
            sized("voice_jpn", 40),
        ];
        let sum = |a: &Answers| -> u64 {
            let ids = crate::preset(&g, a);
            let total = crate::gain(&g, &ids);
            let parts: u64 = QUESTIONS.iter().map(|q| cut(&g, &ids, q.topic)).sum();
            assert_eq!(parts, total);
            for q in &QUESTIONS {
                assert!(cut(&g, &ids, q.topic) <= at_stake(&g, q.topic));
            }
            total
        };
        assert_eq!(sum(&answered([1, 1, 1, 1, 1, 1, 1, 2])), 200);
        // Keeping the extras also keeps the art shared with the story.
        assert_eq!(sum(&answered([1, 1, 0, 1, 1, 1, 1, 2])), 140);
        assert_eq!(sum(&answered([0; 8])), 0);
    }

    #[test]
    fn answers_survive_saving() {
        let a = answered([1, 0, 1, 0, 1, 2, 0, 2]);
        assert_eq!(Answers::from_json(&a.to_json()), a);
        assert_eq!(Answers::from_json("not json"), Answers::default());
        // Files from earlier versions may leave some questions open.
        let old = Answers::from_json(r#"{"story":"Yes","language":"Another"}"#);
        assert_eq!((old.get(0), old.get(6), old.get(2)), (0, 0, 1));
    }

    #[test]
    fn a_games_own_choices_win() {
        let own = Own { topics: BTreeMap::from([(4, 1)]), ..Default::default() };
        let a = Answers::default().with(Some(&own));
        assert!(a.removes("ggst", &opt("tier_5", false)));
        assert!(!Answers::default().with(None).removes("ggst", &opt("tier_5", false)));
    }
}

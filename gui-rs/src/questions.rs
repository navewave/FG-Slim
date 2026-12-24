//! The questionnaire on the front screen.
//!
//! Every option a game offers belongs to one or more topics, and each question settles
//! one topic for all games at once. An unanswered question leaves the worker's own
//! recommendation alone. A new option only needs a line in `topics`.

use crate::backend::{GameFull, SlimOption};
use crate::friendly::{is_eng_voice, is_jpn_voice};
use std::collections::BTreeSet;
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
    pub choices: &'static [&'static str],
}

pub const QUESTIONS: [Question; 8] = [
    Question {
        topic: Topic::Story,
        key: "story",
        title: "Do you play story or arcade?",
        detail: "Cutscenes, story art, story voices and character endings.",
        choices: &["Yes", "No"],
    },
    Question {
        topic: Topic::SideModes,
        key: "side_modes",
        title: "Do you play side modes?",
        detail: "World Tour, Battle Hub avatars, Grand Bruise and figure modes.",
        choices: &["Yes", "No"],
    },
    Question {
        topic: Topic::Extras,
        key: "extras",
        title: "Do you look at the extras?",
        detail: "Gallery, jukebox, museum, art books and opening videos.",
        choices: &["Yes", "No"],
    },
    Question {
        topic: Topic::MoveClips,
        key: "move_clips",
        title: "Do you use move list clips?",
        detail: "The little preview videos. The move list itself always stays.",
        choices: &["Yes", "No"],
    },
    Question {
        topic: Topic::Music,
        key: "music",
        title: "Do you want music and commentary?",
        detail: "Music during fights, and partner commentary.",
        choices: &["Yes", "No"],
    },
    Question {
        topic: Topic::Voices,
        key: "voices",
        title: "Which battle voices do you use?",
        detail: "The other language goes silent.",
        choices: &["Both", "English", "Japanese"],
    },
    Question {
        topic: Topic::Language,
        key: "language",
        title: "What language are your menus in?",
        detail: "With English, the other languages are removed.",
        choices: &["English", "Another"],
    },
    Question {
        topic: Topic::Detail,
        key: "detail",
        title: "How sharp should games look?",
        detail: "Smaller looks softer, mostly on a 4K screen.",
        choices: &["Sharpest", "Balanced", "Smaller"],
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
        (_, "grand_bruise" | "figure" | "wt_music" | "wt_chars" | "avatar") => &[SideModes],
        (_, "story_gallery_art") => &[Story, Extras],
        (_, "story" | "story_arcade" | "story_art" | "story_voices" | "story_cutins") => &[Story],
        (_, "story_demos" | "movies" | "movies_story" | "movies_episodes") => &[Story],
        (_, "gallery" | "gallery_art" | "gallery_museum" | "movies_gallery") => &[Extras],
        (_, "movies_opening" | "sound_extras" | "digital_extras" | "shop") => &[Extras],
        (_, "old_music" | "endcards" | "ui_optional") => &[Extras],
        (_, "movies_cmd") => &[MoveClips],
        (_, "partner_navi" | "music_off") => &[Music],
        (_, "unused_langs" | "l10n") => &[Language],
        (_, "resize_ui" | "resize_ui_bc1" | "stages" | "fighters") => &[Detail],
        (_, "mipdrop_stages" | "mipdrop_chara" | "mipdrop_textures" | "textures_1024") => &[Detail],
        (_, "optional_textures" | "mipdrop_chara_512") => &[Detail],
        (_, id) if is_eng_voice(id) || is_jpn_voice(id) => &[Voices],
        _ => &[],
    }
}

/// The picked choice for each question, in the order of `QUESTIONS`.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Answers([Option<usize>; QUESTIONS.len()]);

impl Answers {
    pub fn get(&self, question: usize) -> Option<usize> {
        self.0[question]
    }

    pub fn set(&mut self, question: usize, choice: usize) {
        self.0[question] = Some(choice);
    }

    pub fn count(&self) -> usize {
        self.0.iter().flatten().count()
    }

    pub fn complete(&self) -> bool {
        self.count() == QUESTIONS.len()
    }

    /// Whether this topic's answer removes the option. None leaves the recommendation.
    fn verdict(&self, topic: Topic, opt_id: &str) -> Option<bool> {
        let at = QUESTIONS.iter().position(|q| q.topic == topic)?;
        let choice = self.0[at]?;
        match topic {
            Topic::Voices => Some(match choice {
                1 => is_jpn_voice(opt_id),
                2 => is_eng_voice(opt_id),
                _ => false,
            }),
            Topic::Language => Some(choice == 0),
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

    /// Failing to save only means the questions are asked again next time.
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
            .filter_map(|(q, a)| Some((q.key.to_string(), q.choices[(*a)?].into())))
            .collect();
        serde_json::Value::Object(map).to_string()
    }

    fn from_json(text: &str) -> Self {
        let saved: serde_json::Value = serde_json::from_str(text).unwrap_or_default();
        Self(std::array::from_fn(|i| {
            let q = &QUESTIONS[i];
            let picked = saved.get(q.key)?.as_str()?;
            q.choices.iter().position(|c| *c == picked)
        }))
    }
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
    let sizes = g.options.iter().map(|o| share(&g.id, o, topic));
    // Only one of the two voice languages can go.
    if topic == Topic::Voices {
        sizes.max().unwrap_or(0)
    } else {
        sizes.sum()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
        ("gbvsr", "partner_navi", false),
        ("gbvsr", "voice_eng", false),
        ("gbvsr", "voice_jpn", false),
        ("gbvsr", "music_off", false),
        ("usf4", "movies_story", true),
        ("usf4", "movies_opening", true),
        ("usf4", "voice_eng", false),
        ("usf4", "voice_jpn", false),
        ("usf4", "music_off", false),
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
        ("sf6", "wt_chars", false),
        ("sf6", "avatar", false),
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
        ("kofxv", "music_off", false),
        ("tekken7", "movies_story", true),
        ("tekken7", "movies_gallery", true),
        ("tekken7", "gallery_art", true),
        ("tekken7", "movies_ui", false),
        ("tekken7", "music_off", false),
        ("tekken7", "textures_1024", false),
        ("cotw", "movies", true),
        ("tekken8", "movies_story", true),
        ("tekken8", "movies_episodes", true),
        ("tekken8", "movies_gallery", true),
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
        Answers(choices.map(Some))
    }

    #[test]
    fn every_option_has_a_question() {
        for (game, id, _) in ALL {
            assert!(!topics(game, id).is_empty(), "{game}/{id}");
        }
    }

    #[test]
    fn no_answers_means_recommended() {
        for (game, id, default) in ALL {
            let got = Answers::default().removes(game, &opt(id, *default));
            assert_eq!(got, *default, "{game}/{id}");
        }
    }

    #[test]
    fn keeping_everything_removes_nothing_noticeable() {
        let keep = answered([0, 0, 0, 0, 0, 0, 1, 0]);
        for (game, id, default) in ALL {
            assert!(!keep.removes(game, &opt(id, *default)), "{game}/{id}");
        }
        // Free savings still happen.
        assert!(keep.removes("usf4", &opt("compact", true)));
        assert!(keep.removes("samsho", &opt("debug_pdbs", true)));
        assert!(keep.removes("sfv", &opt("shaders", true)));
    }

    /// Costumes and stages only go when they are picked by hand.
    #[test]
    fn answers_never_remove_costumes_or_stages() {
        let drop = answered([1, 1, 1, 1, 1, 1, 0, 2]);
        for id in ["alt_costumes", "other_stages"] {
            assert!(!drop.removes("sfv", &opt(id, false)), "{id}");
        }
    }

    #[test]
    fn wanting_nothing_removes_all_but_one_voice_language() {
        let drop = answered([1, 1, 1, 1, 1, 1, 0, 2]);
        for (game, id, default) in ALL {
            let got = drop.removes(game, &opt(id, *default));
            assert_eq!(got, !is_eng_voice(id), "{game}/{id}");
        }
    }

    #[test]
    fn shared_options_stay_if_either_topic_is_wanted() {
        let mut a = answered([1, 1, 0, 1, 1, 0, 0, 1]);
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
        assert_eq!(sum(&answered([1, 1, 1, 1, 1, 1, 0, 2])), 200);
        // Keeping the extras also keeps the art shared with the story.
        assert_eq!(sum(&answered([1, 1, 0, 1, 1, 1, 0, 2])), 140);
        assert_eq!(sum(&answered([0, 0, 0, 0, 0, 0, 1, 0])), 0);
    }

    #[test]
    fn answers_survive_saving() {
        let mut a = answered([1, 0, 1, 0, 1, 2, 1, 2]);
        a.0[3] = None;
        assert_eq!(Answers::from_json(&a.to_json()), a);
        assert_eq!(Answers::from_json("not json"), Answers::default());
    }
}

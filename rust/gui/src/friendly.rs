//! Plain-language names for the technical options the Python worker reports.
//!
//! The worker's own label/description is used for any option not listed here, so a
//! newly added game works right away. Add a line below to give it friendlier wording.

use crate::backend::SlimOption;

pub struct Wording {
    pub title: String,
    pub effect: String,
}

pub fn wording(game_id: &str, opt: &SlimOption) -> Wording {
    match known(game_id, &opt.id) {
        Some((title, effect)) => Wording { title: title.to_string(), effect: effect.to_string() },
        None => Wording {
            title: without_verb(&opt.label),
            effect: opt.description.clone(),
        },
    }
}

/// The name of a change made earlier, when only its id is left.
pub fn title(game_id: &str, opt_id: &str) -> String {
    match known(game_id, opt_id) {
        Some((title, _)) => title.to_string(),
        None => "Other files".to_string(),
    }
}

fn known(game_id: &str, opt_id: &str) -> Option<(&'static str, &'static str)> {
    Some(match (game_id, opt_id) {
        // Story and side modes
        ("gbvsr", "story") => ("Story mode", "You won't be able to play the single-player story."),
        ("gbvsr", "grand_bruise") => ("Grand Bruise Legends", "You won't be able to play the avatar party mode. Online lobbies still work."),
        ("gbvsr", "lobbies") => ("Online lobbies", "Only do this if you only play ranked and casual. Opening a lobby or Grand Bruise will crash the game."),
        ("gbvsr", "figure") => ("Digital Figure Studio", "You won't be able to use the figure display mode."),
        ("ggst", "tier_1") => ("Story mode", "Story scenes lose their art, voices and effects."),
        ("ggst", "tier_2") => ("Videos", "Cutscenes show a short black screen instead."),
        ("ggst", "tier_3") => ("Digital Figure mode", "You won't be able to use the figure display mode."),
        ("ggst", "tier_4") => ("Arcade mode voices", "Conversations in Arcade mode go silent."),
        ("ggst", "tier_5") => ("Background music", "The game plays without music, including during fights."),
        ("bbcf", "story") => ("Story mode art and voices", "Story scenes lose their pictures and voices. The text stays."),
        ("bbcf", "story_arcade") => ("Arcade story art and voices", "Arcade story scenes lose their pictures and voices. The text stays."),

        // Videos
        ("sf6", "old_music") => ("Jukebox music", "Songs from older games go silent. Each stage and fighter keeps their own theme."),
        ("sf6", "endcards") => ("Old end cards", "These pictures show up black."),
        ("sf6", "wt_music") => ("World Tour music", "World Tour plays without music. Voices and sound effects stay."),
        ("sf6", "wt_chars") => ("World Tour characters", "People in World Tour show up black. Only pick this if you never play it."),
        ("sf6", "avatar") => ("Avatar clothing", "Avatars show up black, in the Battle Hub too."),
        ("sf6", "stages") => ("Smaller stage textures", "Backgrounds look a little softer, mostly on a 4K screen."),
        ("sf6", "fighters") => ("Smaller fighter textures", "Characters look a little softer, mostly up close or on a 4K screen."),
        ("sf6", "movies_cmd") => ("Move list and character clips", "The move list still works, without the little videos."),
        ("sf6", "movies") => ("Battle Hub, story and menu videos", "They show a black screen instead."),
        (_, "movies_cmd") => ("Move list preview clips", "The move list still works, without the little videos."),
        ("usf4", "movies_story") => ("Character intro and ending videos", "They show a black screen instead."),
        ("usf4", "movies_opening") => ("Opening, credits and logo videos", "They show a black screen instead."),
        ("tekken7", "movies_ui") => ("Opening and bowling videos", "They won't play. The menus keep their videos."),
        ("tekken7", "music_smaller") => ("Smaller music files", "Every song stays, stored a little less exactly. Hard to hear a difference."),
        ("sfv", "music_off") => ("Background music", "The game plays without music. Turn music off in the game's options too."),
        (_, "music_off") => ("Background music", "The game plays without music, including during fights. Voices and sound effects stay."),
        ("tekken7", "movies_story") => ("Story videos", "Story mode won't play properly."),
        ("tekken8", "movies_story") => ("Story videos", "Story mode won't play properly."),
        ("tekken8", "movies_episodes") => ("Character episode endings", "Each fighter's ending video won't play."),
        ("tekken8", "movies_gallery") => ("Gallery and Arcade Quest videos", "Videos in the gallery and Arcade Quest won't play."),
        (_, "movies_gallery") => ("Gallery videos", "Videos in the gallery won't play."),
        (_, "movies_story") => ("Story and opening videos", "They show a black screen instead."),
        ("cotw", "movies") => ("Story, arcade and move list videos", "They won't play. The opening video stays."),
        ("samsho", "movies") => ("Story and ending videos", "They won't play. The opening video stays."),
        ("sc6", "movies") => ("Story and promo videos", "They show a black screen instead."),
        ("bbtag" | "uni2", "movies") => ("Opening video", "It shows a black screen instead."),
        ("mbtl", "movies") => ("Opening and ending videos", "They show a black screen instead."),
        ("sfv", "movies") => ("Opening videos", "They show a black screen instead."),
        ("sfv", "story") => ("Story and arcade scenes", "Character stories, A Shadow Falls and arcade mode lose their pictures and sound, and may not play."),
        ("sfv", "shop") => ("Shop previews", "The shop still opens, without voice samples and item pictures."),
        ("sfv", "gallery") => ("Gallery art and music", "Full-size gallery pictures won't show, and the gallery and credits go silent."),
        ("sfv", "alt_costumes") => ("Alternate costumes", "Only do this if you play online through Polarity or Ember. Everyone shows up in their default costume and its colors."),
        ("sfv", "other_stages") => ("Every stage except Training", "Only do this if you play online through Polarity or Ember. The other stages disappear from the stage select."),
        (_, "movies") => ("Story and opening videos", "They show a black screen instead."),

        // Story and gallery extras
        ("mbtl", "story_art") => ("Story art and dialogue", "Story scenes won't display properly."),
        (_, "story_art") => ("Story character portraits", "Story scenes lose their character art."),
        ("mbtl", "story_voices") => ("Story and gallery voices", "Story scenes go silent. Battle voices stay."),
        ("bbtag" | "p4au", "story_voices") => ("Story voices and sounds", "Story scenes go silent. Battle voices stay."),
        (_, "story_voices") => ("Story and arcade voices", "Story scenes go silent. Battle voices stay."),
        (_, "story_gallery_art") => ("Story and gallery art", "Story scenes and the gallery show black pictures instead."),
        (_, "gallery" | "gallery_art") => ("Gallery art", "Pictures in the gallery won't show."),
        (_, "sound_extras") => ("Interviews and ending music", "Bonus interviews and ending songs won't play."),
        (_, "digital_extras") => ("Art book and soundtrack files", "Bonus files that sit next to the game."),

        ("sc6", "story_cutins") => ("Story cut-in art and DLC demos", "Some story scenes lose their pictures."),
        ("sc6", "story_demos") => ("Story voices and scenes", "Story scenes go silent or don't play. Battle voices stay."),
        ("sc6", "gallery_museum") => ("Museum art and classic music", "The museum loses its pictures, and music from older games won't play."),
        ("samsho", "debug_pdbs") => ("Leftover developer files", "The game never uses these."),

        // Languages and voices
        ("usf4", "unused_langs") => ("Unused menu languages", "English and Japanese stay. Leave this off if you play in another language."),
        ("samsho", "l10n") => ("Languages other than English", "Leave this off if you play in another language."),
        (_, "unused_langs") => ("Languages other than English", "Leave this off if you play in another language."),
        (_, "voice_eng" | "en_voices") => ("English battle voices", "Only pick this if you play with Japanese voices."),
        (_, "voice_jpn" | "jp_voices") => ("Japanese battle voices", "Only pick this if you play with English voices."),
        ("ggst", "voice_kor") => ("Korean battle voices", "Leave this off if you play with Korean voices."),
        ("kofxv", "djs_music") => ("DJ Station music", "Songs from older games go silent, also when picked for a match."),
        ("kofxv", "gallery_audio") => ("Gallery recordings", "Recordings in the gallery go silent."),
        (_, "partner_navi") => ("Partner commentary", "Your partner's commentary clips go silent."),

        // Same files, less space
        (_, "padding") => ("Empty space in the game files", "Nothing is lost, and the game stays the same."),
        (_, "replaced") => ("Files left over from old updates", "The game no longer reads these."),
        (_, "compact") => ("Pack files tighter", "Nothing is removed and the game looks and sounds the same."),
        ("bbtag", "compress_voices") => ("Smaller voice files", "Every line stays, stored the way the game stores its music. Hard to hear a difference."),

        ("sfv", "shaders") => ("Unused DirectX 10 files", "The game never loads these, and looks the same without them."),

        // Picture quality
        ("sfv", "mipdrop_chara_512") => ("Extra-low-detail fighters", "Goes further than lower-detail fighters. Rough in close-ups."),
        ("tekken8", "textures_512") => ("Extra-low-detail textures", "Goes further than lower-detail textures. Rough in close-ups."),
        ("tekken7" | "tekken8", "textures_1024") => ("Lower-detail textures", "Fighters and stages look a little softer in close-ups."),
        (_, "mipdrop_textures") => ("Lower-detail textures", "Fighters and stages look softer, mostly on a 4K screen."),
        (_, "ui_optional") => ("Journal, glossary and help pictures", "Some menu pages will have blank pictures."),
        (_, "resize_ui") => ("Smaller menu pictures", "Menu art is stored at half size. Slightly softer on a 4K screen."),
        (_, "resize_ui_bc1") => ("Extra-small menu pictures", "Squeezes the smaller menu art a bit further."),
        (_, "mipdrop_stages") => ("Lower-detail stages", "Backgrounds look softer, mostly on a 4K screen."),
        (_, "mipdrop_chara") => ("Lower-detail fighters", "Characters look softer, mostly on a 4K screen."),
        (_, "optional_textures") => ("Highest-detail textures", "The game uses the next size down. Mostly noticeable on a 4K screen."),

        _ => return None,
    })
}

/// "Remove Gallery Art" reads as "Gallery Art" next to a switch or in a list.
fn without_verb(label: &str) -> String {
    ["Remove ", "Stub ", "Silence ", "Blank ", "Halve ", "Sparse-Punch "]
        .iter()
        .find_map(|v| label.strip_prefix(v))
        .unwrap_or(label)
        .to_string()
}

/// Options that shrink something instead of removing it.
fn lowers_quality_of(opt_id: &str) -> Option<&'static str> {
    match opt_id {
        "resize_ui" | "resize_ui_bc1" => Some("menu pictures"),
        "mipdrop_stages" | "stages" => Some("stages"),
        "mipdrop_chara" | "mipdrop_chara_512" | "fighters" => Some("fighters"),
        "mipdrop_textures" | "optional_textures" | "textures_1024" | "textures_512" => Some("fighters and stages"),
        _ => None,
    }
}

/// Shrinking textures means reading and rewriting every one of them.
pub fn takes_long(opt_id: &str) -> bool {
    // These are separate files that only have to be removed.
    opt_id != "optional_textures" && lowers_quality_of(opt_id).is_some()
}

/// Nothing goes missing, it only takes less space.
pub fn shrinks(opt_id: &str) -> bool {
    matches!(opt_id, "compact" | "compress_voices" | "music_smaller")
        || lowers_quality_of(opt_id).is_some()
}

/// A change as a step in a list of things to do.
pub fn step(game_id: &str, opt: &SlimOption) -> String {
    match opt.id.as_str() {
        "compact" => "Pack files tighter".to_string(),
        "compress_voices" => "Store voices in less space".to_string(),
        "music_smaller" => "Store music in less space".to_string(),
        "textures_512" | "mipdrop_chara_512" => "Shrink textures further".to_string(),
        "resize_ui_bc1" => "Shrink menu pictures further".to_string(),
        "optional_textures" => "Remove the highest-detail textures".to_string(),
        id => match lowers_quality_of(id) {
            Some("menu pictures") => "Shrink menu pictures".to_string(),
            Some(what) => format!("Shrink textures of {what}"),
            None => {
                let title = wording(game_id, opt).title;
                let known = title != without_verb(&opt.label);
                format!("Remove {}", if known { mid_sentence(&title) } else { title })
            }
        },
    }
}

/// "Remove story videos" as "Removing story videos", for a step that is going on.
pub fn ongoing(step: &str) -> String {
    let (verb, rest) = step.split_once(' ').unwrap_or((step, ""));
    let verb = match verb {
        "Remove" => "Removing",
        "Shrink" => "Shrinking",
        "Pack" => "Packing",
        "Store" => "Storing",
        "Check" => "Checking",
        "Put" => "Putting",
        "Finish" => "Finishing",
        _ => return step.to_string(),
    };
    format!("{verb} {rest}")
}

/// Names joined as "A, B and C".
pub fn join(names: &[String]) -> String {
    match names {
        [] => String::new(),
        [one] => one.clone(),
        [rest @ .., last] => format!("{} and {last}", rest.join(", ")),
    }
}

/// Titles start with a capital; proper names keep it mid-sentence.
pub fn mid_sentence(title: &str) -> String {
    let first = title.split(' ').next().unwrap_or("");
    let proper = matches!(first, "English" | "Japanese" | "Korean" | "Arcade" | "Digital" | "Grand" | "World" | "Battle");
    let mut c = title.chars();
    match (c.next(), c.clone().next()) {
        (Some(a), Some(b)) if !proper && a.is_uppercase() && b.is_lowercase() => {
            a.to_lowercase().collect::<String>() + c.as_str()
        }
        _ => title.to_string(),
    }
}

/// What an option is about when it only makes something smaller.
pub fn shrunk(opt_id: &str) -> Option<&'static str> {
    match opt_id {
        "compact" => Some("other files (no loss)"),
        "compress_voices" => Some("voice files"),
        "music_smaller" => Some("music files"),
        id => lowers_quality_of(id),
    }
}

/// An option that only does something when another one is also picked.
pub fn requires(opt_id: &str) -> Option<&'static str> {
    (opt_id == "resize_ui_bc1").then_some("resize_ui")
}

pub fn is_eng_voice(id: &str) -> bool {
    matches!(id, "voice_eng" | "en_voices")
}

pub fn is_jpn_voice(id: &str) -> bool {
    matches!(id, "voice_jpn" | "jp_voices")
}

pub fn size(bytes: u64) -> String {
    let gb = bytes as f64 / 1e9;
    if gb >= 99.95 {
        format!("{gb:.0} GB")
    } else if gb >= 0.995 {
        format!("{gb:.1} GB")
    } else if bytes >= 1_000_000 {
        format!("{:.0} MB", bytes as f64 / 1e6)
    } else if bytes > 0 {
        "under 1 MB".to_string()
    } else {
        "0 MB".to_string()
    }
}

pub fn plural(n: usize, word: &str) -> String {
    format!("{n} {word}{}", if n == 1 { "" } else { "s" })
}

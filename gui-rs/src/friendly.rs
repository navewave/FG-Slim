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
    let (title, effect) = match (game_id, opt.id.as_str()) {
        // Story and side modes
        ("gbvsr", "story") => ("Story mode", "You won't be able to play the single-player story."),
        ("gbvsr", "grand_bruise") => ("Grand Bruise Legends", "You won't be able to play the avatar party mode."),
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
        ("sfv", "alt_costumes") => ("Alternate costumes", "Everyone keeps their default costume and its colors. Opponents in a removed costume show up in the default one."),
        ("sfv", "other_stages") => ("Every stage except Training", "The other stages disappear from the stage select."),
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
        ("samsho", "l10n") => ("Languages other than English", "Leave this off if you play in another language."),
        (_, "unused_langs") => ("Languages other than English", "Leave this off if you play in another language."),
        (_, "voice_eng" | "en_voices") => ("English battle voices", "Only pick this if you play with Japanese voices."),
        (_, "voice_jpn" | "jp_voices") => ("Japanese battle voices", "Only pick this if you play with English voices."),
        (_, "partner_navi") => ("Partner commentary", "Your partner's commentary clips go silent."),

        // Same files, less space
        (_, "compact") => ("Pack files tighter", "Nothing is removed and the game looks and sounds the same."),
        ("bbtag", "compress_voices") => ("Smaller voice files", "Every line stays, stored the way the game stores its music. Hard to hear a difference."),

        ("sfv", "shaders") => ("Unused DirectX 10 files", "The game never loads these, and looks the same without them."),

        // Picture quality
        ("sfv", "mipdrop_chara_512") => ("Extra-low-detail fighters", "Goes further than lower-detail fighters. Rough in close-ups."),
        ("tekken7", "textures_1024") => ("Lower-detail textures", "Fighters and stages look a little softer in close-ups."),
        (_, "mipdrop_textures") => ("Lower-detail textures", "Fighters and stages look softer, mostly on a 4K screen."),
        (_, "ui_optional") => ("Journal, glossary and help pictures", "Some menu pages will have blank pictures."),
        (_, "resize_ui") => ("Smaller menu pictures", "Menu art is stored at half size. Slightly softer on a 4K screen."),
        (_, "resize_ui_bc1") => ("Extra-small menu pictures", "Squeezes the smaller menu art a bit further."),
        (_, "mipdrop_stages") => ("Lower-detail stages", "Backgrounds look softer, mostly on a 4K screen."),
        (_, "mipdrop_chara") => ("Lower-detail fighters", "Characters look softer, mostly on a 4K screen."),
        (_, "optional_textures") => ("Highest-detail textures", "The game uses the next size down. Mostly noticeable on a 4K screen."),

        _ => {
            return Wording {
                title: without_verb(&opt.label),
                effect: opt.description.clone(),
            }
        }
    };
    Wording {
        title: title.to_string(),
        effect: effect.to_string(),
    }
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
        "mipdrop_textures" | "optional_textures" | "textures_1024" => Some("fighters and stages"),
        _ => None,
    }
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
fn mid_sentence(title: &str) -> String {
    let first = title.split(' ').next().unwrap_or("");
    let proper = matches!(first, "English" | "Japanese" | "Arcade" | "Digital" | "Grand" | "World" | "Battle");
    let mut c = title.chars();
    match (c.next(), c.clone().next()) {
        (Some(a), Some(b)) if !proper && a.is_uppercase() && b.is_lowercase() => {
            a.to_lowercase().collect::<String>() + c.as_str()
        }
        _ => title.to_string(),
    }
}

/// One or two sentences on what happens to a game.
pub fn summary<'a>(game_id: &str, picked: impl Iterator<Item = &'a SlimOption>) -> String {
    let (mut gone, mut softer) = (Vec::new(), Vec::<String>::new());
    let (mut packed, mut voices, mut music) = (false, false, false);
    for o in picked {
        if o.id == "compact" {
            packed = true;
            continue;
        }
        if o.id == "compress_voices" {
            voices = true;
            continue;
        }
        if o.id == "music_smaller" {
            music = true;
            continue;
        }
        match lowers_quality_of(&o.id) {
            Some(what) if softer.iter().any(|s| s == what) => {}
            Some(what) => softer.push(what.to_string()),
            None => {
                let title = wording(game_id, o).title;
                // Leave the worker's own wording alone; it may be a name.
                let known = title != without_verb(&o.label);
                gone.push(if known { mid_sentence(&title) } else { title });
            }
        }
    }
    let mut out = Vec::new();
    if !gone.is_empty() {
        out.push(format!("Removes {}.", join(&gone)));
    }
    if !softer.is_empty() {
        out.push(format!("Lowers detail on {}.", join(&softer)));
    }
    if voices {
        out.push("Stores battle voices in a smaller format.".to_string());
    }
    if music {
        out.push("Stores music in less space.".to_string());
    }
    if packed {
        out.push("Packs the remaining files tighter, with no change to the game.".to_string());
    }
    out.join(" ")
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

//! Colours, fonts and base egui style.

use eframe::egui::{
    self, Color32, FontData, FontDefinitions, FontFamily, FontId, Rounding, Stroke, TextStyle,
};
use std::cell::Cell;

const fn rgb(hex: u32) -> Color32 {
    Color32::from_rgb((hex >> 16) as u8, (hex >> 8) as u8, hex as u8)
}

pub const GROUND: Color32 = rgb(0x1e2023);
/// The bars along the top and bottom.
pub const EDGE: Color32 = rgb(0x191b1d);
pub const SIDE: Color32 = rgb(0x222427);
pub const PANEL: Color32 = rgb(0x26292c);
pub const RAISED: Color32 = rgb(0x2b2e32);
pub const HOVER: Color32 = rgb(0x4a5057);
pub const LINE: Color32 = rgb(0x383c41);
/// Sunken parts: the track of a progress bar or a switch between choices.
pub const WELL: Color32 = rgb(0x141618);

pub const TEXT: Color32 = rgb(0xf1f2f3);
pub const SOFT: Color32 = rgb(0xb3b8bf);
pub const DIM: Color32 = rgb(0x858b93);
pub const ACCENT: Color32 = rgb(0x82bbee);
/// Space that is or will be freed, in words.
pub const FREED: Color32 = rgb(0xa2cff5);
/// What goes, and the main action.
pub const BLUE: Color32 = rgb(0x2f77b8);
pub const BLUE_HI: Color32 = rgb(0x3985c9);
/// What stays, in a storage bar.
pub const STAYS: Color32 = rgb(0xb9bfc6);
/// The part of a storage bar that the choice under the pointer is about.
pub const SLICE: Color32 = rgb(0xcfe6fb);
pub const WARN: Color32 = rgb(0xe9c46a);

pub const R: f32 = 5.0;

thread_local! {
    static HANDHELD: Cell<bool> = const { Cell::new(false) };
}

/// Larger text and controls, for a small screen held in the hands.
pub fn handheld() -> bool {
    HANDHELD.get()
}

pub fn set_handheld(on: bool) {
    HANDHELD.set(on);
}

/// One size for a desktop screen, and one for a handheld.
pub fn sz(desktop: f32, small: f32) -> f32 {
    if handheld() { small } else { desktop }
}

pub fn body(size: f32) -> FontId {
    FontId::proportional(size)
}
pub fn semi(size: f32) -> FontId {
    FontId::new(size, FontFamily::Name("semi".into()))
}
pub fn bold(size: f32) -> FontId {
    FontId::new(size, FontFamily::Name("bold".into()))
}

fn install_fonts(ctx: &egui::Context) {
    let mut fonts = FontDefinitions::default();
    // For characters that Source Sans doesn't have.
    let fallback = fonts.families.get(&FontFamily::Proportional).cloned().unwrap_or_default();
    for (family, name, bytes) in [
        (
            FontFamily::Proportional,
            "regular",
            include_bytes!("../assets/fonts/SourceSans3-Regular.otf").as_slice(),
        ),
        (
            FontFamily::Name("semi".into()),
            "semibold",
            include_bytes!("../assets/fonts/SourceSans3-Semibold.otf").as_slice(),
        ),
        (
            FontFamily::Name("bold".into()),
            "bold",
            include_bytes!("../assets/fonts/SourceSans3-Bold.otf").as_slice(),
        ),
    ] {
        fonts.font_data.insert(name.to_owned(), FontData::from_static(bytes));
        let mut chain = fallback.clone();
        chain.insert(0, name.to_owned());
        fonts.families.insert(family, chain);
    }
    ctx.set_fonts(fonts);
}

/// Windows' own "Show animations" setting.
#[cfg(windows)]
fn animations_wanted() -> bool {
    #[link(name = "user32")]
    extern "system" {
        fn SystemParametersInfoW(action: u32, param: u32, out: *mut i32, update: u32) -> i32;
    }
    const SPI_GETCLIENTAREAANIMATION: u32 = 0x1042;
    let mut on = 1;
    // SAFETY: this action writes one BOOL to `out`.
    let ok = unsafe { SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, &mut on, 0) };
    ok == 0 || on != 0
}

#[cfg(not(windows))]
fn animations_wanted() -> bool {
    true
}

pub fn install(ctx: &egui::Context) {
    install_fonts(ctx);
    ctx.set_theme(egui::Theme::Dark);
    // About what a browser moves per wheel notch; the default is 40.
    ctx.options_mut(|o| o.line_scroll_speed = 100.0);
    ctx.style_mut(|s| {
        s.visuals = egui::Visuals::dark();
        s.visuals.panel_fill = GROUND;
        s.visuals.window_fill = PANEL;
        s.visuals.override_text_color = Some(TEXT);
        s.visuals.extreme_bg_color = EDGE;
        s.visuals.selection.bg_fill = BLUE;
        s.visuals.selection.stroke = Stroke::new(1.0_f32, TEXT);
        for w in [
            &mut s.visuals.widgets.inactive,
            &mut s.visuals.widgets.hovered,
            &mut s.visuals.widgets.active,
        ] {
            w.rounding = Rounding::same(3.0);
            w.bg_fill = HOVER;
        }
        // Short enough to never be waited for.
        s.animation_time = if animations_wanted() { 0.09 } else { 0.0 };
        s.text_styles.insert(TextStyle::Body, body(16.0));
        s.interaction.selectable_labels = false;
        s.spacing.item_spacing = egui::Vec2::ZERO;
        s.spacing.scroll = egui::style::ScrollStyle::floating();
        s.spacing.scroll.bar_width = 8.0;
        s.spacing.scroll.floating_width = 6.0;
        s.spacing.scroll.dormant_handle_opacity = 0.6;
        s.spacing.scroll.active_handle_opacity = 0.9;
    });
}

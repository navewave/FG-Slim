//! Colours, fonts and base egui style.

use eframe::egui::{
    self, Color32, FontData, FontDefinitions, FontFamily, FontId, Rounding, Stroke, TextStyle,
};

pub const GROUND: Color32 = Color32::from_rgb(35, 25, 46);
pub const BAR: Color32 = Color32::from_rgb(28, 19, 38);
pub const SURFACE: Color32 = Color32::from_rgb(49, 37, 63);
pub const RAISED: Color32 = Color32::from_rgb(66, 51, 83);
pub const HOVER: Color32 = Color32::from_rgb(82, 65, 101);
pub const LINE: Color32 = Color32::from_rgb(82, 66, 100);

pub const TEXT: Color32 = Color32::from_rgb(255, 248, 244);
pub const SOFT: Color32 = Color32::from_rgb(205, 191, 217);

/// Peach always means "space you can get back" or the main action.
pub const PEACH: Color32 = Color32::from_rgb(255, 171, 130);
pub const PEACH_HI: Color32 = Color32::from_rgb(255, 190, 156);
pub const INK: Color32 = Color32::from_rgb(47, 24, 38);
/// Mint always means "done" or "safe".
pub const MINT: Color32 = Color32::from_rgb(137, 226, 184);
/// Lilac is the part of a game that stays.
pub const LILAC: Color32 = Color32::from_rgb(150, 126, 178);
pub const ROSE: Color32 = Color32::from_rgb(255, 128, 150);

pub mod icon {
    pub const BACK: &str = "\u{E72B}";
    /// Not a glyph: buttons draw a turning ring for it.
    pub const BUSY: &str = "busy";
    pub const REFRESH: &str = "\u{E72C}";
    pub const CHECK: &str = "\u{E73E}";
    pub const UNDO: &str = "\u{E7A7}";
    pub const TRASH: &str = "\u{E74D}";
    pub const OPEN: &str = "\u{E8A7}";
    pub const GEAR: &str = "\u{E713}";
    pub const WARN: &str = "\u{E7BA}";
}

pub fn body(size: f32) -> FontId {
    FontId::proportional(size)
}
pub fn semi(size: f32) -> FontId {
    FontId::new(size, FontFamily::Name("semi".into()))
}
pub fn heavy(size: f32) -> FontId {
    FontId::new(size, FontFamily::Name("heavy".into()))
}
pub fn icons(size: f32) -> FontId {
    FontId::new(size, FontFamily::Name("icons".into()))
}

fn install_fonts(ctx: &egui::Context) {
    let mut fonts = FontDefinitions::default();
    let fallback = fonts
        .families
        .get(&FontFamily::Proportional)
        .cloned()
        .unwrap_or_default();
    let dir = std::env::var_os("WINDIR")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| r"C:\Windows".into())
        .join("Fonts");

    // Each family falls back to egui's built-in fonts when a Windows font is missing.
    for (family, file) in [
        (FontFamily::Proportional, "segoeui.ttf"),
        (FontFamily::Name("semi".into()), "seguisb.ttf"),
        (FontFamily::Name("heavy".into()), "seguibl.ttf"),
        (FontFamily::Name("icons".into()), "segmdl2.ttf"),
    ] {
        let mut chain = fallback.clone();
        if let Ok(bytes) = std::fs::read(dir.join(file)) {
            fonts
                .font_data
                .insert(file.to_owned(), FontData::from_owned(bytes));
            chain.insert(0, file.to_owned());
        }
        fonts.families.insert(family, chain);
    }
    ctx.set_fonts(fonts);
}

/// Windows' own "Show animations" setting.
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

pub fn install(ctx: &egui::Context) {
    install_fonts(ctx);
    ctx.set_theme(egui::Theme::Dark);
    // About what a browser moves per wheel notch; the default is 40.
    ctx.options_mut(|o| o.line_scroll_speed = 120.0);
    ctx.style_mut(|s| {
        s.visuals = egui::Visuals::dark();
        s.visuals.panel_fill = GROUND;
        s.visuals.window_fill = SURFACE;
        s.visuals.override_text_color = Some(TEXT);
        s.visuals.extreme_bg_color = BAR;
        s.visuals.selection.bg_fill = PEACH;
        s.visuals.selection.stroke = Stroke::new(1.0_f32, INK);
        for w in [
            &mut s.visuals.widgets.inactive,
            &mut s.visuals.widgets.hovered,
            &mut s.visuals.widgets.active,
        ] {
            w.rounding = Rounding::same(10.0);
            w.bg_fill = HOVER;
        }
        s.animation_time = if animations_wanted() { 0.12 } else { 0.0 };
        s.text_styles.insert(TextStyle::Body, body(15.0));
        s.text_styles.insert(TextStyle::Button, semi(15.0));
        s.interaction.selectable_labels = false;
        s.spacing.item_spacing = egui::vec2(8.0, 6.0);
        s.spacing.scroll = egui::style::ScrollStyle::floating();
        s.spacing.scroll.bar_width = 9.0;
        s.spacing.scroll.floating_width = 7.0;
        s.spacing.scroll.dormant_handle_opacity = 0.7;
        s.spacing.scroll.active_handle_opacity = 0.9;
    });
}

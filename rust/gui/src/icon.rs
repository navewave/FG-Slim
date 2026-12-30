//! The app icon: one storage bar, with the part that goes in blue.
//! Shared by the window and by build.rs, which puts it in the program file.

/// `size` by `size` pixels, four bytes (red, green, blue, alpha) each.
pub fn draw(size: usize) -> Vec<u8> {
    // Laid out on a 64 by 64 grid.
    let k = 64.0 / size as f32;
    // How much of a pixel lies in a rounded box.
    let inside = |x: f32, y: f32, l: f32, t: f32, r: f32, b: f32, round: f32| {
        let dx = (l + round - x).max(x - (r - round)).max(0.0);
        let dy = (t + round - y).max(y - (b - round)).max(0.0);
        (0.5 - ((dx * dx + dy * dy).sqrt() - round) / k).clamp(0.0, 1.0)
    };
    let mut rgba = Vec::with_capacity(size * size * 4);
    for i in 0..size * size {
        let (x, y) = (((i % size) as f32 + 0.5) * k, ((i / size) as f32 + 0.5) * k);
        let mut c = [38.0, 41.0, 44.0];
        for (l, r, color) in [(10.0, 35.0, [185.0, 191.0, 198.0]), (38.0, 54.0, [66.0, 146.0, 214.0])] {
            let a = inside(x, y, l, 22.0, r, 42.0, 3.0);
            c = std::array::from_fn(|n| c[n] + (color[n] - c[n]) * a);
        }
        rgba.extend(c.map(|v: f32| v as u8));
        rgba.push((inside(x, y, 0.0, 0.0, 64.0, 64.0, 13.0) * 255.0) as u8);
    }
    rgba
}

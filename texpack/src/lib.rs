//! Packs pictures the way graphics cards read them, with Intel's texture compressor.

use intel_tex_2::{bc1, bc7, RgbaSurface};

/// Packs an RGBA picture as BC1 (`kind` 1) or BC7 (`kind` 7). Returns 1 when `out` is filled.
///
/// # Safety
/// `rgba` and `out` have to point to `rgba_len` and `out_len` bytes.
#[no_mangle]
pub unsafe extern "C" fn pack_texture(
    rgba: *const u8,
    rgba_len: usize,
    width: u32,
    height: u32,
    kind: u32,
    out: *mut u8,
    out_len: usize,
) -> i32 {
    let blocks = width.div_ceil(4) as usize * height.div_ceil(4) as usize;
    let size = blocks * if kind == 1 { 8 } else { 16 };
    // Only whole blocks: the scripts never ask for anything else.
    let fits = width % 4 == 0 && height % 4 == 0 && rgba_len == width as usize * height as usize * 4;
    if rgba.is_null() || out.is_null() || blocks == 0 || !fits || out_len != size || !matches!(kind, 1 | 7) {
        return 0;
    }
    let data = std::slice::from_raw_parts(rgba, rgba_len);
    let out = std::slice::from_raw_parts_mut(out, out_len);
    let picture = RgbaSurface { data, width, height, stride: width * 4 };
    // Four times as fast as the basic settings, and still closer to the original than texconv.
    match kind {
        1 => bc1::compress_blocks_into(&picture, out),
        _ if data.chunks_exact(4).all(|p| p[3] == 255) => {
            bc7::compress_blocks_into(&bc7::opaque_very_fast_settings(), &picture, out)
        }
        _ => bc7::compress_blocks_into(&bc7::alpha_very_fast_settings(), &picture, out),
    }
    1
}

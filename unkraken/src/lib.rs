//! Reads data packed with Oodle Kraken, Mermaid and Leviathan.
//!
//! Based on oozextract 0.5.4, a Rust version of ooz, Copyright (C) 2016, Powzix. Changed for
//! FG-Slim in December 2026; THIRD-PARTY.md says how.
//! SPDX-License-Identifier: GPL-3.0-or-later
#![allow(clippy::too_many_arguments, dead_code, unused)]
mod algorithm;
mod decoder;
mod ooz;

use algorithm::{Kraken, Leviathan, Mermaid};
use decoder::Core;

const BLOCK: usize = 0x40000;
const PAD: usize = 32;

/// `whole` has `PAD` extra bytes on both sides.
fn unpack(whole: &[u8], out: &mut [u8], scratch: &mut [u8], tmp: &mut [u8]) -> Option<()> {
    let end = whole.len() - PAD;
    let mut src = &whole[PAD..end];
    let mut at = 0;
    while at < out.len() {
        let (h, rest) = src.split_first_chunk::<2>()?;
        src = rest;
        if h[0] & 0xF != 0xC || h[0] >> 4 & 3 != 0 || h[1] >> 7 != 0 {
            return None;
        }
        let n = BLOCK.min(out.len() - at);
        if h[0] >> 6 & 1 == 1 {
            let (raw, rest) = src.split_at_checked(n)?;
            out[at..at + n].copy_from_slice(raw);
            src = rest;
            at += n;
            continue;
        }
        let (q, rest) = src.split_first_chunk::<3>()?;
        src = rest;
        let v = u32::from_be_bytes([0, q[0], q[1], q[2]]) as usize;
        if v & 0x3FFFF == 0x3FFFF {
            if v >> 18 != 1 {
                return None;
            }
            let (value, rest) = src.split_first()?;
            out[at..at + n].fill(*value);
            src = rest;
        } else {
            let (part, rest) = src.split_at_checked((v & 0x3FFFF) + 1)?;
            let start = end - src.len();
            let mut core = Core::new(whole, start..start + part.len(), out, scratch, tmp, at, n);
            let used = match h[1] & 0x7F {
                6 => core.decode_quantum(Kraken),
                0xA => core.decode_quantum(Mermaid),
                0xC => core.decode_quantum(Leviathan),
                _ => return None,
            };
            if used.ok()? != start + part.len() {
                return None;
            }
            src = rest;
        }
        at += n;
    }
    src.is_empty().then_some(())
}

/// Returns 1 when `out` was filled.
///
/// # Safety
/// `src` and `out` must point to that many bytes, and not overlap.
#[no_mangle]
pub unsafe extern "C" fn kraken_unpack(src: *const u8, src_len: usize, out: *mut u8, out_len: usize) -> i32 {
    std::panic::catch_unwind(|| {
        let (src, out) = (std::slice::from_raw_parts(src, src_len), std::slice::from_raw_parts_mut(out, out_len));
        let (mut a, mut b) = (vec![0; BLOCK], vec![0; BLOCK]);
        let mut whole = vec![0; src.len() + PAD * 2];
        whole[PAD..PAD + src.len()].copy_from_slice(src);
        unpack(&whole, out, &mut a, &mut b).is_some() as i32
    })
    .unwrap_or(0)
}

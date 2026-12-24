"""Rounding uncompressed 16-bit music so that Windows' file compression can halve it.

The format, length and timing stay exactly as they were. Every ~21 ms the samples are rounded
to a step that suits the music at that moment, and the rounding noise is shaped to follow the
music's own spectrum, well below it, where it is hard to hear. Silence and very quiet parts
are left exact.
"""

from __future__ import annotations

try:
    import numpy as np
except ImportError:  # the options that need it are then not offered
    np = None

BLOCK = 1024
_ORDER = 24
_BELOW_DB = 16  # how far below the music the noise lies
_LEAST_DB = 14  # no block may end up with more noise than this
_HEARING = 30.0  # noise power that never matters, in 16-bit steps squared
_MAX_SHIFT = 11
_LOUD = 1000
SIZE_AFTER = 0.48  # with LZX compression, measured


def available() -> bool:
    return np is not None


def _spectrum_filters(padded, blocks: int):
    """Per block: the filter that follows the music's spectrum, and what power is left after it."""
    window = np.hanning(2 * BLOCK)
    at = np.arange(blocks)[:, None] * BLOCK + BLOCK // 2 + np.arange(2 * BLOCK)[None]
    power = np.abs(np.fft.rfft(padded[at] * window, axis=1)) ** 2 / (window**2).sum() + _HEARING
    r = np.fft.irfft(power, axis=1)[:, : _ORDER + 1]
    a = np.zeros((blocks, _ORDER + 1))
    a[:, 0] = 1
    left = r[:, 0].copy()
    for i in range(1, _ORDER + 1):  # Levinson-Durbin
        k = -(a[:, :i] * r[:, i:0:-1]).sum(1) / left
        a[:, 1 : i + 1] += k[:, None] * a[:, i - 1 :: -1][:, :i].copy()
        left *= 1 - k**2
    return a[:, 1:], left


def _shaped(music, filters, step):
    """Round every column (a block of one channel) to its step; all columns side by side."""
    top = np.floor(32767 / step) * step
    past = np.zeros_like(filters)
    out = np.empty_like(music)
    newest_first = [[(t - 1 - j) % _ORDER for j in range(_ORDER)] for t in range(_ORDER)]
    for t in range(BLOCK):
        want = music[t] - (filters * past[newest_first[t % _ORDER]]).sum(0)
        out[t] = np.clip(np.round(want / step) * step, -32768, top)
        past[t % _ORDER] = np.clip(out[t] - music[t], -40 * step, 40 * step)
    return out


def _strayed(music, out):
    """Which blocks have more noise than intended, in all or in any quarter, or a lone spike."""
    off = (out - music).reshape(4, BLOCK // 4, -1)
    noise = (off**2).mean(1)
    allowed = np.maximum((music**2).mean(0) * 10 ** (-_LEAST_DB / 10), _HEARING * 4)
    return (noise.max(0) > 2 * allowed) | (noise.mean(0) > allowed) | (np.abs(off).max((0, 1)) > 2.5 * np.sqrt(allowed))


def round_off(pcm: bytes, channels: int) -> bytes:
    """Interleaved 16-bit samples, rounded; the result has the same length."""
    whole = len(pcm) // (2 * channels) * 2 * channels
    x = np.frombuffer(pcm[:whole], "<i2").reshape(-1, channels)
    n = len(x)
    if not n:
        return pcm
    blocks = -(-n // BLOCK)
    music, filters, steps = [], [], []
    for c in range(channels):
        padded = np.zeros((blocks + 2) * BLOCK)
        padded[BLOCK : BLOCK + n] = x[:, c]
        a, left = _spectrum_filters(padded, blocks)
        # Quiet neighbours limit the step, so no noise shows up just before a loud hit.
        left = np.minimum(left, 8 * np.minimum(np.r_[left[:1], left[:-1]], np.r_[left[1:], left[-1:]]))
        wanted = np.sqrt(np.maximum(12 * left * 10 ** (-_BELOW_DB / 10), 1))
        music.append(padded[BLOCK:-BLOCK].reshape(blocks, BLOCK))
        filters.append(a * 0.97 ** np.arange(1, _ORDER + 1))
        steps.append(2.0 ** np.clip(np.floor(np.log2(wanted)), 0, _MAX_SHIFT))
    music = np.concatenate(music).T.copy()
    filters = np.concatenate(filters).T.copy()
    step = np.concatenate(steps)
    out = _shaped(music, filters, step)
    # At full volume the noise cannot always be steered and may run away, which would click.
    # Those blocks are done again with finer steps, and in the end left as they were.
    while len(again := np.flatnonzero(_strayed(music, out) & (step > 1))):
        step[again] = np.maximum(step[again] / 4, 1)
        exact = step[again] == 1
        out[:, again[exact]] = music[:, again[exact]]
        again = again[~exact]
        if len(again):
            out[:, again] = _shaped(music[:, again], filters[:, again], step[again])
    flat = out.T.reshape(channels, blocks * BLOCK)[:, :n].T
    return flat.astype("<i2").tobytes() + pcm[whole:]


def loud_blocks(pcm: bytes, channels: int):
    """(loud blocks, how many of those are rounded already); `pcm` has to start at a block."""
    size = BLOCK * channels
    x = np.frombuffer(pcm[: len(pcm) // (2 * size) * 2 * size], "<i2").astype(np.int32).reshape(-1, BLOCK, channels)
    if not len(x):
        return 0, 0
    loud = np.abs(x).max(1) > _LOUD
    return int(loud.sum()), int((loud & ~(x & 1).any(1)).sum())

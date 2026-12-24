"""Microsoft ADPCM encoder: 16-bit sound at a quarter of its size, with little audible loss.

Every block is independent, so all blocks of a clip are encoded side by side with numpy. Each
is tried with all seven standard predictors and the closest result is kept.
"""

from __future__ import annotations

try:
    import numpy as np
except ImportError:  # the options that need it are then not offered
    np = None

SAMPLES = 256  # per block and channel
BLOCK_BYTES = 134  # per channel
_COEF1 = (256, 512, 0, 192, 240, 460, 392)
_COEF2 = (0, -256, 0, 64, 0, -208, -232)
_ADAPT = (230, 230, 230, 230, 307, 409, 512, 614, 768, 614, 512, 409, 307, 230, 230, 230)


def available() -> bool:
    return np is not None


def _encode_channel(pcm):
    """(blocks, 256) samples -> (blocks, 7) header bytes and (blocks, 254) codes."""
    x = pcm.astype(np.int32)
    n = len(x)
    c1 = np.array(_COEF1, np.int32)[:, None]
    c2 = np.array(_COEF2, np.int32)[:, None]
    adapt = np.array(_ADAPT, np.int32)
    s2 = np.broadcast_to(x[:, 0], (7, n))
    s1 = np.broadcast_to(x[:, 1], (7, n))
    # First step size: about right for the first few samples.
    miss = sum(abs(x[:, i] - ((x[:, i - 1] * c1 + x[:, i - 2] * c2) >> 8)) for i in range(2, 6))
    first = delta = np.clip(miss // 12, 16, 32767)
    codes = np.empty((SAMPLES - 2, 7, n), np.uint8)
    error = np.zeros((7, n), np.float32)
    for i in range(2, SAMPLES):
        predicted = (s1 * c1 + s2 * c2) >> 8
        code = np.clip(np.floor_divide(x[:, i] - predicted + (delta >> 1), delta), -8, 7)
        out = np.clip(predicted + code * delta, -32768, 32767)
        off = (x[:, i] - out).astype(np.float32)
        error += off * off
        codes[i - 2] = code & 15
        delta = np.maximum(16, (adapt[codes[i - 2]] * delta) >> 8)
        s2, s1 = s1, out
    best = error.argmin(0)
    pick = np.arange(n)
    head = np.empty((n, 7), np.uint8)
    head[:, 0] = best
    words = np.stack([first[best, pick], x[:, 1], x[:, 0]], 1).astype("<i2")
    head[:, 1:] = words.view(np.uint8).reshape(n, 6)
    return head, codes[:, best, pick].T


def encode(pcm: bytes, channels: int) -> bytes:
    """Interleaved 16-bit samples (1 or 2 channels) -> ADPCM blocks; the end is padded with silence."""
    x = np.frombuffer(pcm[: len(pcm) // (2 * channels) * 2 * channels], "<i2").reshape(-1, channels)
    blocks = -(-len(x) // SAMPLES)
    full = np.zeros((blocks * SAMPLES, channels), np.int16)
    full[: len(x)] = x
    parts = [_encode_channel(full[:, c].reshape(blocks, SAMPLES)) for c in range(channels)]
    out = np.empty((blocks, BLOCK_BYTES * channels), np.uint8)
    # The header lists each field for every channel in turn.
    for c, (head, _) in enumerate(parts):
        out[:, c] = head[:, 0]
        for field in range(3):
            at = channels + 2 * (field * channels + c)
            out[:, at : at + 2] = head[:, 1 + 2 * field : 3 + 2 * field]
    codes = np.stack([p[1] for p in parts], 2).reshape(blocks, -1)
    out[:, 7 * channels :] = codes[:, 0::2] << 4 | codes[:, 1::2]
    return out.tobytes()

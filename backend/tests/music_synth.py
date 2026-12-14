"""A tiny drum loop for beat-analysis tests: kick on every beat, snare on 2 and 4, quiet hi-hats
on the off-beats, a little noise. Pure numpy; returns mono float samples."""

import numpy as np


def track(bpm: float, offset_ms: int, secs: int = 30, sr: int = 11025, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    x = 0.01 * rng.standard_normal(sr * secs)
    n = int(0.25 * sr)
    t_ = np.arange(n) / sr
    kick = np.sin(2 * np.pi * (50 + 100 * np.exp(-t_ / 0.03)) * t_) * np.exp(-t_ / 0.12)
    kick[: int(0.003 * sr)] += rng.standard_normal(int(0.003 * sr)) * 0.5  # beater click
    snare = rng.standard_normal(n) * np.exp(-t_ / 0.06) * 0.5
    hat = rng.standard_normal(n) * np.exp(-t_ / 0.015) * 0.08
    p = 60 / bpm
    k, t = 0, offset_ms / 1000
    while t < secs - 0.3:
        i = int(t * sr)
        x[i:i + n] += 0.8 * kick + (snare if k % 2 == 1 else 0)
        j = int((t + p / 2) * sr)
        if j + n < len(x):
            x[j:j + n] += hat
        t += p
        k += 1
    return x

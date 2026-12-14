"""Music analysis (phase C): tempo, beat grid and energy of a library music track.

Onset strength (spectral flux) -> tempo from its autocorrelation (60–200 BPM, mild preference
for ~120) -> beat phase that lines the grid up with the strongest onsets. One constant tempo:
right for most edit music (club / trap / lo-fi), wrong for live or rubato recordings, which is
why `sure` is reported and the UI says "about".
"""

from __future__ import annotations

import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from studio.media.ffmpeg import run_ffmpeg

SR = 11025
HOP = 256
WIN = 1024
MAX_S = 120  # analyse the first two minutes
ONSET_EARLY_MS = 15  # the flux peak comes this much before the hit (measured, tests)


@dataclass
class MusicAnalysis:
    bpm: float
    beat_offset_ms: int  # time of the first beat in the file (later beats: + k * 60000 / bpm)
    energy: float  # 0..1, rough: tempo + how dense/strong the hits are
    mood: str  # "calm" | "medium" | "hype" (from energy)
    sure: bool

    def to_json(self) -> dict:
        return asdict(self)


def onset_envelope(x: np.ndarray, sr: int = SR) -> np.ndarray:
    """Spectral flux of log-magnitude frames (one value per HOP), zero-mean-ish, >= 0."""
    if len(x) < WIN * 4:
        return np.zeros(0)
    n = 1 + (len(x) - WIN) // HOP
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(WIN)[None, :]
    mag = np.log1p(10 * np.abs(np.fft.rfft(frames, axis=1)))
    flux = np.maximum(0, np.diff(mag, axis=0)).sum(axis=1)
    k = max(1, int(0.5 * sr / HOP))  # remove the slow trend (0.5 s moving average)
    trend = np.convolve(flux, np.ones(k) / k, mode="same")
    return np.maximum(0, flux - trend)


def tempo(env: np.ndarray, fps: float) -> tuple[float, float]:
    """(period in envelope frames, peak strength 0..1)."""
    e = env - env.mean()
    ac = np.correlate(e, e, mode="full")[len(e) - 1:]
    if ac[0] <= 0:
        return 0.0, 0.0
    ac = ac / ac[0]
    lo, hi = int(fps * 60 / 200), int(fps * 60 / 60) + 1
    lags = np.arange(lo, min(hi, len(ac) - 1))
    bpm = 60 * fps / lags
    weight = np.exp(-0.5 * (np.log2(bpm / 120) / 1.0) ** 2)  # log-gaussian prior around 120
    score = ac[lags] * weight
    i = int(np.argmax(score))
    lag = float(lags[i])
    if 0 < i < len(lags) - 1:  # parabolic refinement
        a, b, c = score[i - 1], score[i], score[i + 1]
        d = a - 2 * b + c
        if d < 0:
            lag += 0.5 * (a - c) / d
    return lag, float(max(0.0, ac[lags[i]]))


def _comb(env: np.ndarray, period: float, phases: np.ndarray) -> np.ndarray:
    """Mean onset strength on the grid phase + k * period, for each phase (interpolated)."""
    k = np.arange(0, (len(env) - 2) / period)
    pos = phases[:, None] + k[None, :] * period
    ok = pos < len(env) - 1
    i = np.where(ok, pos, 0).astype(int)
    frac = np.where(ok, pos - i, 0)
    v = (env[i] * (1 - frac) + env[i + 1] * frac) * ok
    return v.sum(axis=1) / np.maximum(1, ok.sum(axis=1))


def beat_grid(env: np.ndarray, period: float) -> tuple[float, float, float]:
    """(period, phase in frames, contrast): the grid lining up with the strongest onsets.
    The period is refined too (±2 %): a 0.5 % error drifts a whole beat over two minutes."""
    best = (period, 0.0, -1.0)
    for p in np.linspace(0.98 * period, 1.02 * period, 161):
        phases = np.arange(0, p, 0.25)
        sc = _comb(env, p, phases)
        j = int(np.argmax(sc))
        if sc[j] > best[2]:
            best = (float(p), float(phases[j]), float(sc[j]))
    return best[0], best[1], best[2] / (float(env.mean()) or 1e-9)


def analyse_samples(x: np.ndarray, sr: int = SR) -> MusicAnalysis:
    fps = sr / HOP
    env = onset_envelope(x, sr)
    if len(env) < fps * 4 or env.max() <= 0:
        return MusicAnalysis(bpm=0.0, beat_offset_ms=0, energy=0.0, mood="calm", sure=False)
    period, strength = tempo(env, fps)
    if period <= 0:
        return MusicAnalysis(bpm=0.0, beat_offset_ms=0, energy=0.0, mood="calm", sure=False)
    period, phase, contrast = beat_grid(env, period)
    bpm = 60 * fps / period
    # envelope value i = frame i+1 minus frame i; a hit peaks there when it sits near the
    # middle of frame i+1's window
    offset_ms = round(((phase + 1) * HOP + WIN / 2) / sr * 1000 + ONSET_EARLY_MS)
    period_ms = 60000 / bpm
    offset_ms = int(offset_ms % period_ms)
    # energy: tempo + loudness of the hits + how many frames carry hits
    rms_db = 20 * np.log10(float(np.sqrt(np.mean(x ** 2))) + 1e-9)
    density = float(np.mean(env > 2 * np.median(env[env > 0]))) if np.any(env > 0) else 0.0
    energy = float(np.clip(0.4 * np.clip((bpm - 70) / 100, 0, 1)
                           + 0.3 * np.clip((rms_db + 30) / 20, 0, 1)
                           + 0.3 * np.clip(density / 0.3, 0, 1), 0, 1))
    mood = "hype" if energy >= 0.66 else "calm" if energy < 0.36 else "medium"
    return MusicAnalysis(bpm=round(bpm, 1), beat_offset_ms=offset_ms, energy=round(energy, 2),
                         mood=mood, sure=strength > 0.2 and contrast > 1.5)


def analyse_file(path: Path) -> MusicAnalysis:
    """Decode the first MAX_S seconds (mono, 11 kHz float) and analyse; ~10 MB at most."""
    with tempfile.TemporaryDirectory(prefix="beats-") as d:
        raw = Path(d) / "mono.f32"
        run_ffmpeg(["-t", str(MAX_S), "-i", path, "-vn", "-ac", "1", "-ar", str(SR),
                    "-f", "f32le", raw])
        x = np.fromfile(raw, dtype=np.float32).astype(np.float64)
    return analyse_samples(x)

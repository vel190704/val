"""Suggest a sync offset between two recordings of the same moment by cross-correlating their
audio onset envelopes (gunshots, abilities, voices). Only a suggestion: the creator confirms it
(rule 5: dual POV never assumes shared start times).

    offset_ms = time_in_b - time_in_a  for the same event
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from studio.media.ffmpeg import run_ffmpeg

SR = 8000
HOP = 80  # 10 ms envelope frames
MAX_ANALYSE_MS = 180_000


@dataclass
class SyncSuggestion:
    offset_ms: int
    confidence: float  # peak / next-best peak outside ±100 ms, ≥ ~1.5 is usually right
    window_ms: int


def decode_mono(src: Path, stream_index: int, start_ms: int, dur_ms: int, wav: Path) -> np.ndarray:
    run_ffmpeg(["-ss", f"{max(0, start_ms) / 1000:.3f}", "-t", f"{dur_ms / 1000:.3f}", "-i", src,
                "-map", f"0:{stream_index}", "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le",
                "-f", "s16le", wav])
    data = np.fromfile(wav, dtype="<i2").astype(np.float32) / 32768.0
    wav.unlink(missing_ok=True)
    return data


def onset_envelope(x: np.ndarray) -> np.ndarray:
    """10 ms frames -> log energy -> positive first difference (onsets), z-normalised."""
    n = len(x) // HOP
    if n < 10:
        return np.zeros(0, dtype=np.float32)
    frames = x[: n * HOP].reshape(n, HOP)
    e = np.log1p(1000 * np.sqrt((frames**2).mean(axis=1)))
    d = np.maximum(np.diff(e, prepend=e[0]), 0)
    sd = d.std()
    return ((d - d.mean()) / sd).astype(np.float32) if sd > 0 else d * 0


def best_lag(a: np.ndarray, b: np.ndarray, max_lag: int) -> tuple[int, float]:
    """Lag (in frames) maximising sum a[t] * b[t + lag]; positive lag = event later in b."""
    n = len(a) + len(b)
    size = 1 << (n - 1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(b, size) * np.conj(np.fft.rfft(a, size)), size)
    lags = np.concatenate([np.arange(0, size - len(a) + 1), np.arange(-len(a) + 1, 0)])
    corr = np.concatenate([corr[: size - len(a) + 1], corr[size - len(a) + 1:]])
    ok = np.abs(lags) <= max_lag
    lags, corr = lags[ok], corr[ok]
    i = int(np.argmax(corr))
    peak = float(corr[i])
    far = np.abs(lags - lags[i]) > 10
    second = float(corr[far].max()) if far.any() else 0.0
    conf = peak / second if second > 0 else float("inf")
    return int(lags[i]), round(min(conf, 99.0), 2)


def suggest_offset(a: Path, a_stream: int, b: Path, b_stream: int, work_dir: Path, *,
                   a_start_ms: int = 0, a_dur_ms: int = 60_000, b_dur_ms: int | None = None,
                   max_offset_ms: int = 120_000) -> SyncSuggestion:
    """Correlate a window of A (where the action is) against B from its start."""
    work_dir.mkdir(parents=True, exist_ok=True)
    a_dur = min(a_dur_ms, MAX_ANALYSE_MS)
    xa = decode_mono(a, a_stream, a_start_ms, a_dur, work_dir / "sync_a.raw")
    b_len = min(b_dur_ms or (a_start_ms + a_dur + max_offset_ms), MAX_ANALYSE_MS * 2)
    xb = decode_mono(b, b_stream, 0, b_len, work_dir / "sync_b.raw")
    ea, eb = onset_envelope(xa), onset_envelope(xb)
    if len(ea) == 0 or len(eb) == 0:
        raise ValueError("not enough audio to sync")
    # lag of A's window inside B; event at a_start + t in A is at lag*10 + t in B
    lag, conf = best_lag(ea, eb, max_lag=(a_start_ms + max_offset_ms) // 10)
    return SyncSuggestion(offset_ms=lag * 10 - a_start_ms, confidence=conf, window_ms=a_dur)

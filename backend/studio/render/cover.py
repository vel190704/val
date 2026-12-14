"""Cover-frame suggestions (phase C). YouTube lets you pick a Short's cover from its own frames
(in the app or YouTube Studio), so the useful thing is *which moment*: sharp, colourful, not a
transition, not dark, preferably on a hook (freeze / replay / zoom punch). Three picks, at least
1.5 s apart, as small JPEGs next to the render. Suggestions only; the creator picks.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from studio.media.ffmpeg import run_ffmpeg

W, H = 108, 192  # analysis size (9:16)
FPS = 3
EDGE_MS = 600  # skip the very start and the loop cross-fade at the end
MIN_GAP_MS = 1500


@dataclass
class Cover:
    ms: int
    score: float
    file: str | None = None


def _rank(v: np.ndarray) -> np.ndarray:
    """0..1 by rank (units don't matter, outliers don't dominate)."""
    if len(v) < 2:
        return np.ones_like(v)
    return np.argsort(np.argsort(v)) / (len(v) - 1)


def score_frames(frames: np.ndarray, times_ms: np.ndarray, dur_ms: int,
                 hooks: list[tuple[int, int]] = ()) -> np.ndarray:
    """frames: (n, H, W, 3) uint8. Higher = better cover."""
    f = frames.astype(np.float32)
    y = 0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2]
    lap = (4 * y[:, 1:-1, 1:-1] - y[:, :-2, 1:-1] - y[:, 2:, 1:-1] - y[:, 1:-1, :-2]
           - y[:, 1:-1, 2:])
    sharp = lap.reshape(len(f), -1).var(axis=1)
    rg = f[..., 0] - f[..., 1]
    yb = 0.5 * (f[..., 0] + f[..., 1]) - f[..., 2]
    colour = (np.sqrt(rg.reshape(len(f), -1).std(axis=1) ** 2
                      + yb.reshape(len(f), -1).std(axis=1) ** 2)
              + 0.3 * np.sqrt(rg.reshape(len(f), -1).mean(axis=1) ** 2
                              + yb.reshape(len(f), -1).mean(axis=1) ** 2))
    d = np.abs(np.diff(y, axis=0)).reshape(len(f) - 1, -1).mean(axis=1) if len(f) > 1 else \
        np.zeros(0)
    motion = np.zeros(len(f))
    if len(d):  # a cut or a whip-pan around the frame -> blurry / half-faded
        motion[:-1] = d
        motion[1:] = np.maximum(motion[1:], d)
    s = 0.45 * _rank(sharp) + 0.3 * _rank(colour) + 0.25 * (1 - _rank(motion))
    bright = y.reshape(len(f), -1).mean(axis=1)
    s = s - 2.0 * ((bright < 35) | (bright > 225))
    s = s - 2.0 * ((times_ms < EDGE_MS) | (times_ms > dur_ms - EDGE_MS))
    for a, b in hooks:
        s = s + 0.15 * ((times_ms >= a) & (times_ms < b))
    return s


def pick(scores: np.ndarray, times_ms: np.ndarray, n: int = 3) -> list[Cover]:
    out: list[Cover] = []
    for i in np.argsort(-scores):
        if scores[i] < -0.5:
            break
        if all(abs(int(times_ms[i]) - c.ms) >= MIN_GAP_MS for c in out):
            out.append(Cover(ms=int(times_ms[i]), score=round(float(scores[i]), 3)))
        if len(out) == n:
            break
    return sorted(out, key=lambda c: c.ms)


def suggest_covers(video: Path, dur_ms: int, hooks: list[tuple[int, int]] = (),
                   n: int = 3) -> list[Cover]:
    """Score frames of the finished Short and write `<stem>.cover<i>.jpg` next to it."""
    with tempfile.TemporaryDirectory(prefix="cover-") as d:
        raw = Path(d) / "frames.rgb"
        run_ffmpeg(["-i", video, "-an", "-vf", f"fps={FPS},scale={W}:{H}:flags=area",
                    "-pix_fmt", "rgb24", "-f", "rawvideo", raw], duration_ms=dur_ms)
        frames = np.fromfile(raw, dtype=np.uint8)
    frames = frames[: len(frames) // (W * H * 3) * W * H * 3].reshape(-1, H, W, 3)
    if not len(frames):
        return []
    # fps filter: frame i stands for [i/FPS, (i+1)/FPS); take its middle
    times = ((np.arange(len(frames)) + 0.5) * 1000 / FPS).astype(int)
    covers = pick(score_frames(frames, times, dur_ms, list(hooks)), times, n)
    for i, c in enumerate(covers):
        jpg = video.with_name(f"{video.stem}.cover{i}.jpg")
        run_ffmpeg(["-ss", f"{c.ms / 1000:.3f}", "-i", video, "-frames:v", "1",
                    "-vf", "scale=360:-2", "-q:v", "3", jpg])
        c.file = jpg.name
    return covers

"""Recording cleanup applied before any layout: trim edges, cut a horizontal band out.

Geometry here is mirrored by `cleanupGeom` in packages/composition/src/layout.ts so the preview
matches the export. Detection finds *still bands*: rows (or edge columns) that barely change while
the gameplay around them moves: a replay/player control bar, a letterbox, a stats overlay.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from studio.schema.layout import SourceCleanup


def _ev(v: float) -> int:
    """Down to an even pixel count (yuv420p needs even crop offsets/sizes). Floor, not round:
    JS Math.round and Python round() differ on halves; floor is identical in both."""
    return math.floor(v / 2) * 2


@dataclass(frozen=True)
class CleanGeom:
    x: int
    w: int
    parts: tuple[tuple[int, int], ...]  # (y, h) row ranges kept, top to bottom

    @property
    def h(self) -> int:
        return sum(h for _, h in self.parts)


def cleanup_geom(src_w: int, src_h: int, cl: SourceCleanup) -> CleanGeom:
    t = cl.trim
    x0 = _ev(t.left * src_w)
    x1 = src_w - _ev(t.right * src_w)
    y0 = _ev(t.top * src_h)
    y1 = src_h - _ev(t.bottom * src_h)
    w = (x1 - x0) // 2 * 2
    if w < 0.2 * src_w or y1 - y0 < 0.2 * src_h:
        raise ValueError("cleanup leaves less than 20 % of the recording")
    parts = [(y0, y1 - y0)]
    if cl.cut_band:
        b0 = min(max(_ev(cl.cut_band.y0 * src_h), y0), y1)
        b1 = min(max(_ev(cl.cut_band.y1 * src_h), y0), y1)
        parts = [(y0, b0 - y0), (b1, y1 - b1)]
    parts = [(y, h // 2 * 2) for y, h in parts if h >= 2]
    if not parts:
        raise ValueError("cleanup removes the whole recording")
    return CleanGeom(x0, w, tuple(parts))


def is_identity(src_w: int, src_h: int, g: CleanGeom) -> bool:
    return g.x == 0 and g.w == src_w and g.parts == ((0, src_h),)


def cleanup_chain(in_label: str, out_label: str, src_w: int, src_h: int, cl: SourceCleanup,
                  tag: str = "cl") -> tuple[str | None, int, int]:
    """filter_complex fragment `in_label -> out_label`, plus the cleaned size.
    None when there is nothing to clean (use `in_label` as is)."""
    g = cleanup_geom(src_w, src_h, cl)
    if is_identity(src_w, src_h, g):
        return None, src_w, src_h
    if len(g.parts) == 1:
        (y, h), = g.parts
        return f"{in_label}crop={g.w}:{h}:{g.x}:{y}{out_label}", g.w, h
    n = len(g.parts)
    split = f"{in_label}split={n}" + "".join(f"[{tag}s{i}]" for i in range(n))
    crops = [f"[{tag}s{i}]crop={g.w}:{h}:{g.x}:{y}[{tag}p{i}]" for i, (y, h) in enumerate(g.parts)]
    stack = "".join(f"[{tag}p{i}]" for i in range(n)) + f"vstack=inputs={n}{out_label}"
    return ";".join([split, *crops, stack]), g.w, g.h


# ---------- detection ----------

BLACK_LEVEL = 24.0  # mean grey below this = a black border
BAR_DARKNESS = 0.25  # an inner still band at least this much darker than its surroundings
BAND_MARGIN_ABOVE, BAND_MARGIN_BELOW = 0.012, 0.004
SCAN_W, SCAN_H = 424, 240  # small grey frames: plenty to find bands, cheap to decode
SCAN_FRAMES = 24


def scan_times(duration_ms: int, n: int = SCAN_FRAMES, start_ms: int = 0,
               end_ms: int | None = None) -> list[int]:
    """`n` instants spread over [start, end] (avoiding the very first/last second)."""
    end = duration_ms if end_ms is None else min(end_ms, duration_ms)
    a, b = start_ms + 500, max(start_ms + 501, end - 500)
    return [round(a + (b - a) * (i + 0.5) / n) for i in range(n)]


def gray_frame_args(src: Path, at_ms: int) -> list[str | Path]:
    """One frame as raw 8-bit grey (SCAN_W x SCAN_H) on stdout."""
    return ["-ss", f"{max(0, at_ms) / 1000:.3f}", "-i", src, "-frames:v", "1", "-an",
            "-vf", f"scale={SCAN_W}:{SCAN_H},format=gray", "-f", "rawvideo", "pipe:1"]


@dataclass(frozen=True)
class StillBand:
    start: float  # fraction of the axis
    end: float
    darkness: float  # how much darker than the moving picture around it (0..1)
    level: float  # mean brightness 0..255


def _profile(frames: np.ndarray, axis: int) -> tuple[np.ndarray, np.ndarray]:
    """Per row (axis=0) or column (axis=1): robust temporal change and mean brightness.
    Median absolute deviation over time, so a bar hidden in a few frames still counts as still."""
    f = frames.astype(np.float32)
    med = np.median(f, axis=0)
    mad = np.median(np.abs(f - med), axis=0)  # (H, W)
    if axis == 0:
        x0, x1 = int(0.3 * f.shape[2]), int(0.7 * f.shape[2])
        return mad[:, x0:x1].mean(axis=1), med[:, x0:x1].mean(axis=1)
    y0, y1 = int(0.2 * f.shape[1]), int(0.8 * f.shape[1])
    return mad[y0:y1, :].mean(axis=0), med[y0:y1, :].mean(axis=0)


def still_bands(change: np.ndarray, level: np.ndarray, *, min_frac: float = 0.02,
                max_frac: float = 0.35) -> tuple[list[StillBand], float]:
    """Runs of still rows/columns. Returns (bands, motion) where motion is the typical change of
    the picture; with too little motion nothing can be told apart and no bands are returned."""
    n = len(change)
    motion = float(np.median(change))
    if motion < 2.0:
        return [], motion
    still = change < max(1.5, 0.25 * motion)
    out: list[StillBand] = []
    i = 0
    while i < n:
        if not still[i]:
            i += 1
            continue
        j = i
        while j < n and still[j]:
            j += 1
        if min_frac * n <= j - i <= max_frac * n:
            s, e = max(0, i - 1), min(n, j + 1)  # the soft edge rows belong to the bar
            around = np.concatenate([level[max(0, s - 8):s], level[e:e + 8]])
            ref = float(around.mean()) if len(around) else 128.0
            dark = max(0.0, (ref - float(level[i:j].mean())) / max(ref, 1.0))
            out.append(StillBand(round(s / n, 4), round(e / n, 4), round(dark, 2),
                                 round(float(level[i:j].mean()), 1)))
        i = j
    return out, motion


_REPLAY_TEXT = re.compile(r"\b\d{1,2}\s*/\s*\d{1,2}\b|\b\d(?:\.\d{1,2})?x\b", re.I)


def looks_like_replay_bar(texts: Sequence[str]) -> bool:
    """VALORANT's replay bar shows a round counter ("9 / 18") and a speed ("1.0x")."""
    return sum(bool(_REPLAY_TEXT.search(t)) for t in texts) >= 1


def suggest(frames: np.ndarray) -> dict:
    """Cleanup suggestion from (N, H, W) grey frames: a draft the creator applies or ignores."""
    rows_c, rows_l = _profile(frames, 0)
    cols_c, cols_l = _profile(frames, 1)
    rb, motion = still_bands(rows_c, rows_l)
    cb, _ = still_bands(cols_c, cols_l)
    trim = {"left": 0.0, "top": 0.0, "right": 0.0, "bottom": 0.0}
    band = None
    found = []
    # Edges are trimmed only when they are black (letterbox/pillarbox). A still but bright edge is
    # usually the HUD (score, timer) and must stay. Inner bands must be clearly darker than the
    # picture around them (a translucent control bar), not just still.
    for axis, bands in (("rows", rb), ("cols", cb)):
        first, last = ("top", "bottom") if axis == "rows" else ("left", "right")
        for b in bands:
            side = first if b.start <= 0.02 else last if b.end >= 0.98 else None
            if side:
                black = b.level < BLACK_LEVEL
                if black:
                    trim[side] = min(0.4, b.end if side == first else 1 - b.start)
                found.append({"kind": "border" if black else "still_edge", "side": side,
                              **b.__dict__})
            elif axis == "rows" and b.darkness >= BAR_DARKNESS:
                if band is None or (b.end - b.start) > (band.end - band.start):
                    band = b
    if band:
        found.append({"kind": "band", **band.__dict__})
    return {
        "motion": round(motion, 1),
        "frames": int(frames.shape[0]),
        "trim": {k: round(v, 4) for k, v in trim.items()},
        # margin: a control bar's moving parts (a playhead knob) stick out a little above it
        "cut_band": {"y0": round(max(0.0, band.start - BAND_MARGIN_ABOVE), 4),
                     "y1": round(min(1.0, band.end + BAND_MARGIN_BELOW), 4)} if band else None,
        "found": found,
    }

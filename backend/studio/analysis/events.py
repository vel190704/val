"""Readings over time -> observations. Pure; pinned by tests/test_analysis.py.

An observation is what was seen, when, how sure, and the raw evidence (the text read, how many
frames). `basis` says whether it is read off the screen (`observed`) or derived from readings
(`interpreted`, e.g. a health drop between two stable readings).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher

import numpy as np

from studio.analysis.hud_text import Reading, letters


@dataclass
class Obs:
    t_ms: int
    end_ms: int
    kind: str
    value: dict
    confidence: float
    basis: str  # observed | interpreted
    evidence: dict = field(default_factory=dict)


def _similar(a: Reading, b: Reading) -> bool:
    if a.kind != b.kind:
        return False
    if a.key == b.key:
        return True
    # OCR reads the same killfeed row / callout slightly differently frame to frame
    if a.kind in ("killfeed_entry", "location"):
        return SequenceMatcher(None, letters(a.text), letters(b.text)).ratio() >= 0.75
    return False


def merge_readings(readings: list[tuple[int, Reading]], step_ms: int, max_gap_ms: int = 2500,
                   ) -> list[Obs]:
    """Repeated readings of one thing become one observation spanning them.
    Confidence = mean OCR confidence, lowered when it was read in a single frame."""
    groups: list[list[tuple[int, Reading]]] = []
    for t, r in sorted(readings, key=lambda x: x[0]):
        for g in reversed(groups):
            last_t, last_r = g[-1]
            if t - last_t <= max_gap_ms and _similar(last_r, r):
                g.append((t, r))
                break
        else:
            groups.append([(t, r)])
    out = []
    for g in groups:
        rs = [r for _, r in g]
        best = max(rs, key=lambda r: r.conf)
        conf = sum(r.conf for r in rs) / len(rs) * (1.0 if len(rs) >= 2 else 0.6)
        texts = sorted({r.text for r in rs}, key=lambda s: -sum(r.text == s for r in rs))
        out.append(Obs(g[0][0], g[-1][0] + step_ms, best.kind, dict(best.value), round(conf, 3),
                       "observed", {"texts": texts[:5], "frames": len(rs)}))
    return out


def health_drops(readings: list[tuple[int, Reading]], min_drop: int = 25) -> list[Obs]:
    """Big health losses between *stable* readings (the same number in two frames in a row),
    so one misread digit can't fake a hit."""
    vals = [(t, r.value["hp"], r.conf) for t, r in sorted(readings, key=lambda x: x[0])
            if r.kind == "health"]
    stable = [(t1, v1, min(c0, c1)) for (_, v0, c0), (t1, v1, c1) in zip(vals, vals[1:],
                                                                          strict=False)
              if v0 == v1]
    out = []
    for (t0, v0, c0), (t1, v1, c1) in zip(stable, stable[1:], strict=False):
        if v0 - v1 >= min_drop:
            out.append(Obs(t0, t1, "health_drop", {"from": v0, "to": v1},
                           round(0.7 * min(c0, c1), 3), "interpreted",
                           {"texts": [str(v0), str(v1)], "frames": 4}))
    return out


def scene_cuts(diffs: np.ndarray, step_ms: int, k: float = 8.0, floor: float = 40.0,
               min_gap_ms: int = 1500) -> list[Obs]:
    """Hard cuts (death cam, spectating someone else, a replay jump): frame differences far
    above the recording's usual motion. `diffs[i]` = mean |frame i - frame i-1| (0-255)."""
    if len(diffs) < 3:
        return []
    med = float(np.median(diffs))
    mad = float(np.median(np.abs(diffs - med))) or 1.0
    thr = max(floor, med + k * mad)
    out: list[Obs] = []
    for i in np.nonzero(diffs > thr)[0]:
        t = int(i) * step_ms
        if out and t - out[-1].t_ms < min_gap_ms:
            continue
        conf = min(0.95, 0.5 + 0.5 * (float(diffs[i]) - thr) / thr)
        out.append(Obs(t, t, "scene_cut", {"diff": round(float(diffs[i]), 1)}, round(conf, 3),
                       "observed", {"threshold": round(thr, 1)}))
    return out

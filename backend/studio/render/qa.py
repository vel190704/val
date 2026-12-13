"""Render-time QA (A3, D-039): black frames in the Short, frozen gameplay in a POV, audio/video
misalignment. All are *warnings* (shown with a hint, the render still succeeds): a deliberate
black beat or a paused replay can be wanted. Pre-render checks on the edit itself (overlaps, safe
zones, long captions, POV gaps) live in packages/composition/src/qa.ts.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from studio.render.validate import Check

BLACK_MIN_S = 0.25
FREEZE_MIN_S = 1.0
FREEZE_NOISE = "-50dB"  # re-encoded still frames aren't bit-identical
AV_START_TOL_MS = 45  # > one AAC frame of priming (21 ms)
AV_END_TOL_MS = 100

_BLACK = re.compile(r"black_start:\s*([\d.]+)\s+black_end:\s*([\d.]+)")
_FREEZE = re.compile(r"freeze_(start|end):\s*([\d.]+)")


def blackdetect_filter() -> str:
    """Whole frame (≥ 98 % of pixels) near black for ≥ BLACK_MIN_S."""
    return f"blackdetect=d={BLACK_MIN_S}:pix_th=0.10:pic_th=0.98"


def parse_black(stderr: str) -> list[tuple[int, int]]:
    return [(round(float(a) * 1000), round(float(b) * 1000)) for a, b in _BLACK.findall(stderr)]


def freeze_args(src: Path, seek_ms: int, dur_ms: int) -> list[str | Path]:
    """Decode a POV's clip window small and report stretches with (almost) no change."""
    return ["-ss", f"{max(0, seek_ms) / 1000:.3f}", "-t", f"{dur_ms / 1000:.3f}", "-i", src,
            "-an", "-vf", f"scale=320:-2,freezedetect=n={FREEZE_NOISE}:d={FREEZE_MIN_S}",
            "-f", "null", "-"]


def parse_freeze(stderr: str, total_ms: int) -> list[tuple[int, int]]:
    """freeze_start/freeze_end pairs; a freeze still open at the end lasts to `total_ms`."""
    out: list[tuple[int, int]] = []
    start: int | None = None
    for kind, t in _FREEZE.findall(stderr):
        ms = round(float(t) * 1000)
        if kind == "start":
            start = ms
        elif start is not None:
            out.append((start, ms))
            start = None
    if start is not None:
        out.append((start, total_ms))
    return out


def fmt_ms(ms: int) -> str:
    s = max(0, ms) / 1000
    return f"{int(s // 60)}:{s % 60:04.1f}"


def fmt_ranges(ranges: Sequence[tuple[int, int]], limit: int = 4) -> str:
    parts = [f"{fmt_ms(a)}–{fmt_ms(b)}" for a, b in ranges[:limit]]
    if len(ranges) > limit:
        parts.append(f"+{len(ranges) - limit} more")
    return ", ".join(parts)


def black_check(ranges: Sequence[tuple[int, int]]) -> Check:
    return Check(name="black_frames", ok=not ranges, warning=True, expected="no black stretch",
                 actual=f"black at {fmt_ranges(ranges)}" if ranges else "none")


def frozen_check(per_pov: Sequence[tuple[str, Sequence[tuple[int, int]]]]) -> Check:
    bad = [(label, r) for label, r in per_pov if r]
    return Check(name="frozen_gameplay", ok=not bad, warning=True,
                 expected=f"no still picture ≥ {FREEZE_MIN_S:g} s (besides freeze hooks)",
                 actual="; ".join(f"{label} frozen at {fmt_ranges(r)}" for label, r in bad)
                 or "none")


def av_sync_check(v: dict, a: dict) -> Check:
    """Container-level alignment: both streams start together and end together."""
    def ms(s: dict, k: str) -> int | None:
        try:
            return round(float(s[k]) * 1000)
        except (KeyError, TypeError, ValueError):
            return None

    vs, as_ = ms(v, "start_time") or 0, ms(a, "start_time") or 0
    vd, ad = ms(v, "duration"), ms(a, "duration")
    d_start = as_ - vs
    d_end = None if vd is None or ad is None else (as_ + ad) - (vs + vd)
    ok = abs(d_start) <= AV_START_TOL_MS and (d_end is None or abs(d_end) <= AV_END_TOL_MS)
    return Check(name="av_sync", ok=ok, warning=True,
                 expected=f"audio starts within {AV_START_TOL_MS} ms and ends within "
                          f"{AV_END_TOL_MS} ms of the video",
                 actual=f"audio starts {d_start:+d} ms"
                        + (f", ends {d_end:+d} ms" if d_end is not None else ""))

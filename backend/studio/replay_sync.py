"""Sync two VALORANT *replay* recordings exactly by their replay clock.

The replay viewer shows the match time (`00:14:29 / 00:29:07`, H:MM:SS). While a replay plays at
1.0x, match time = recording time + c, with c a constant per recording (until the creator pauses or
scrubs). The frame where the clock ticks to the next second pins c to one frame, so

    sync_offset_ms = c_main - c_other   (other recording's time - main time, as everywhere)

How: OCR finds the clock once (full frame); the tick frames come from pixel changes in that small
crop (exact to the frame, no OCR per frame: the clock text is tiny and blurry in a 480p export);
a few full-frame OCR readings say which second each tick is.

Only a suggestion (rule 4/5): the editor shows it with its evidence; the creator keeps or changes
it. The maths (parsing, ticks, fit) is pure and tested without ffmpeg or OCR.
"""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from studio.ocr import OcrBox, OcrEngine, Region

# First H:MM:SS on the line is the current time. No lookahead: OCR often drops the "/" and
# glues the total on ("00:14:3100:29:07").
_CLOCK = re.compile(r"(?<!\d)(\d{1,2})[:.;：](\d{2})[:.;：](\d{2})")
MAX_WINDOW_MS = 20_000
AGREE_FRAMES = 1.5  # ticks within this many frames of the median agree
SURE_TICKS = 3
READINGS = 5  # full-frame OCR readings per recording (majority vote on the second)
# Read late in the second: right after a tick, compression leaves a ghost of the old digit for a
# few hundred ms ("25" read as "26"); the next tick is ~1000 ms after.
READ_AFTER_TICK_MS = 750


def parse_clock(text: str) -> int | None:
    """Seconds shown by the replay clock, or None. Accepts "00:14:29 / 00:29:07",
    "00:14:2900:29:07", "0.14.29"."""
    m = _CLOCK.search(text.replace(" ", ""))
    if not m:
        return None
    h, mi, s = (int(g) for g in m.groups())
    if mi > 59 or s > 59:
        return None
    return h * 3600 + mi * 60 + s


def fmt_clock(s: int) -> str:
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def find_clock(boxes: Sequence[OcrBox], w: float, h: float) -> tuple[Region, int] | None:
    """The OCR box holding the replay clock as a source-frame region (with margin) + its value.
    Prefers "current / total" readings (two times) over a lone time."""
    best = None
    for b in boxes:
        t = b.text.replace(" ", "")
        v = parse_clock(t)
        if v is None:
            continue
        score = len(_CLOCK.findall(t)) + b.conf
        if best is None or score > best[0]:
            best = (score, b, v)
    if best is None:
        return None
    _, b, v = best
    bw, bh = b.x1 - b.x0, b.y1 - b.y0
    x0, x1 = max(0.0, b.x0 - 0.05 * bw), min(w, b.x1 + 0.05 * bw)
    y0, y1 = max(0.0, b.y0 - 0.2 * bh), min(h, b.y1 + 0.2 * bh)
    return Region(x0 / w, y0 / h, (x1 - x0) / w, (y1 - y0) / h), v


def tick_signal(frames: np.ndarray) -> np.ndarray:
    """s[k] = how much the clock's changing digits differ between frame k and k+1.

    Only the most active columns count (the seconds digits): averaged over the whole clock the
    change of one small digit drowns in compression noise."""
    a = np.abs(np.diff(frames.astype(np.int16), axis=0)).astype(np.float32)  # (n-1, h, w)
    col = a.sum(axis=(0, 1))
    cols = np.flatnonzero(col > 1.6 * np.median(col))
    return (a[:, :, cols] if len(cols) else a).mean(axis=(1, 2))


def find_ticks(frames: np.ndarray, fps: float) -> list[int]:
    """Frames where the clock shows a new second (frame i differs from i-1).

    At 1.0x the clock ticks every `fps` frames, so the change signal is folded at that period
    to find the phase from all ticks together (one tick alone can hide in noise, or a mouse
    pass can look like one); then each tick is pinned to the biggest change within ±2 frames."""
    if len(frames) < fps + 2:
        return []
    s = tick_signal(frames)
    n = len(s)
    ks = np.arange(int(n / fps) + 1)
    best, phase = -1.0, 0.0
    for ph in np.arange(0, fps, 0.25):
        idx = np.round(ph + ks * fps).astype(int)
        idx = idx[idx < n]
        score = float(np.median(s[idx])) if len(idx) else 0.0
        if score > best:
            best, phase = score, ph
    peaks = []
    for k in ks:
        c = round(phase + k * fps)
        lo, hi = max(0, c - 2), min(n, c + 3)
        if lo >= hi:
            continue
        j = lo + int(np.argmax(s[lo:hi]))
        peaks.append((j, float(s[j])))
    if not peaks:
        return []
    med, mad = float(np.median(s)), float(np.median(np.abs(s - np.median(s))))
    typical = float(np.median([v for _, v in peaks]))
    floor = max(med + 4 * mad, 0.4 * typical, 1e-6)
    return [j + 1 for j, v in peaks if v >= floor]


@dataclass
class ClockFit:
    """Match time = recording time + c_ms, measured from clock ticks."""

    c_ms: float
    ticks: list[float]  # c from each tick
    agree: int
    frame_ms: float
    rate: float  # clock seconds per recording second (1.0 = normal speed)
    second: int  # the clock's second right after the first tick
    votes: int  # readings that agree on it
    readings: int
    notes: list[str] = field(default_factory=list)

    @property
    def sure(self) -> bool:
        # a scrub/pause inside the window means one offset can't fit the whole clip
        return (self.agree >= SURE_TICKS and self.agree * 5 >= len(self.ticks) * 4
                and abs(self.rate - 1) < 0.05
                and self.votes >= 2 and self.votes * 2 > self.readings)


def fit_clock(tick_ms: Sequence[float], readings: Sequence[tuple[float, int]],
              frame_ms: float) -> ClockFit:
    """Ticks (recording ms) + OCR readings (recording ms, clock s) -> c.

    Tick j is n_j whole seconds after the first; a reading at time t shows
    first_second + floor((t - first_tick) / 1000), which votes for first_second."""
    if len(tick_ms) < 2:
        raise ValueError("couldn't see the replay clock tick: is the replay bar visible and "
                         "playing (not paused) in this part of the recording?")
    t0 = tick_ms[0]
    gaps = np.diff(np.asarray(tick_ms))
    step = float(np.median(gaps))
    rate = 1000 / step if step > 0 else 0.0
    notes: list[str] = []
    if abs(rate - 1) >= 0.05:
        notes.append(f"the replay plays at about {rate:.2f}x here; the clock only syncs 1.0x")
    votes = Counter(v - math.floor((t - t0) / 1000 + 1e-6) for t, v in readings)
    if not votes:
        raise ValueError("couldn't read the replay clock's numbers")
    first, n_votes = votes.most_common(1)[0]
    if n_votes < len(readings):
        notes.append(f"{len(readings) - n_votes} of {len(readings)} clock readings disagree")
    cs = [(first + round((t - t0) / 1000)) * 1000 - t for t in tick_ms]
    med = statistics.median(cs)
    agree = sum(abs(c - med) <= AGREE_FRAMES * frame_ms for c in cs)
    if agree < len(cs):
        notes.append(f"{len(cs) - agree} of {len(cs)} clock ticks disagree "
                     "(paused or scrubbed replay, or something moved over the clock)")
    return ClockFit(round(med, 1), [round(c, 1) for c in cs], agree, round(frame_ms, 2),
                    round(rate, 3), first, n_votes, len(readings), notes)


def offset_from_fits(main: ClockFit, other: ClockFit) -> int:
    return round(main.c_ms - other.c_ms)


def reading_times(tick_ms: Sequence[float], n: int = READINGS) -> list[int]:
    """Instants late in a second (clean digits, still before the next tick), spread over the
    ticks, for OCR readings."""
    if not tick_ms:
        return []
    idx = sorted({round(i * (len(tick_ms) - 1) / max(1, n - 1)) for i in range(n)})
    return [round(tick_ms[i] + READ_AFTER_TICK_MS) for i in idx]


# ---------- frames ----------


def crop_px(region: Region, src_w: int, src_h: int) -> tuple[int, int, int, int]:
    """Even pixel crop (x, y, w, h) of the source for a region."""
    x = math.floor(region.x * src_w / 2) * 2
    y = math.floor(region.y * src_h / 2) * 2
    w = min(src_w - x, math.ceil(region.w * src_w / 2) * 2)
    h = min(src_h - y, math.ceil(region.h * src_h / 2) * 2)
    return x, y, w, h


def crop_stream_args(src: Path, start_ms: int, dur_ms: int, fps: float,
                     crop: tuple[int, int, int, int]) -> list[str | Path]:
    """The clock crop at a constant `fps` as raw grey frames on stdout (a few KB a frame)."""
    x, y, w, h = crop
    return ["-ss", f"{max(0, start_ms) / 1000:.3f}", "-t", f"{dur_ms / 1000:.3f}", "-i", src,
            "-an", "-vf", f"fps={fps},crop={w}:{h}:{x}:{y},format=gray",
            "-f", "rawvideo", "pipe:1"]


def full_frame_args(src: Path, at_ms: int, scale: int, out: Path) -> list[str | Path]:
    return ["-ss", f"{max(0, at_ms) / 1000:.3f}", "-i", src, "-frames:v", "1", "-an",
            "-vf", f"scale=iw*{scale}:ih*{scale}:flags=bicubic", "-y", out]


# ---------- measuring a recording (ffmpeg + OCR) ----------


@dataclass
class Recording:
    path: Path
    width: int
    height: int
    fps: float
    duration_ms: int


@dataclass
class Located:
    region: Region
    at_ms: int
    clock_s: int

    @property
    def rough_c_ms(self) -> int:
        """match time - recording time, to within a second (from one reading)."""
        return self.clock_s * 1000 - self.at_ms


def _read_frame(engine: OcrEngine, rec: Recording, at_ms: int, work: Path
                ) -> tuple[Region, int] | None:
    from studio.media.ffmpeg import run_ffmpeg

    scale = max(1, min(3, round(2000 / rec.width)))  # small HUD text OCRs far better upscaled
    out = work / "clock_full.png"
    run_ffmpeg(full_frame_args(rec.path, at_ms, scale, out))
    return find_clock(engine.read(out), rec.width * scale, rec.height * scale)


def locate(engine: OcrEngine, rec: Recording, times: Sequence[int], work: Path) -> Located | None:
    """Full-frame OCR at a few instants until the replay clock shows up."""
    for t in times:
        t = max(0, min(t, rec.duration_ms - 100))
        found = _read_frame(engine, rec, t, work)
        if found:
            return Located(found[0], t, found[1])
    return None


def measure(engine: OcrEngine, rec: Recording, region: Region, start_ms: int, dur_ms: int,
            work: Path) -> ClockFit:
    """Tick frames from the clock crop + a few OCR readings -> c for this recording."""
    from studio.media.ffmpeg import stream_ffmpeg

    start_ms = max(0, start_ms)
    dur_ms = max(0, min(dur_ms, MAX_WINDOW_MS + 2000, rec.duration_ms - start_ms))
    if dur_ms < 2500:
        raise ValueError("this part of the recording is too short to read the replay clock")
    crop = crop_px(region, rec.width, rec.height)
    fsize = crop[2] * crop[3]
    raw = b"".join(stream_ffmpeg(crop_stream_args(rec.path, start_ms, dur_ms, rec.fps, crop),
                                 fsize * 30))
    n = len(raw) // fsize
    frames = np.frombuffer(raw[: n * fsize], np.uint8).reshape(n, crop[3], crop[2])
    frame_ms = 1000 / rec.fps
    tick_ms = [start_ms + k * frame_ms for k in find_ticks(frames, rec.fps)]
    readings = []
    for t in reading_times(tick_ms):
        found = _read_frame(engine, rec, t, work)
        if found:
            readings.append((float(t), found[1]))
    return fit_clock(tick_ms, readings, frame_ms)


def spread(duration_ms: int, n: int = 6) -> list[int]:
    return [round(duration_ms * (i + 0.5) / n) for i in range(n)]


def suggest_offset(engine: OcrEngine, main: Recording, other: Recording, *, in_ms: int,
                   out_ms: int, current_offset_ms: int, work: Path,
                   progress: Callable[[float, str], None] = lambda f, m: None) -> dict:
    """sync_offset_ms for `other` from both replay clocks around the main clip."""
    work.mkdir(parents=True, exist_ok=True)
    dur = min(out_ms - in_ms, MAX_WINDOW_MS)
    progress(0.05, "find the clock (yours)")
    lm = locate(engine, main, [in_ms + dur // 2, in_ms, *spread(main.duration_ms)], work)
    if lm is None:
        raise ValueError("no replay clock found in your recording (VALORANT's replay viewer "
                         "shows it as 00:14:29 / 00:29:07). Is this a replay recording?")
    progress(0.2, "read the clock (yours)")
    fm = measure(engine, main, lm.region, in_ms, dur, work)
    progress(0.5, "find the clock (theirs)")
    lo = locate(engine, other, [in_ms + current_offset_ms + dur // 2, in_ms + dur // 2,
                                *spread(other.duration_ms)], work)
    if lo is None:
        raise ValueError("no replay clock found in the teammate's recording")
    # where the main clip's match time is in theirs, to within a second
    start_o = in_ms + round(fm.c_ms) - lo.rough_c_ms
    if start_o + dur < 0 or start_o > other.duration_ms:
        raise ValueError("their recording doesn't reach this moment of the match "
                         f"({fmt_clock(int((in_ms + fm.c_ms) // 1000))})")
    progress(0.7, "read the clock (theirs)")
    fo = measure(engine, other, lo.region, start_o - 1000, dur + 2000, work)
    sure = fm.sure and fo.sure
    return {
        "offset_ms": offset_from_fits(fm, fo),
        "sure": sure,
        "confidence": 10.0 if sure else 1.0,  # the editor applies >= 1.5, like audio sync
        "method": "replay_clock",
        "evidence": (f"replay clock: your clip starts at match time "
                     f"{fmt_clock(int((in_ms + fm.c_ms) // 1000))}; {fm.agree}/{len(fm.ticks)} "
                     f"ticks agree in yours, {fo.agree}/{len(fo.ticks)} in theirs "
                     f"(±{fm.frame_ms:.0f} ms)"),
        "notes": [*(f"yours: {n}" for n in fm.notes), *(f"theirs: {n}" for n in fo.notes)],
        "main": {"c_ms": fm.c_ms, "ticks": fm.ticks, "rate": fm.rate},
        "other": {"c_ms": fo.c_ms, "ticks": fo.ticks, "rate": fo.rate},
    }

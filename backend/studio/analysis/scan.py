"""Scan a recording for HUD text events and scene cuts (F1a).

One streamed ffmpeg decode at `fps` (1280 px wide RGB). Per HUD region:
- the crop is OCR'd only when its pixels changed since the last read (and at most every
  `region.every_ms`); an unchanged crop repeats the previous readings without OCR, so a banner
  that stays up for 4 s is one observation 4 s long, read once or twice;
- each OCR line goes through the region's parser (hud_text) into readings.
Readings are then merged into observations (events). Memory stays flat for long recordings.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from studio import ocr
from studio.analysis.events import Obs, health_drops, merge_readings, scene_cuts
from studio.analysis.hud_text import PARSERS, REGIONS, Reading, Region
from studio.media.ffmpeg import stream_ffmpeg

ANALYZER = "hud_text"
VERSION = 1  # bump when parsing / merging changes: cached runs are redone
SCAN_W = 1280
CHANGE = 4.0  # mean |Δ| (0-255) of a quarter-size gray crop that counts as "changed"
LOW_RES_H = 600  # sources below this height: crops are upscaled 2x before OCR (small text)


def out_size(w: int, h: int, width: int = SCAN_W) -> tuple[int, int]:
    return width, max(2, round(h * width / w / 2) * 2)


def decode_args(src: Path, fps: float, w: int, h: int, start_ms: int = 0,
                dur_ms: int | None = None) -> list[str | Path]:
    ow, oh = out_size(w, h)
    args: list[str | Path] = []
    if start_ms:
        args += ["-ss", f"{start_ms / 1000:.3f}"]
    if dur_ms:
        args += ["-t", f"{dur_ms / 1000:.3f}"]
    return [*args, "-i", src, "-vf", f"fps={fps},scale={ow}:{oh}", "-an", "-f", "rawvideo",
            "-pix_fmt", "rgb24", "pipe:1"]


def frames(chunks: Iterable[bytes], w: int, h: int) -> Iterable[np.ndarray]:
    size = w * h * 3
    rest = b""
    for buf in chunks:
        buf = rest + buf
        n = len(buf) // size
        for k in range(n):
            yield np.frombuffer(buf[k * size:(k + 1) * size], dtype=np.uint8).reshape(h, w, 3)
        rest = buf[n * size:]


def crop(f: np.ndarray, r: Region) -> np.ndarray:
    h, w = f.shape[:2]
    x0, y0 = int(r.x * w), int(r.y * h)
    return f[y0:y0 + max(1, int(r.h * h)), x0:x0 + max(1, int(r.w * w))]


def _sig(c: np.ndarray) -> np.ndarray:
    return c[::4, ::4].mean(axis=2)


@dataclass
class ScanResult:
    observations: list[Obs]
    frames: int
    ocr_reads: dict[str, int] = field(default_factory=dict)
    seconds: float = 0.0


def scan_frames(fs: Iterable[np.ndarray], step_ms: int, engine: ocr.OcrEngine,
                regions: Iterable[Region] = REGIONS, start_ms: int = 0, upscale: int = 1,
                on_frame: Callable[[int], None] | None = None) -> ScanResult:
    t0 = time.monotonic()
    regions = list(regions)
    readings: list[tuple[int, Reading]] = []
    last: dict[str, tuple[int, np.ndarray, list[Reading]]] = {}
    reads = {r.name: 0 for r in regions}
    diffs: list[float] = []
    prev_small = None
    n = 0
    for i, f in enumerate(fs):
        n = i + 1
        t = start_ms + i * step_ms
        small = f[::20, ::20].mean(axis=2)
        diffs.append(0.0 if prev_small is None else float(np.abs(small - prev_small).mean()))
        prev_small = small
        for r in regions:
            c = crop(f, r)
            sig = _sig(c)
            prev = last.get(r.name)
            changed = prev is None or float(np.abs(sig - prev[1]).mean()) > CHANGE
            if prev is not None and (not changed or t - prev[0] < r.every_ms):
                readings += [(t, x) for x in prev[2]]  # same picture: same readings
                continue
            parse = PARSERS[r.name]
            if upscale > 1:
                c = np.repeat(np.repeat(c, upscale, axis=0), upscale, axis=1)
            rows = ocr.group_rows(engine.read(c))
            got = [x for x in (parse(row.text, row.conf, row.parts) for row in rows) if x]
            reads[r.name] += 1
            last[r.name] = (t, sig, got)
            readings += [(t, x) for x in got]
        if on_frame:
            on_frame(n)
    obs = merge_readings([(t, x) for t, x in readings if x.kind != "health"], step_ms)
    obs += health_drops([(t, x) for t, x in readings if x.kind == "health"])
    for o in scene_cuts(np.asarray(diffs, dtype=np.float32), step_ms):
        o.t_ms += start_ms
        o.end_ms += start_ms
        obs.append(o)
    obs.sort(key=lambda o: (o.t_ms, o.kind))
    return ScanResult(obs, n, reads, round(time.monotonic() - t0, 2))


def scan(src: Path, w: int, h: int, duration_ms: int, engine: ocr.OcrEngine, fps: float = 2.0,
         start_ms: int = 0, dur_ms: int | None = None,
         on_progress: Callable[[float, str], None] | None = None) -> ScanResult:
    ow, oh = out_size(w, h)
    step = round(1000 / fps)
    total = max(1, int((dur_ms or duration_ms - start_ms) / step))
    chunks = stream_ffmpeg(decode_args(src, fps, w, h, start_ms, dur_ms), ow * oh * 3 * 4)

    def tick(n: int) -> None:
        if on_progress and n % 10 == 0:
            on_progress(min(0.99, n / total), "reading the HUD")

    return scan_frames(frames(chunks, ow, oh), step, engine, start_ms=start_ms,
                       upscale=2 if h < LOW_RES_H else 1, on_frame=tick)

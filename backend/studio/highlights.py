"""Cheap highlight signals (M5): where in a long recording is something probably happening?

Signals, not judgements (rule 6). Each moment carries the evidence that produced it:
- `comms_spike`: the comms tracks (voice_chat / my_mic / player:*) get much louder than their
  recent level, i.e. someone shouted.
- `killfeed`: the killfeed region of the picture changed, so *something* was added to it. It does
  not say who killed whom: that would need reading Riot's icons.
- `laughter`: a transcript line contains laughter ("haha", "lmao", "[laughter]"); only where a
  transcript exists.
Moments close together are merged and ranked; each suggests a clip window around it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from studio.media.ffmpeg import stream_ffmpeg

HOP_MS = 100
SR = 8000
KF_FPS = 4
KF_W, KF_H = 96, 64


@dataclass(frozen=True)
class Signal:
    t_ms: int
    kind: str  # comms_spike | killfeed | laughter
    score: float  # roughly "how unusual", ≥ 1
    evidence: str


@dataclass
class Moment:
    t_ms: int
    score: float
    start_ms: int
    end_ms: int
    signals: list[Signal] = field(default_factory=list)


# ---------- audio ----------


def comms_levels_args(src: Path, stream_indexes: Sequence[int]) -> list[str | Path]:
    """All comms streams mixed to mono 8 kHz s16 on stdout."""
    ins = "".join(f"[0:{i}]" for i in stream_indexes)
    if len(stream_indexes) == 1:
        graph = f"{ins}aresample={SR},pan=mono|c0=c0[a]"
    else:
        n = len(stream_indexes)
        graph = f"{ins}amix=inputs={n}:normalize=0,aresample={SR},pan=mono|c0=c0[a]"
    return ["-i", src, "-filter_complex", graph, "-map", "[a]", "-f", "s16le", "-acodec",
            "pcm_s16le", "pipe:1"]


def levels_db(chunks: Iterable[bytes]) -> np.ndarray:
    """RMS level in dBFS per 100 ms window from a raw s16 mono stream."""
    hop = SR * HOP_MS // 1000
    out: list[float] = []
    rest = b""
    for buf in chunks:
        buf = rest + buf
        n = len(buf) // (2 * hop)
        if n:
            x = np.frombuffer(buf[: n * 2 * hop], dtype="<i2").astype(np.float32) / 32768.0
            rms = np.sqrt((x.reshape(n, hop) ** 2).mean(axis=1))
            out.extend((20 * np.log10(np.maximum(rms, 1e-5))).tolist())
        rest = buf[n * 2 * hop:]
    return np.asarray(out, dtype=np.float32)


def comms_spikes(db: np.ndarray, rise_db: float = 12.0, min_ms: int = 300,
                 context_ms: int = 20_000) -> list[Signal]:
    """Stretches ≥ `min_ms` that sit `rise_db` above the median of the surrounding
    `context_ms` (and above -40 dBFS, so silence → whisper doesn't count)."""
    if db.size == 0:
        return []
    k = max(1, context_ms // HOP_MS)
    # rolling median via strided windows on a padded copy (fine for hours at 10 values/s)
    pad = np.pad(db, (k // 2, k // 2), mode="edge")
    step = max(1, k // 20)  # median every few windows, then hold: cheap and smooth enough
    base = np.empty_like(db)
    for i in range(0, db.size, step):
        base[i:i + step] = np.median(pad[i:i + k])
    base = np.maximum(base, -60.0)  # rise over digital silence isn't meaningful
    hot = (db - base >= rise_db) & (db > -40)
    out = []
    i = 0
    need = max(1, min_ms // HOP_MS)
    while i < db.size:
        if hot[i]:
            j = i
            while j < db.size and hot[j]:
                j += 1
            if j - i >= need:
                peak = i + int(np.argmax(db[i:j]))
                rise = float(db[peak] - base[peak])
                out.append(Signal(peak * HOP_MS, "comms_spike", round(rise / rise_db, 2),
                                  f"comms {rise:.0f} dB above the last {context_ms // 1000} s "
                                  f"for {(j - i) * HOP_MS} ms"))
            i = j
        else:
            i += 1
    return out


# ---------- killfeed ----------


def killfeed_args(src: Path, x: float, y: float, w: float, h: float) -> list[str | Path]:
    vf = (f"fps={KF_FPS},crop=iw*{w:.4f}:ih*{h:.4f}:iw*{x:.4f}:ih*{y:.4f},"
          f"scale={KF_W}:{KF_H},format=gray")
    return ["-i", src, "-vf", vf, "-an", "-f", "rawvideo", "pipe:1"]


def frame_diffs(chunks: Iterable[bytes]) -> np.ndarray:
    """Mean absolute difference between consecutive tiny gray frames (index i = frame i vs i-1)."""
    size = KF_W * KF_H
    prev = None
    out: list[float] = []
    rest = b""
    for buf in chunks:
        buf = rest + buf
        n = len(buf) // size
        for k in range(n):
            f = np.frombuffer(buf[k * size:(k + 1) * size], dtype=np.uint8).astype(np.int16)
            out.append(0.0 if prev is None else float(np.abs(f - prev).mean()))
            prev = f
        rest = buf[n * size:]
    return np.asarray(out, dtype=np.float32)


def killfeed_events(diffs: np.ndarray, fps: int = KF_FPS, min_gap_ms: int = 1500) -> list[Signal]:
    """Frames whose change stands far above the usual flicker (median + 6 × MAD, at least 4
    gray levels). A new killfeed line is a sudden change in a mostly static region."""
    if diffs.size < 3:
        return []
    med = float(np.median(diffs))
    mad = float(np.median(np.abs(diffs - med))) or 0.5
    thr = max(4.0, med + 6 * mad)
    out: list[Signal] = []
    last = -10**9
    for i in np.flatnonzero(diffs > thr):
        t = int(i * 1000 / fps)
        if t - last < min_gap_ms:
            continue
        last = t
        out.append(Signal(t, "killfeed", round(float(diffs[i]) / thr, 2),
                          "the killfeed area changed (a new line?)"))
    return out


# ---------- transcript ----------

_LAUGH = re.compile(r"\b(ha(ha)+|he(he)+|lo+l|lmf?ao+|rofl)\b|\[(laughter|laughs?)\]|\(laughs?\)",
                    re.I)


def laughter(segments: Iterable[tuple[int, str]]) -> list[Signal]:
    """(t_ms, text) transcript lines that contain laughter."""
    return [Signal(t, "laughter", 1.0, f"transcript: “{text.strip()[:60]}”")
            for t, text in segments if _LAUGH.search(text)]


# ---------- ranking ----------

WEIGHTS = {"comms_spike": 1.0, "killfeed": 0.8, "laughter": 1.2}


def rank_moments(signals: Iterable[Signal], duration_ms: int, merge_ms: int = 4000,
                 before_ms: int = 10_000, after_ms: int = 5000, top: int = 15) -> list[Moment]:
    """Cluster signals within `merge_ms`, score = Σ weight × score, with a bonus when different
    kinds agree. Each moment suggests [first − before, last + after] as a clip."""
    sig = sorted(signals, key=lambda s: s.t_ms)
    groups: list[list[Signal]] = []
    for s in sig:
        if groups and s.t_ms - groups[-1][-1].t_ms <= merge_ms:
            groups[-1].append(s)
        else:
            groups.append([s])
    moments = []
    for g in groups:
        score = sum(WEIGHTS.get(s.kind, 1.0) * min(s.score, 3.0) for s in g)
        kinds = {s.kind for s in g}
        score *= 1 + 0.5 * (len(kinds) - 1)
        best = max(g, key=lambda s: WEIGHTS.get(s.kind, 1.0) * s.score)
        a = max(0, g[0].t_ms - before_ms)
        b = min(duration_ms, g[-1].t_ms + after_ms) if duration_ms else g[-1].t_ms + after_ms
        moments.append(Moment(best.t_ms, round(score, 2), a, max(a + 1000, b), g))
    moments.sort(key=lambda m: -m.score)
    return moments[:top]


KILLFEED_REGION = (0.70, 0.08, 0.29, 0.22)  # x, y, w, h of the source frame; same as the HUD preset


def analyse(src: Path, duration_ms: int, comms_streams: Sequence[int],
            killfeed_region: tuple[float, float, float, float] | None = KILLFEED_REGION,
            transcript: Iterable[tuple[int, str]] = (), on_progress=None) -> list[Moment]:  # noqa: ANN001
    """All signals for one recording, streamed: memory stays flat for hour-long files."""
    sig: list[Signal] = []
    if comms_streams:
        db = levels_db(stream_ffmpeg(comms_levels_args(src, comms_streams), 64_000))
        sig += comms_spikes(db)
    if on_progress:
        on_progress(0.5, "killfeed")
    if killfeed_region:
        sig += killfeed_events(frame_diffs(stream_ffmpeg(killfeed_args(src, *killfeed_region),
                                                         KF_W * KF_H * 64)))
    sig += laughter(transcript)
    return rank_moments(sig, duration_ms)

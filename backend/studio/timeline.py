"""Edit list: clip timeline (authoring) -> output timeline (what the viewer sees).

Pure and deterministic. Mirrored by packages/composition/src/timeline.ts (preview + Remotion);
both are checked against packages/composition/src/timeline.cases.json.

Output = [teaser] + main pass, where the main pass plays the clip front to back and
  - speed ramps change the speed of their range,
  - freeze frames insert a held frame at `at_ms`,
  - replays insert a (slowed) repeat of [from_ms, to_ms] right after to_ms.
At one cut point, freezes come before replays (in list order).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Literal

from studio.schema.hooks import FreezeFrame, Hooks, Replay
from studio.schema.project import Composition

PieceKind = Literal["teaser", "main", "freeze", "replay"]


@dataclass(frozen=True)
class Piece:
    kind: PieceKind
    src_start_ms: int  # clip time
    src_end_ms: int
    speed: float  # 0 = frozen frame at src_start_ms
    out_start_ms: int
    out_end_ms: int
    label: str | None = None
    source_id: str | None = None  # G2: a replay shown from another POV

    @property
    def out_ms(self) -> int:
        return self.out_end_ms - self.out_start_ms


@dataclass
class EditList:
    pieces: list[Piece] = field(default_factory=list)
    flash_at_ms: int | None = None

    @property
    def duration_ms(self) -> int:
        return self.pieces[-1].out_end_ms if self.pieces else 0

    @property
    def is_identity(self) -> bool:
        return len(self.pieces) == 1 and self.pieces[0].speed == 1

    def map(self, t: int, side: Literal["start", "end"] = "start") -> int:
        """Clip time -> output time through the main pass. `side` decides which side of an
        insert (freeze/replay) a boundary lands on: starts after it, ends before it."""
        main = [p for p in self.pieces if p.kind == "main"]
        if not main:
            return 0
        for p in main:
            inside = (p.src_start_ms <= t < p.src_end_ms) if side == "start" else (
                p.src_start_ms < t <= p.src_end_ms)
            if inside:
                return p.out_start_ms + round((t - p.src_start_ms) / p.speed)
        if t <= main[0].src_start_ms:
            return main[0].out_start_ms
        return main[-1].out_end_ms

    def to_json(self) -> dict:
        return {"pieces": [asdict(p) for p in self.pieces], "duration_ms": self.duration_ms,
                "flash_at_ms": self.flash_at_ms}


def switch_times(el: EditList) -> list[int]:
    """Output times where the edit switches between teaser / main / freeze / replay (where
    transitions go). Mirrors timeline.ts::switchTimes. Speed ramps are not switches."""
    return [b.out_start_ms for a, b in zip(el.pieces, el.pieces[1:], strict=False)
            if a.kind != b.kind]


@dataclass(frozen=True)
class PovWindow:
    """Which part of another recording (a teammate POV, a voice file) lines up with the clip.
    file time = main time + offset. `lo`/`hi` = file times read; `lead_ms` = clip time before
    the recording starts (black / silence); after `hi` the last frame is held (video)."""

    lo: int
    hi: int
    lead_ms: int


def pov_window(in_ms: int, out_ms: int, offset_ms: int, duration_ms: int) -> PovWindow:
    """Mirrors pov.ts::povWindow; pinned by pov.cases.json."""
    a, b = in_ms + offset_ms, out_ms + offset_ms
    lo, hi = max(0, a), min(b, duration_ms)
    return PovWindow(lo=lo, hi=hi, lead_ms=lo - a)


def ms_to_frame(ms: float, fps: int) -> int:
    """props.ts::msToFrame exactly (Math.round on the same float ops)."""
    return math.floor(ms / 1000 * fps + 0.5)


@dataclass(frozen=True)
class PovPiece:
    """F4b: which recording a single-POV layout shows over [start_ms, end_ms) of clip time.
    Frames: [ms_to_frame(start), ms_to_frame(end)). Mirrors pov.ts::povCutSegments."""

    start_ms: int
    end_ms: int
    source_id: str


def pov_cut_segments(c: Composition) -> list[PovPiece]:
    """The clip split at `layout.pov_cuts` (one piece, the clip's source, when there are none or
    the layout is dual_pov, which ignores them)."""
    dur = c.clip.duration_ms
    cuts = [] if c.layout.type == "dual_pov" else c.layout.pov_cuts
    out, t, sid = [], 0, c.clip.source_id
    for x in cuts:
        if x.at_ms > t:
            out.append(PovPiece(t, x.at_ms, sid))
        t, sid = x.at_ms, x.source_id
    out.append(PovPiece(t, dur, sid))
    return out


WHOOSH_MAX_MS = 1500  # a transition whoosh plays at most this long (preview and render)


def transition_sfx(switches: list[int], duration_ms: int) -> list[tuple[int, int]]:
    """(output start, length) of the whoosh at each switch: centred on the transition.
    Mirrors transitions.ts::transitionSfx (floor of half the duration)."""
    return [(max(0, t - duration_ms // 2), WHOOSH_MAX_MS) for t in switches]


def build_edit_list(c: Composition) -> EditList:
    return build_edit_list_from_hooks(c.hooks, c.clip.duration_ms)


def build_edit_list_from_hooks(h: Hooks, dur: int) -> EditList:
    """The edit list for hooks on a clip of `dur` ms (mirrors timeline.ts::buildEditList)."""
    el = EditList()
    out = 0

    def add(kind: PieceKind, a: int, b: int, speed: float, label: str | None = None,
            hold: int | None = None, source_id: str | None = None) -> None:
        nonlocal out
        length = hold if speed == 0 else round((b - a) / speed)
        if not length or length <= 0:
            return
        el.pieces.append(Piece(kind, a, b, speed, out, out + length, label, source_id))
        out += length

    if h.cold_open:
        co = h.cold_open
        add("teaser", co.from_ms, min(co.to_ms, dur), co.speed, co.label)
        el.flash_at_ms = out if h.flash_ms else None

    cuts = {0, dur}
    for r in h.speed_ramps:
        cuts |= {min(r.from_ms, dur), min(r.to_ms, dur)}
    inserts: dict[int, list[FreezeFrame | Replay]] = {}
    for f in h.freeze_frames:
        cuts.add(f.at_ms)
        inserts.setdefault(f.at_ms, []).append(f)
    for rp in h.replays:
        cuts.add(rp.to_ms)
        inserts.setdefault(rp.to_ms, []).append(rp)

    def emit_inserts(t: int) -> None:
        items = inserts.get(t, [])
        for f in (i for i in items if isinstance(i, FreezeFrame)):
            add("freeze", t, t, 0, f.label, hold=f.hold_ms)
        for rp in (i for i in items if isinstance(i, Replay)):
            add("replay", rp.from_ms, rp.to_ms, rp.speed, rp.label, source_id=rp.source_id)

    def speed_at(t: int) -> float:
        for r in h.speed_ramps:
            if r.from_ms <= t < r.to_ms:
                return r.speed
        return 1.0

    pts = sorted(cuts)
    for a, b in zip(pts, pts[1:], strict=False):
        emit_inserts(a)
        add("main", a, b, speed_at(a))
    emit_inserts(dur)
    return el


def replay_key(source_id: str, a: int, b: int) -> str:
    """G2: names the base video of a replay from another POV (mirrors timeline.ts::replayKey)."""
    return f"{source_id}@{a}-{b}"


def alt_replays(c: Composition, el: EditList) -> list[tuple[str, str, int, int]]:
    """G2: (key, source_id, from_ms, to_ms) of each replay shown from another POV."""
    out: dict[str, tuple[str, str, int, int]] = {}
    for p in el.pieces:
        if p.kind == "replay" and p.source_id and p.source_id != c.clip.source_id:
            k = replay_key(p.source_id, p.src_start_ms, p.src_end_ms)
            out[k] = (k, p.source_id, p.src_start_ms, p.src_end_ms)
    return list(out.values())


def music_span(c: Composition, el: EditList) -> tuple[int, int | None]:
    """D-068: output (start, end) of the music; end None = to the end of the Short. Both are
    clip times mapped like an overlay's (mirrors timeline.ts::musicSpan)."""
    m = c.audio.music
    if m is None:
        return 0, None
    a = el.map(m.start_ms)
    return a, None if m.end_ms is None else max(a + 1, el.map(m.end_ms, "end"))


def music_drop_ranges(c: Composition, el: EditList) -> list[tuple[int, int]]:
    """F6: output ranges where the music is silent (mirrors timeline.ts::musicDropRanges).
    Drops are clip time and play once, through the main pass (like an overlay)."""
    m = c.audio.music
    out = [(el.map(d.start_ms), el.map(d.end_ms, "end")) for d in (m.drops if m else [])]
    return [(a, b) for a, b in out if b > a]


def mapped_composition(c: Composition, el: EditList | None = None) -> dict:
    """The composition as JSON with captions, overlays and asset-track starts moved to output
    time (what the FFmpeg mix and debugging tools need). Remotion maps on its own (timeline.ts)."""
    el = el or build_edit_list(c)
    d = c.model_dump(mode="json")
    if el.is_identity:
        return d

    def span(o: dict, s: str = "start_ms", e: str = "end_ms") -> None:
        a, b = el.map(o[s], "start"), el.map(o[e], "end")
        o[s], o[e] = a, max(b, a + 1)

    for seg in d["captions"]["segments"]:
        span(seg)
        for w in seg["words"]:
            span(w, "s", "e")
    for o in d["overlays"]:
        span(o)
    for t in d["audio"]["tracks"]:
        if t["kind"] != "source":
            t["start_ms"] = el.map(t["start_ms"])
    return d

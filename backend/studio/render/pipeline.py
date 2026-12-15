"""project.json -> final MP4.

  1 extract   reuse or create the CFR window extract covering the clip      (FFmpeg)
  2 base      layout applied, clip-trimmed, 1080x1920, no audio            (FFmpeg)
  3 mix       source audio re-timed by the edit list, sfx/meme/asset tracks at mapped times,
              gains, fades, ducking, loudness → mix.wav                     (FFmpeg)
  4 overlay   edit list (teaser/freeze/replay/ramps), zoom punches, memes, captions,
              title, logo over the base video                               (Remotion)
  5 mux       Remotion video + mix.wav (AAC)                                (FFmpeg)
  6 validate  dims, fps, duration ±1 frame, audio, loudness, full decode
  7 report    <output>.report.json next to the MP4

Sources/assets are resolved through a `Resolver` so the same pipeline serves the DB-backed app
and headless `studio render project.json` (paths relative to the JSON).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from studio.media.audio_mix import (
    EditSpan,
    MixTrack,
    build_premix,
    encode_peak_safe,
    render_mix,
)
from studio.media.encoder import detect_h264_encoder, run_encode
from studio.media.ffmpeg import FFmpegError, run_ffmpeg
from studio.media.ingest import ExtractResult
from studio.media.layout_ffmpeg import SecondPov, base_video_args
from studio.media.normalize import extract_window
from studio.media.probe import ProbeResult, probe
from studio.media.source_ref import SourceFingerprint
from studio.profanity import bleep_ranges, voice_track_ids
from studio.render.cover import suggest_covers
from studio.render.remotion_bridge import run_remotion
from studio.render.validate import ValidationReport, validate_output
from studio.schema import Composition
from studio.schema.overlays import Meme, Sfx
from studio.schema.project import Source
from studio.timeline import (
    EditList,
    alt_replays,
    build_edit_list,
    ms_to_frame,
    music_drop_ranges,
    music_span,
    pov_cut_segments,
    pov_window,
    switch_times,
    transition_sfx,
)

VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv"}

log = logging.getLogger("studio.render")
Progress = Callable[[float, str], None]

STAGES = [("extract", 0.12), ("base", 0.18), ("mix", 0.08), ("overlay", 0.5), ("mux", 0.04),
          ("validate", 0.08)]


@dataclass
class ResolvedSource:
    path: Path
    info: ProbeResult
    asset_id: str  # used to name/reuse extracts
    ref: SourceFingerprint | None = None


class Resolver(Protocol):
    work_root: Path  # where extracts live (shared across renders of a project)

    def source(self, src: Source) -> ResolvedSource: ...
    def asset(self, asset_id: str | None, path: str | None) -> Path: ...


class FileResolver:
    """Headless: paths in project.json are relative to the JSON file."""

    def __init__(self, base_dir: Path, work_root: Path):
        self.base_dir = base_dir
        self.work_root = work_root

    def _p(self, p: str) -> Path:
        q = Path(p)
        return q if q.is_absolute() else (self.base_dir / q).resolve()

    def source(self, src: Source) -> ResolvedSource:
        if not src.path:
            raise ValueError(f"source {src.id}: headless render needs `path`")
        path = self._p(src.path)
        key = hashlib.sha1(str(path).encode()).hexdigest()[:12]
        return ResolvedSource(path=path, info=probe(path), asset_id=f"file-{key}")

    def asset(self, asset_id: str | None, path: str | None) -> Path:
        if not path:
            raise ValueError(f"asset {asset_id}: headless render needs `path`")
        return self._p(path)


class RenderReport(BaseModel):
    ok: bool
    output: str
    duration_ms: int
    encoder: str
    composition_sha1: str
    extract: dict
    timings_s: dict[str, float]
    mix: dict
    validation: ValidationReport
    covers: list[dict] = []  # suggested cover frames (output ms + jpg next to the MP4)
    encoder_fallback: str | None = None  # D-069A: why NVENC was dropped for libx264 midway


_EXTRACT_RE = re.compile(r"^(?P<asset>.+)\.(?P<s>\d+)-(?P<e>\d+)\.mkv$")


def find_extract(work_root: Path, asset_id: str, in_ms: int, out_ms: int) -> ExtractResult | None:
    """Reuse any existing extract of this asset whose window covers [in, out]."""
    best = None
    for p in (work_root / "work").glob(f"{asset_id}.*-*.mkv"):
        m = _EXTRACT_RE.match(p.name)
        if not m or m["asset"] != asset_id:
            continue
        s, e = int(m["s"]), int(m["e"])
        if s <= in_ms and out_ms <= e and (best is None or (e - s) < (best[1] - best[0])):
            best = (s, e, p)
    if best is None:
        return None
    s, e, p = best
    return ExtractResult(path=str(p), start_ms=s, end_ms=e, fps=0, encoder="cached")


def ensure_extract(rs: ResolvedSource, work_root: Path, in_ms: int, out_ms: int,
                   on_progress: Callable[[float], None] | None = None) -> ExtractResult:
    found = find_extract(work_root, rs.asset_id, in_ms, out_ms)
    if found:
        return found
    from studio.config import get_settings

    # extract_range writes under ProjectPaths; for headless renders use work_root directly
    window = extract_window(in_ms, out_ms, rs.info.duration_ms, get_settings().extract_pad_ms)
    from studio.media.encoder import detect_h264_encoder as _enc
    from studio.media.normalize import extract_args
    from studio.media.source_ref import require_source
    from studio.storage import ensure_free_space

    if rs.ref is not None:
        require_source(rs.ref)
    (work_root / "work").mkdir(parents=True, exist_ok=True)
    dst = work_root / "work" / f"{rs.asset_id}.{window.start_ms}-{window.end_ms}.mkv"
    est = int((rs.info.bit_rate or 50_000_000) / 8 * window.duration_ms / 1000 * 2)
    ensure_free_space(work_root, needed_bytes=est)
    tmp = dst.with_name(dst.stem + ".part.mkv")
    enc, _ = run_encode(lambda e: extract_args(rs.path, tmp, rs.info, window, e), _enc(),
                        duration_ms=window.duration_ms, on_progress=on_progress)
    tmp.replace(dst)
    return ExtractResult(path=str(dst), start_ms=window.start_ms, end_ms=window.end_ms,
                         fps=rs.info.video.cfr_fps if rs.info.video else 0, encoder=enc)


@dataclass
class SyncedSource:
    """A source positioned on the clip timeline: read `ex` from `seek_ms`, after `lead_ms` of
    silence/black when the recording starts after the clip does."""

    rs: ResolvedSource
    ex: ExtractResult
    seek_ms: int
    lead_ms: int = 0

    def stream(self, stream_index: int) -> str:
        # extracts map video first, then the source's audio streams in order
        m = {a.index: 1 + i for i, a in enumerate(self.rs.info.audio)}
        if stream_index not in m:
            raise ValueError(f"source has no audio stream {stream_index}")
        return str(m[stream_index])


def sync_source(c: Composition, src: Source, resolver: Resolver,
                on_progress: Callable[[float], None] | None = None) -> SyncedSource:
    """Extract the window of `src` that lines up with the clip (offset = src time - main time)."""
    rs = resolver.source(src)
    off = 0 if src.id == c.clip.source_id else src.sync_offset_ms
    w = pov_window(c.clip.in_ms, c.clip.out_ms, off, rs.info.duration_ms)
    if w.hi - w.lo < 100:
        a, b = c.clip.in_ms + off, c.clip.out_ms + off
        raise ValueError(f"source {src.id}: with sync offset {off} ms it doesn't cover the clip "
                         f"({a}–{b} ms of a {rs.info.duration_ms} ms recording)")
    ex = ensure_extract(rs, resolver.work_root, w.lo, w.hi, on_progress)
    return SyncedSource(rs=rs, ex=ex, seek_ms=w.lo - ex.start_ms, lead_ms=w.lead_ms)


def frozen_gameplay(povs: list[tuple], clip_ms: int, el: EditList):  # noqa: ANN201
    """A3: stretches where a POV's own picture doesn't change (paused replay, a stalled capture),
    measured on the source window, so intended freeze hooks don't count. Output-time ranges.
    `povs`: (label, synced source) for the whole clip, or (label, synced source, a, b) for the
    clip-time piece [a, b) it is on screen (F4b POV cuts)."""
    from studio.render import qa

    per: dict[str, list] = {}
    for label, ss, *span in povs:
        a, b = span if span else (0, clip_ms)
        t0 = max(a, ss.lead_ms)  # before the recording starts it's black, not frozen
        dur = b - t0
        if dur < qa.FREEZE_MIN_S * 1000:
            per.setdefault(label, [])
            continue
        err = run_ffmpeg(qa.freeze_args(Path(ss.ex.path), ss.seek_ms + t0 - ss.lead_ms, dur),
                         loglevel="info")
        per.setdefault(label, []).extend(
            (el.map(t0 + x, "start"), el.map(t0 + y, "end")) for x, y in qa.parse_freeze(err, dur))
    return qa.frozen_check(list(per.items()))


def _mix_tracks(c: Composition, synced: dict[str, SyncedSource], resolver: Resolver,
                el: EditList) -> tuple[list[MixTrack], MixTrack | None]:
    """Source + speaker tracks stay on the clip timeline (the mix re-times them with the edit
    list); narration, sfx and meme audio are placed at their output-time positions."""
    tracks: list[MixTrack] = []
    for t in c.audio.tracks:
        if t.mute:
            continue
        if t.kind == "source":
            ss = synced.get(t.source_id or "")
            if ss is None:
                raise ValueError(f"track {t.id}: source {t.source_id} is not available")
            tracks.append(MixTrack(id=t.id, path=Path(ss.ex.path), stream=ss.stream(
                t.stream_index or 0), seek_ms=ss.seek_ms, start_ms=ss.lead_ms,
                gain_db=t.gain_db, fade_in_ms=t.fade_in_ms, fade_out_ms=t.fade_out_ms,
                kind=t.kind, label=t.label))
        elif t.kind == "speaker":
            pos = c.clip.in_ms + t.sync_offset_ms  # file time at clip start
            tracks.append(MixTrack(id=t.id, path=resolver.asset(t.asset_id, t.path), stream="a:0",
                                   seek_ms=max(0, pos), start_ms=max(0, -pos),
                                   gain_db=t.gain_db, fade_in_ms=t.fade_in_ms,
                                   fade_out_ms=t.fade_out_ms, kind=t.kind, label=t.label))
        else:
            tracks.append(MixTrack(id=t.id, path=resolver.asset(t.asset_id, t.path), stream="a:0",
                                   start_ms=el.map(t.start_ms), gain_db=t.gain_db,
                                   fade_in_ms=t.fade_in_ms, fade_out_ms=t.fade_out_ms,
                                   kind=t.kind, label=t.label))
    for o in c.overlays:
        if isinstance(o, Sfx) or (isinstance(o, Meme) and not o.muted):
            path = resolver.asset(o.asset_id, o.path)
            if isinstance(o, Meme) and path.suffix.lower() not in VIDEO_EXTS:
                continue
            a, b = el.map(o.start_ms), el.map(o.end_ms, "end")
            tracks.append(MixTrack(id=o.id, path=path, stream="a:0", start_ms=a,
                                   length_ms=max(1, b - a), gain_db=getattr(o, "gain_db", 0.0),
                                   kind="sfx"))
    tr = c.transition
    if tr.sfx_asset_id:  # a whoosh centred on every switch (a cut can have one too)
        path = resolver.asset(tr.sfx_asset_id, None)
        for i, (start, length) in enumerate(transition_sfx(switch_times(el), tr.duration_ms)):
            tracks.append(MixTrack(id=f"transition{i}", path=path, stream="a:0",
                                   start_ms=start, length_ms=length,
                                   gain_db=tr.sfx_gain_db, kind="sfx"))
    music = None
    if c.audio.music:
        m = c.audio.music
        a, b = music_span(c, el)  # D-068: the end (clip time) bounds it like an sfx's end
        music = MixTrack(id="music", path=resolver.asset(m.asset_id, m.path), stream="a:0",
                         seek_ms=m.source_offset_ms, start_ms=a, kind="music",
                         loop=m.loop, mute_ranges=tuple(music_drop_ranges(c, el)),
                         length_ms=None if b is None else max(1, b - a), fade_out_end_ms=b)
    return tracks, music


def hook_ranges(c: Composition, el: EditList) -> list[tuple[int, int]]:
    """Output ranges of the punchlines: freezes, replays, zoom punches (cover-frame bonus)."""
    out = [(p.out_start_ms, p.out_end_ms) for p in el.pieces if p.kind in ("freeze", "replay")]
    out += [(el.map(o.start_ms), el.map(o.end_ms, "end")) for o in c.overlays
            if o.type == "zoom_punch"]
    return out


def beat_grid(c: Composition, el: EditList) -> dict | None:
    """The music's beats on the output timeline (mirrors beats.ts::beatGridOut): memes can
    pulse on them. Uses the analysis stored in `audio.music` (bpm + first beat)."""
    m = c.audio.music
    if not m or not m.bpm:
        return None
    period = 60000 / m.bpm
    phase = (el.map(m.start_ms) + (m.beat_offset_ms or 0) - m.source_offset_ms) % period
    return {"periodMs": period, "phaseMs": phase}


def single_layout(c: Composition):  # noqa: ANN201
    """The layout for one POV on its own (a replay from another angle): dual becomes a centre
    crop; POV cuts don't apply inside the replay."""
    lay = c.layout
    return lay.model_copy(update={"type": "center_crop" if lay.type == "dual_pov" else lay.type,
                                  "pov_cuts": []})


def _replay_bases(c: Composition, replays: list, synced: dict, main: SyncedSource,
                  work_dir: Path, enc) -> dict[str, str]:  # noqa: ANN001
    """G2: one small base video per replay from another POV: that recording alone over the
    replay's clip range, through the same per-source graph as POV cuts (sync, black lead-in,
    held last frame, cleanup), so frame k = clip frame (first frame + k)."""
    fps = c.output.fps
    out: dict[str, str] = {}
    for i, (key, sid, a, b) in enumerate(replays):
        so = synced[sid]
        if so.rs.info.video is None:
            raise ValueError(f"replay from {sid}: the recording has no video")
        fa, fb = ms_to_frame(a, fps), ms_to_frame(b, fps)
        a_ms = round(fa * 1000 / fps)
        lead = max(0, so.lead_ms - a_ms)
        seek = so.seek_ms + max(0, a_ms - so.lead_ms)
        other = SecondPov(path=Path(so.ex.path), video_index=0, src_w=so.rs.info.video.width,
                          src_h=so.rs.info.video.height, seek_ms=seek, lead_ms=lead,
                          cleanup=c.source(sid).cleanup)
        name = f"replay_{i}.mp4"
        length = max(1, round((fb - fa) * 1000 / fps))
        mi = main.rs.info.video
        enc, _ = run_encode(lambda e, name=name, length=length, a_ms=a_ms, fa=fa, fb=fb,
                            other=other, mi=mi: base_video_args(
            Path(main.ex.path), work_dir / name, video_index=0, src_w=mi.width, src_h=mi.height,
            layout=single_layout(c), fps=fps, seek_ms=main.seek_ms + a_ms, duration_ms=length,
            encoder=e, quality=16, cleanup=c.source(c.clip.source_id).cleanup,
            pov_pieces=[(0, fb - fa, 1)], others=[other]), enc, duration_ms=length)
        out[key] = f"asset:{name}"
    return out


# D-069A: what a render writes into its work dir (never anything else there: `studio render
# --work` may be a folder the creator chose). Extracts live elsewhere and are reused.
SCRATCH_FILES = ("base.mp4", "video.mp4", "mix.wav", "premix.wav")
SCRATCH_GLOBS = ("ov_*", "replay_*.mp4", "logo.*")


def clean_scratch(work_dir: Path) -> int:
    """Remove a render's own scratch files from `work_dir`; returns the bytes freed."""
    freed = 0
    files = [work_dir / n for n in SCRATCH_FILES]
    for g in SCRATCH_GLOBS:
        files += list(work_dir.glob(g))
    for f in files:
        try:
            freed += f.stat().st_size
            f.unlink()
        except FileNotFoundError:
            pass
    return freed


def failure_hint(e: BaseException) -> str | None:
    """D-069A: one actionable line for the failures seen most on a creator's machine."""
    # an ffmpeg failure: its stderr, not the command line (which names h264_nvenc whenever the
    # GPU encoder was chosen, whatever went wrong)
    text = e.stderr if isinstance(e, FFmpegError) and e.stderr else str(e)
    low = text.lower()
    if "no space left" in low or "disk full" in low:
        return "The disk filled up while rendering: free space (System → cleanup) and retry."
    if "nvenc" in low or "openencodesession" in low or "cuda" in low:
        return ("The GPU encoder (NVENC) failed: another app (OBS, Discord, a game) may hold its "
                "sessions or the GPU memory. Close it and retry, or set "
                "STUDIO_FORCE_ENCODER=libx264 to encode on the CPU.")
    if "cannot allocate memory" in low or "out of memory" in low or "exit -9" in low \
            or "exited with -9" in low or "sigkill" in low:
        return ("The system ran out of memory: close other apps, or lower the renderer's "
                "concurrency (STUDIO_RENDER_CONCURRENCY) and retry.")
    return None


def render_composition(
    c: Composition, out_path: Path, resolver: Resolver, work_dir: Path,
    on_progress: Progress | None = None, keep_work: bool = False,
) -> RenderReport:
    """Render `c` to `out_path`. On any failure or cancel (D-069A): the render's scratch and the
    partial output are removed (unless `keep_work`), and the exception carries
    `render_stage` / `render_encoder` / `render_timings` for the report."""
    state: dict = {"stage": "setup", "encoder": None, "timings": {}}
    try:
        return _render_composition(c, out_path, resolver, work_dir, on_progress, keep_work,
                                   state)
    except BaseException as e:
        if not keep_work:
            clean_scratch(work_dir)
        out_path.with_name(out_path.stem + ".part.mp4").unlink(missing_ok=True)
        try:
            e.render_stage = state["stage"]  # type: ignore[attr-defined]
            e.render_encoder = state["encoder"]  # type: ignore[attr-defined]
            e.render_timings = dict(state["timings"])  # type: ignore[attr-defined]
        except AttributeError:  # a built-in that takes no attributes
            pass
        raise


def _render_composition(
    c: Composition, out_path: Path, resolver: Resolver, work_dir: Path,
    on_progress: Progress | None, keep_work: bool, state: dict,
) -> RenderReport:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    timings: dict[str, float] = state["timings"]
    done = 0.0

    def stage(name: str) -> Callable[[float], None]:
        nonlocal done
        state["stage"] = name
        weight = dict(STAGES)[name]
        start = done

        def cb(f: float) -> None:
            if on_progress:
                on_progress(min(1.0, start + weight * max(0.0, min(1.0, f))), name)
        cb(0.0)
        done = start + weight
        return cb

    def timed(name: str, t0: float) -> None:
        timings[name] = round(time.monotonic() - t0, 2)

    el = build_edit_list(c)
    clip_ms = c.clip.duration_ms  # base video + source audio: clip timeline
    dur = el.duration_ms  # output

    t0 = time.monotonic()
    cb_ex = stage("extract")
    needed = {c.clip.source_id} | {t.source_id for t in c.audio.tracks
                                   if t.kind == "source" and not t.mute and t.source_id}
    second_id = c.layout.dual.second_source_id if c.layout.type == "dual_pov" else None
    if second_id:
        needed.add(second_id)
    pov_pieces = pov_cut_segments(c)  # F4b: one piece (the clip's source) without cuts
    needed |= {x.source_id for x in pov_pieces}
    replays_alt = alt_replays(c, el)  # G2: replays from another POV
    needed |= {sid for _, sid, _, _ in replays_alt}
    synced: dict[str, SyncedSource] = {}
    for i, sid in enumerate(sorted(needed, key=lambda x: x != c.clip.source_id)):
        synced[sid] = sync_source(c, c.source(sid), resolver,
                                  lambda f, i=i: cb_ex((i + f) / len(needed)))
    main = synced[c.clip.source_id]
    rs, ex = main.rs, main.ex
    if rs.info.video is None:
        raise ValueError("source has no video")
    timed("extract", t0)
    second = None
    if second_id:
        s2 = synced[second_id]
        if s2.rs.info.video is None:
            raise ValueError(f"source {second_id} has no video")
        second = SecondPov(path=Path(s2.ex.path), video_index=0, src_w=s2.rs.info.video.width,
                           src_h=s2.rs.info.video.height, seek_ms=s2.seek_ms, lead_ms=s2.lead_ms,
                           cleanup=c.source(second_id).cleanup)

    others: list[SecondPov] = []
    order: list[str] = []
    pieces = None
    if len(pov_pieces) > 1 or pov_pieces[0].source_id != c.clip.source_id:
        order = [sid for sid in dict.fromkeys(x.source_id for x in pov_pieces)
                 if sid != c.clip.source_id]
        for sid in order:
            so = synced[sid]
            if so.rs.info.video is None:
                raise ValueError(f"source {sid} has no video")
            others.append(SecondPov(path=Path(so.ex.path), video_index=0,
                                    src_w=so.rs.info.video.width, src_h=so.rs.info.video.height,
                                    seek_ms=so.seek_ms, lead_ms=so.lead_ms,
                                    cleanup=c.source(sid).cleanup))
        fps_ = c.output.fps
        pieces = [(ms_to_frame(x.start_ms, fps_), ms_to_frame(x.end_ms, fps_),
                   0 if x.source_id == c.clip.source_id else 1 + order.index(x.source_id))
                  for x in pov_pieces]

    t0 = time.monotonic()
    enc = detect_h264_encoder()
    state["encoder"] = enc
    base = work_dir / "base.mp4"
    enc, why = run_encode(lambda e: base_video_args(
        Path(ex.path), base, video_index=0, src_w=rs.info.video.width,
        src_h=rs.info.video.height, layout=c.layout, fps=c.output.fps,
        seek_ms=main.seek_ms, duration_ms=clip_ms, encoder=e, quality=16, second=second,
        cleanup=c.source(c.clip.source_id).cleanup, pov_pieces=pieces, others=others),
        enc, duration_ms=clip_ms, on_progress=stage("base"))
    if why:  # D-069A: NVENC failed mid-session; the rest of this render stays on the CPU
        state["encoder"], state["fallback"] = enc, why
    replay_bases = _replay_bases(c, replays_alt, synced, main, work_dir, enc)
    timed("base", t0)

    t0 = time.monotonic()
    cb = stage("mix")
    tracks, music = _mix_tracks(c, synced, resolver, el)
    bleeps: list[tuple[int, int]] = []
    if c.profanity.bleep != "off":
        bleeps, untimed = bleep_ranges(c, el)
        voices = voice_track_ids(c)
        tracks = [dataclasses.replace(t, mute_ranges=tuple(bleeps)) if t.id in voices else t
                  for t in tracks]
    edit = None if el.is_identity else [
        EditSpan(p.src_start_ms, p.src_end_ms, p.speed, p.out_ms) for p in el.pieces]
    plan = build_premix(tracks, dur, music=music, edit=edit, clip_ms=clip_ms,
                        music_fade_in_ms=c.audio.music.fade_in_ms if c.audio.music else 0,
                        music_fade_out_ms=c.audio.music.fade_out_ms if c.audio.music else 0,
                        ducking=c.audio.ducking, master_fade_in_ms=c.audio.master_fade_in_ms,
                        master_fade_out_ms=c.audio.master_fade_out_ms,
                        bleep_tone=bleeps if c.profanity.bleep == "tone" else None)
    mix = work_dir / "mix.wav"
    mix_report = render_mix(plan, dur, mix, c.audio.loudness, work_dir, keep_premix=True)
    if c.profanity.bleep != "off":
        mix_report["bleeped"] = {"ranges_ms": bleeps, "words_without_times": untimed}
    cb(1.0)
    timed("mix", t0)

    t0 = time.monotonic()
    props: dict = {"composition": c.model_dump(mode="json"), "mode": "render",
                   "baseVideoSrc": "asset:base.mp4", "showSafeZone": False}
    if replay_bases:
        props["replayBases"] = replay_bases
    from studio.media.cleanup import cleanup_geom

    g1 = cleanup_geom(rs.info.video.width, rs.info.video.height,
                      c.source(c.clip.source_id).cleanup)
    g2 = cleanup_geom(second.src_w, second.src_h, second.cleanup) if second and second.cleanup \
        else None
    grid = beat_grid(c, el)
    if grid:
        props["beatGrid"] = grid
    props["povDims"] = {"main": [g1.w, g1.h],
                        "second": [g2.w, g2.h] if g2 else
                        ([second.src_w, second.src_h] if second else None)}
    if others:
        dims = {}
        for sid, o in zip(order, others, strict=True):
            g = cleanup_geom(o.src_w, o.src_h, o.cleanup) if o.cleanup else None
            dims[sid] = [g.w, g.h] if g else [o.src_w, o.src_h]
        props["povDims"]["others"] = dims
    if c.branding.logo_asset_id or c.branding.logo_path:
        logo = resolver.asset(c.branding.logo_asset_id, c.branding.logo_path)
        shutil.copyfile(logo, work_dir / f"logo{logo.suffix.lower()}")
        props["logoSrc"] = f"asset:logo{logo.suffix.lower()}"
    assets: dict[str, dict] = {}
    for o in c.overlays:
        if isinstance(o, Meme):
            key = o.asset_id or o.path or ""
            if key in assets:
                continue
            f = resolver.asset(o.asset_id, o.path)
            name = f"ov_{hashlib.sha1(key.encode()).hexdigest()[:12]}{f.suffix.lower()}"
            shutil.copyfile(f, work_dir / name)
            assets[key] = {"src": f"asset:{name}", "video": f.suffix.lower() in VIDEO_EXTS}
    props["assets"] = assets
    agents = sorted({p.agent_id for p in c.roster.players})
    found = resolver.portraits(agents) if agents and hasattr(resolver, "portraits") else {}
    props["portraits"] = {}
    for agent, f in found.items():
        name = f"ov_portrait_{agent}{f.suffix.lower()}"
        shutil.copyfile(f, work_dir / name)
        props["portraits"][agent] = f"asset:{name}"
    video = work_dir / "video.mp4"
    run_remotion(props, video, work_dir, crf=min(c.output.crf_or_cq, 23),
                 on_progress=stage("overlay"))
    timed("overlay", t0)

    t0 = time.monotonic()
    cb = stage("mux")
    tmp_out = out_path.with_name(out_path.stem + ".part.mp4")
    # E1: measure the encoded audio's true peak, lower loudnorm's ceiling / the gain if needed
    mix_report["encoded"] = encode_peak_safe(
        video, mix, tmp_out, bitrate_kbps=c.output.audio_bitrate_kbps, dur_ms=dur,
        loudness=c.audio.loudness, mix_report=mix_report)
    if mix_report.get("premix"):
        Path(mix_report.pop("premix")).unlink(missing_ok=True)
    tmp_out.replace(out_path)
    cb(1.0)
    timed("mux", t0)

    t0 = time.monotonic()
    cb = stage("validate")
    ln = c.audio.loudness
    validation = validate_output(out_path, width=c.output.width, height=c.output.height,
                                 fps=c.output.fps, duration_ms=dur,
                                 target_lufs=ln.target_lufs if ln.enabled and
                                 mix_report.get("normalized") else None,
                                 true_peak_db=ln.true_peak_db if ln.enabled else None,
                                 peak_fix=mix_report.get("encoded"))
    cb(0.6)
    if pieces:  # F4b: each recording only where it is on screen
        names = {c.clip.source_id: "your POV"} | {
            sid: ("the teammate's POV" if len(order) == 1 else f"teammate POV {i + 1}")
            for i, sid in enumerate(order)}
        povs = [(names[x.source_id], synced[x.source_id], x.start_ms, x.end_ms)
                for x in pov_pieces]
    else:
        povs = [("your POV", main)] + ([("the teammate's POV", synced[second_id])]
                                       if second_id else [])
    validation.checks.append(frozen_gameplay(povs, clip_ms, el))
    validation.ok = all(ch.ok or ch.warning for ch in validation.checks)
    try:
        covers = [asdict(x) for x in suggest_covers(out_path, dur, hook_ranges(c, el))]
    except Exception as e:  # suggestions only: never fail a finished render for them
        log.warning("cover suggestions failed: %s", e)
        covers = []
    cb(1.0)
    timed("validate", t0)

    report = RenderReport(covers=covers, 
        ok=validation.ok, output=str(out_path), duration_ms=dur, encoder=enc,
        encoder_fallback=state.get("fallback"),
        composition_sha1=hashlib.sha1(c.model_dump_json().encode()).hexdigest(),
        extract=ex.model_dump(), timings_s=timings, mix=mix_report, validation=validation)
    out_path.with_suffix(".report.json").write_text(report.model_dump_json(indent=2))
    if not keep_work:
        clean_scratch(work_dir)  # replay bases and the logo too (D-069A)
    return report


def load_composition(path: Path) -> Composition:
    return Composition.model_validate(json.loads(path.read_text()))

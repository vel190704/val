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

import hashlib
import json
import logging
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from studio.media.audio_mix import EditSpan, MixTrack, build_premix, render_mix
from studio.media.encoder import detect_h264_encoder
from studio.media.ffmpeg import run_ffmpeg
from studio.media.ingest import ExtractResult
from studio.media.layout_ffmpeg import base_video_args
from studio.media.normalize import extract_window
from studio.media.probe import ProbeResult, probe
from studio.media.source_ref import SourceFingerprint
from studio.render.remotion_bridge import run_remotion
from studio.render.validate import ValidationReport, validate_output
from studio.schema import Composition
from studio.schema.overlays import Meme, Sfx
from studio.schema.project import Source
from studio.timeline import EditList, build_edit_list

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
    enc = _enc()
    run_ffmpeg(extract_args(rs.path, tmp, rs.info, window, enc), duration_ms=window.duration_ms,
               on_progress=on_progress)
    tmp.replace(dst)
    return ExtractResult(path=str(dst), start_ms=window.start_ms, end_ms=window.end_ms,
                         fps=rs.info.video.cfr_fps if rs.info.video else 0, encoder=enc)


def _mix_tracks(c: Composition, rs: ResolvedSource, ex: ExtractResult, resolver: Resolver,
                el: EditList) -> tuple[list[MixTrack], MixTrack | None]:
    """Source tracks stay on the clip timeline (the mix re-times them with the edit list);
    asset tracks, sfx and meme audio are placed at their output-time positions."""
    seek = c.clip.in_ms - ex.start_ms
    # the extract maps video first, then the source's audio streams in order
    stream_map = {a.index: 1 + i for i, a in enumerate(rs.info.audio)}
    tracks: list[MixTrack] = []
    for t in c.audio.tracks:
        if t.mute:
            continue
        if t.kind == "source":
            if t.source_id != c.clip.source_id:
                log.warning("track %s: other sources arrive in M3; skipped", t.id)
                continue
            if t.stream_index not in stream_map:
                raise ValueError(f"track {t.id}: source has no audio stream {t.stream_index}")
            tracks.append(MixTrack(id=t.id, path=Path(ex.path), stream=str(stream_map[
                t.stream_index]), seek_ms=seek, gain_db=t.gain_db, fade_in_ms=t.fade_in_ms,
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
    music = None
    if c.audio.music:
        m = c.audio.music
        music = MixTrack(id="music", path=resolver.asset(m.asset_id, m.path), stream="a:0",
                         seek_ms=m.source_offset_ms, start_ms=el.map(m.start_ms), kind="music",
                         loop=m.loop)
    return tracks, music


def render_composition(
    c: Composition, out_path: Path, resolver: Resolver, work_dir: Path,
    on_progress: Progress | None = None, keep_work: bool = False,
) -> RenderReport:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    timings: dict[str, float] = {}
    done = 0.0

    def stage(name: str) -> Callable[[float], None]:
        nonlocal done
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
    src = c.source(c.clip.source_id)
    rs = resolver.source(src)
    if rs.info.video is None:
        raise ValueError("source has no video")

    t0 = time.monotonic()
    ex = ensure_extract(rs, resolver.work_root, c.clip.in_ms, c.clip.out_ms, stage("extract"))
    timed("extract", t0)

    t0 = time.monotonic()
    enc = detect_h264_encoder()
    base = work_dir / "base.mp4"
    run_ffmpeg(base_video_args(
        Path(ex.path), base, video_index=0, src_w=rs.info.video.width,
        src_h=rs.info.video.height, layout=c.layout, fps=c.output.fps,
        seek_ms=c.clip.in_ms - ex.start_ms, duration_ms=clip_ms, encoder=enc, quality=16),
        duration_ms=clip_ms, on_progress=stage("base"))
    timed("base", t0)

    t0 = time.monotonic()
    cb = stage("mix")
    tracks, music = _mix_tracks(c, rs, ex, resolver, el)
    edit = None if el.is_identity else [
        EditSpan(p.src_start_ms, p.src_end_ms, p.speed, p.out_ms) for p in el.pieces]
    plan = build_premix(tracks, dur, music=music, edit=edit, clip_ms=clip_ms,
                        music_fade_in_ms=c.audio.music.fade_in_ms if c.audio.music else 0,
                        music_fade_out_ms=c.audio.music.fade_out_ms if c.audio.music else 0,
                        ducking=c.audio.ducking, master_fade_in_ms=c.audio.master_fade_in_ms,
                        master_fade_out_ms=c.audio.master_fade_out_ms)
    mix = work_dir / "mix.wav"
    mix_report = render_mix(plan, dur, mix, c.audio.loudness, work_dir)
    cb(1.0)
    timed("mix", t0)

    t0 = time.monotonic()
    props: dict = {"composition": c.model_dump(mode="json"), "mode": "render",
                   "baseVideoSrc": "asset:base.mp4", "showSafeZone": False}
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
    video = work_dir / "video.mp4"
    run_remotion(props, video, work_dir, crf=min(c.output.crf_or_cq, 23),
                 on_progress=stage("overlay"))
    timed("overlay", t0)

    t0 = time.monotonic()
    cb = stage("mux")
    tmp_out = out_path.with_name(out_path.stem + ".part.mp4")
    run_ffmpeg(["-i", video, "-i", mix, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                "-c:a", "aac", "-b:a", f"{c.output.audio_bitrate_kbps}k", "-ar", "48000",
                "-t", f"{dur / 1000:.3f}", "-movflags", "+faststart", tmp_out])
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
                                 true_peak_db=ln.true_peak_db if ln.enabled else None)
    cb(1.0)
    timed("validate", t0)

    report = RenderReport(
        ok=validation.ok, output=str(out_path), duration_ms=dur, encoder=enc,
        composition_sha1=hashlib.sha1(c.model_dump_json().encode()).hexdigest(),
        extract=ex.model_dump(), timings_s=timings, mix=mix_report, validation=validation)
    out_path.with_suffix(".report.json").write_text(report.model_dump_json(indent=2))
    if not keep_work:
        for name in ("base.mp4", "video.mp4", "mix.wav"):
            (work_dir / name).unlink(missing_ok=True)
        for f in work_dir.glob("ov_*"):
            f.unlink(missing_ok=True)
    return report


def load_composition(path: Path) -> Composition:
    return Composition.model_validate(json.loads(path.read_text()))

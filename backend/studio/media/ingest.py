"""Ingest + extract orchestration (filesystem only; the worker adds DB bookkeeping)."""

from __future__ import annotations

import logging
import shutil
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from studio.config import get_settings
from studio.media.contact_sheet import contact_sheet_commands
from studio.media.encoder import detect_h264_encoder, run_encode
from studio.media.ffmpeg import run_ffmpeg
from studio.media.normalize import extract_args, extract_window
from studio.media.probe import ProbeResult, probe
from studio.media.proxy import proxy_args
from studio.media.source_ref import SourceFingerprint, fingerprint, require_source
from studio.storage import ProjectPaths, ensure_free_space

log = logging.getLogger("studio.ingest")
Progress = Callable[[float, str], None]  # (fraction, stage)


def _noop(_f: float, _s: str) -> None:
    pass


SourceMode = Literal["reference", "copy"]


class IngestResult(BaseModel):
    asset_id: str
    source_mode: SourceMode
    source_path: str  # absolute; the original (reference) or the storage copy (copy)
    source: SourceFingerprint
    original_filename: str
    proxy_path: str
    contact_sheet_path: str
    probe: ProbeResult


class AudioIngestResult(BaseModel):
    asset_id: str
    source_mode: SourceMode
    source_path: str
    source: SourceFingerprint
    original_filename: str
    probe: ProbeResult


def ingest_audio_file(src: Path, project_id: str, asset_id: str,
                      mode: SourceMode = "reference") -> AudioIngestResult:
    """Music / narration / (M2) sfx: probe + fingerprint (+ copy). No proxy needed."""
    src = Path(src).expanduser().resolve(strict=True)
    info = probe(src, scan_vfr=False)
    if not info.audio:
        raise ValueError(f"{src.name} has no audio stream")
    paths = ProjectPaths.for_project(project_id).ensure()
    media = src
    if mode == "copy":
        dst = paths.asset(asset_id, src.suffix)
        if src != dst.resolve():
            ensure_free_space(paths.root, needed_bytes=src.stat().st_size)
            shutil.copyfile(src, dst)
        media = dst
    return AudioIngestResult(asset_id=asset_id, source_mode=mode, source_path=str(media),
                             source=fingerprint(media), original_filename=src.name, probe=info)


class ExtractResult(BaseModel):
    path: str
    start_ms: int
    end_ms: int
    fps: int
    encoder: str


def estimate_proxy_bytes(info: ProbeResult) -> int:
    """Upper-ish bound for the 540p proxy: ~4 Mb/s video + 128 kb/s per audio track, ×1.5."""
    bps = 4_000_000 + 128_000 * len(info.audio)
    return int(bps / 8 * info.duration_ms / 1000 * 1.5) + 2 * 1024**2  # + contact sheet/thumbs


def ingest_file(
    src: Path,
    project_id: str,
    asset_id: str | None = None,
    mode: SourceMode = "reference",
    on_progress: Progress = _noop,
) -> IngestResult:
    """(copy into storage, or reference in place) → probe → proxy → contact sheet.

    Reference mode never writes anywhere near the original, so read-only mounts are fine.
    The free-space check counts only bytes this job writes (proxy, plus the copy in copy mode).
    """
    src = Path(src).expanduser().resolve(strict=True)
    asset_id = asset_id or str(uuid.uuid4())
    paths = ProjectPaths.for_project(project_id).ensure()

    on_progress(0.0, "probe")
    info = probe(src)
    if info.video is None:
        raise ValueError(f"{src.name} has no video stream")
    needed = estimate_proxy_bytes(info)

    if mode == "copy":
        dst = paths.source(asset_id, src.suffix)
        if src != dst.resolve():
            ensure_free_space(paths.root, needed_bytes=needed + src.stat().st_size)
            on_progress(0.02, "copy")
            tmp = dst.with_suffix(dst.suffix + ".part")
            shutil.copyfile(src, tmp)  # streams via sendfile; never loads into memory
            tmp.rename(dst)
        else:
            ensure_free_space(paths.root, needed_bytes=needed)
        media = dst
    else:
        ensure_free_space(paths.root, needed_bytes=needed)
        media = src
    on_progress(0.05, "fingerprint")
    ref = fingerprint(media)

    encoder = detect_h264_encoder()
    proxy = paths.proxy(asset_id)
    audio_outs = {a.index: paths.preview_audio(asset_id, a.index) for a in info.audio}
    run_encode(  # D-069A: NVENC failing now falls back to libx264
        lambda e: proxy_args(media, proxy, info, e, get_settings().proxy_height, audio_outs),
        encoder,
        duration_ms=info.duration_ms,
        on_progress=lambda f: on_progress(0.1 + 0.8 * f, "proxy"),
    )
    sheet = paths.contact_sheet(asset_id)
    on_progress(0.9, "contact_sheet")
    with tempfile.TemporaryDirectory(dir=paths.root / "work") as td:
        for args in contact_sheet_commands(media, sheet, info, Path(td)):
            run_ffmpeg(args)
    on_progress(1.0, "done")
    return IngestResult(
        asset_id=asset_id,
        source_mode=mode,
        source_path=str(media),
        source=ref,
        original_filename=src.name,
        proxy_path=str(proxy),
        contact_sheet_path=str(sheet),
        probe=info,
    )


def extract_range(
    src: Path,
    project_id: str,
    asset_id: str,
    in_ms: int,
    out_ms: int,
    info: ProbeResult | None = None,
    ref: SourceFingerprint | None = None,
    on_progress: Progress = _noop,
) -> ExtractResult:
    """CFR re-encode of [in − pad, out + pad] with all audio streams (decision D-002).

    If `ref` is given the source is verified (stat + partial hash) before reading.
    """
    if ref is not None:
        require_source(ref)
    info = info or probe(src)
    if info.video is None:
        raise ValueError("source has no video stream")
    window = extract_window(in_ms, out_ms, info.duration_ms, get_settings().extract_pad_ms)
    paths = ProjectPaths.for_project(project_id).ensure()
    dst = paths.extract(asset_id, window.start_ms, window.end_ms)
    # rough upper bound: source bitrate × window, ×2 for re-encode at high quality, + PCM audio
    est = int((info.bit_rate or 50_000_000) / 8 * window.duration_ms / 1000 * 2)
    est += len(info.audio) * 48000 * 2 * 2 * window.duration_ms // 1000
    ensure_free_space(paths.root, needed_bytes=est)
    encoder = detect_h264_encoder()
    tmp = dst.with_name(dst.stem + ".part.mkv")
    encoder, _ = run_encode(
        lambda e: extract_args(src, tmp, info, window, e), encoder,
        duration_ms=window.duration_ms,
        on_progress=lambda f: on_progress(f, "extract"),
    )
    tmp.rename(dst)
    return ExtractResult(
        path=str(dst), start_ms=window.start_ms, end_ms=window.end_ms,
        fps=info.video.cfr_fps, encoder=encoder,
    )

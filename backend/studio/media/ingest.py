"""Ingest + extract orchestration (filesystem only; the worker adds DB bookkeeping)."""

from __future__ import annotations

import logging
import shutil
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from studio.config import get_settings
from studio.media.contact_sheet import contact_sheet_commands
from studio.media.encoder import detect_h264_encoder
from studio.media.ffmpeg import run_ffmpeg
from studio.media.normalize import extract_args, extract_window
from studio.media.probe import ProbeResult, probe
from studio.media.proxy import proxy_args
from studio.storage import ProjectPaths, ensure_free_space

log = logging.getLogger("studio.ingest")
Progress = Callable[[float, str], None]  # (fraction, stage)


def _noop(_f: float, _s: str) -> None:
    pass


class IngestResult(BaseModel):
    asset_id: str
    source_path: str
    proxy_path: str
    contact_sheet_path: str
    probe: ProbeResult


class ExtractResult(BaseModel):
    path: str
    start_ms: int
    end_ms: int
    fps: int
    encoder: str


def ingest_file(
    src: Path,
    project_id: str,
    asset_id: str | None = None,
    on_progress: Progress = _noop,
) -> IngestResult:
    """Copy into storage (unless already there) → probe → proxy → contact sheet."""
    src = Path(src)
    asset_id = asset_id or str(uuid.uuid4())
    paths = ProjectPaths.for_project(project_id).ensure()
    dst = paths.source(asset_id, src.suffix)

    if src.resolve() != dst.resolve():
        size = src.stat().st_size
        ensure_free_space(paths.root, needed_bytes=size + size // 2)  # copy + proxy headroom
        on_progress(0.0, "copy")
        tmp = dst.with_suffix(dst.suffix + ".part")
        shutil.copyfile(src, tmp)  # streams via sendfile; never loads into memory
        tmp.rename(dst)
    else:
        ensure_free_space(paths.root, needed_bytes=dst.stat().st_size // 2)

    on_progress(0.05, "probe")
    info = probe(dst)
    if info.video is None:
        raise ValueError(f"{src.name} has no video stream")

    encoder = detect_h264_encoder()
    proxy = paths.proxy(asset_id)
    run_ffmpeg(
        proxy_args(dst, proxy, info, encoder, get_settings().proxy_height),
        duration_ms=info.duration_ms,
        on_progress=lambda f: on_progress(0.1 + 0.8 * f, "proxy"),
    )
    sheet = paths.contact_sheet(asset_id)
    on_progress(0.9, "contact_sheet")
    with tempfile.TemporaryDirectory(dir=paths.root / "work") as td:
        for args in contact_sheet_commands(dst, sheet, info, Path(td)):
            run_ffmpeg(args)
    on_progress(1.0, "done")
    return IngestResult(
        asset_id=asset_id,
        source_path=str(dst),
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
    on_progress: Progress = _noop,
) -> ExtractResult:
    """CFR re-encode of [in − pad, out + pad] with all audio streams (decision D-002)."""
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
    run_ffmpeg(
        extract_args(src, tmp, info, window, encoder),
        duration_ms=window.duration_ms,
        on_progress=lambda f: on_progress(f, "extract"),
    )
    tmp.rename(dst)
    return ExtractResult(
        path=str(dst), start_ms=window.start_ms, end_ms=window.end_ms,
        fps=info.video.cfr_fps, encoder=encoder,
    )

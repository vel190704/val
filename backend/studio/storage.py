"""Storage layout + free-space guard.

storage/projects/<project_id>/
  source/<asset_id>.<ext>        original, byte-for-byte copy
  proxy/<asset_id>.mp4           540p H.264 faststart browser proxy
  proxy/<asset_id>.sheet.jpg     contact sheet
  proxy/<asset_id>.a<idx>.m4a    per-audio-stream preview audio (browser preview mixing)
  assets/<asset_id>.<ext>        generated/added audio (TTS narration, music copies)
  work/<asset_id>.<in>-<out>.mkv CFR range extract used for render/transcribe
  renders/<render_id>.mp4
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from studio.config import get_settings

SUBDIRS = ("source", "proxy", "work", "renders", "assets")


class InsufficientDiskSpace(RuntimeError):
    pass


def _fmt_gb(n: int) -> str:
    return f"{n / 1024**3:.2f} GB"


def ensure_free_space(path: Path, needed_bytes: int = 0, min_free: int | None = None) -> int:
    """Raise InsufficientDiskSpace unless `needed_bytes` fits and `min_free` remains afterwards."""
    min_free = get_settings().min_free_bytes if min_free is None else min_free
    probe_dir = path
    while not probe_dir.exists():
        probe_dir = probe_dir.parent
    free = shutil.disk_usage(probe_dir).free
    if free - needed_bytes < min_free:
        raise InsufficientDiskSpace(
            f"Not enough disk space on {probe_dir}: {_fmt_gb(free)} free, this job needs "
            f"~{_fmt_gb(needed_bytes)} and at least {_fmt_gb(min_free)} must stay free. "
            "Delete old projects/renders in storage/ or set STUDIO_MIN_FREE_BYTES."
        )
    return free


@dataclass(frozen=True)
class ProjectPaths:
    root: Path

    @classmethod
    def for_project(cls, project_id: str) -> ProjectPaths:
        return cls(get_settings().project_dir(project_id))

    def ensure(self) -> ProjectPaths:
        for d in SUBDIRS:
            (self.root / d).mkdir(parents=True, exist_ok=True)
        return self

    def source(self, asset_id: str, ext: str) -> Path:
        return self.root / "source" / f"{asset_id}{ext.lower()}"

    def proxy(self, asset_id: str) -> Path:
        return self.root / "proxy" / f"{asset_id}.mp4"

    def preview_audio(self, asset_id: str, stream_index: int) -> Path:
        return self.root / "proxy" / f"{asset_id}.a{stream_index}.m4a"

    def asset(self, asset_id: str, ext: str) -> Path:
        return self.root / "assets" / f"{asset_id}{ext.lower()}"

    def contact_sheet(self, asset_id: str) -> Path:
        return self.root / "proxy" / f"{asset_id}.sheet.jpg"

    def extract(self, asset_id: str, start_ms: int, end_ms: int) -> Path:
        return self.root / "work" / f"{asset_id}.{start_ms}-{end_ms}.mkv"

    def render(self, render_id: str) -> Path:
        return self.root / "renders" / f"{render_id}.mp4"

"""Read-only folder browser limited to STUDIO_SOURCE_ROOTS, for picking clips in reference mode."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException

from studio.api.schemas import FsEntry, FsListing
from studio.config import get_settings

router = APIRouter(tags=["fs"])

MEDIA_EXTS = {".mkv", ".mp4", ".mov", ".webm", ".avi", ".m4v", ".ts", ".flv",
              ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus",
              ".png", ".jpg", ".jpeg", ".webp", ".gif"}


def ensure_under_roots(path: str | Path) -> Path:
    """Resolve and require the path to sit under a configured source root (403 otherwise)."""
    try:
        p = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as e:
        raise HTTPException(404, f"path not found: {path}") from e
    for root in get_settings().source_root_paths:
        if p == root or p.is_relative_to(root):
            return p
    raise HTTPException(403, f"{p} is outside the allowed source folders (STUDIO_SOURCE_ROOTS)")


@router.get("/fs", response_model=FsListing)
def list_dir(path: str | None = None) -> FsListing:
    roots = get_settings().source_root_paths
    if not path:
        return FsListing(path=None, parent=None, entries=[
            FsEntry(name=str(r), path=str(r), is_dir=True) for r in roots if r.exists()])
    p = ensure_under_roots(path)
    if not p.is_dir():
        raise HTTPException(400, "not a directory")
    entries: list[FsEntry] = []
    try:
        children = sorted(p.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower()))
    except PermissionError as e:
        raise HTTPException(403, f"cannot read {p}") from e
    for c in children:
        if c.name.startswith("."):
            continue
        try:
            if c.is_dir():
                entries.append(FsEntry(name=c.name, path=str(c), is_dir=True))
            elif c.suffix.lower() in MEDIA_EXTS:
                entries.append(FsEntry(name=c.name, path=str(c), is_dir=False,
                                       size_bytes=c.stat().st_size))
        except OSError:
            continue
    parent = None if p in roots else str(p.parent)
    return FsListing(path=str(p), parent=parent, entries=entries)

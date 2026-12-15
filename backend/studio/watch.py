"""J1: watched folders → draft projects (D-062).

Off unless the creator turns it on. A watched folder must sit under STUDIO_SOURCE_ROOTS. Files are
only ever stat'ed and partially hashed (the reference-ingest fingerprint), never written, moved or
renamed. A recording is imported once it has stopped changing: the same size + mtime on two scans
in a row and its mtime at least `settle_s` old (OBS is still writing it before that). Files that
were already in the folder when it was added are listed as `existing` and imported only when the
creator asks. A file whose fingerprint matches media already in the studio is a `duplicate`: it is
listed with the asset it matches and never imported twice.

Each import makes one draft project (`origin = "watch"`) with the file referenced in place and
an ingest job queued. Which drafts are the same match is J2's question (studio/match.py), never
assumed here.
"""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime
from pathlib import Path

from sqlmodel import Session, select

from studio.config import get_settings
from studio.db.models import MediaAsset, Project, WatchedFile, utcnow
from studio.db.session import as_utc
from studio.media.source_ref import partial_hash

SETTINGS_KEY = "watch"
VIDEO_EXTS = {".mkv", ".mp4", ".mov", ".webm", ".avi", ".m4v", ".ts", ".flv"}
TEMP_SUFFIXES = (".part", ".tmp", ".crdownload")
DEFAULTS: dict = {
    "enabled": False,
    "folders": [],  # [{"path": abs, "added_at": iso, "recursive": bool}]
    "settle_s": 30,  # a file must be this old (mtime) and unchanged across two scans
    "interval_s": 20,  # how often the worker scans while idle
    "min_bytes": 1024 * 1024,  # smaller files are ignored (aborted recordings)
}
MAX_DEPTH = 3  # recursive folders: OBS date sub-folders, not a whole drive


class WatchError(ValueError):
    pass


# ---------------------------------------------------------------- config


def get_config(s: Session) -> dict:
    from studio.db.models import AppSetting

    row = s.get(AppSetting, SETTINGS_KEY)
    cfg = {**DEFAULTS, **(row.value if row and row.value else {})}
    cfg["folders"] = [dict(f) for f in cfg.get("folders") or []]
    return cfg


def _under_roots(p: Path) -> bool:
    return any(p == r or p.is_relative_to(r) for r in get_settings().source_root_paths)


def set_config(s: Session, body: dict, now: datetime | None = None) -> dict:
    """Validate and save. A newly added folder gets `added_at` = now: files older than that are
    `existing`, not imported on their own."""
    from studio.db.models import AppSetting

    old = {f["path"]: f for f in get_config(s)["folders"]}
    now = now or utcnow()
    folders = []
    for f in body.get("folders") or []:
        raw = f.get("path") if isinstance(f, dict) else f
        if not isinstance(raw, str) or not raw.strip():
            raise WatchError("a folder needs a path")
        try:
            p = Path(raw).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as e:
            raise WatchError(f"folder not found: {raw}") from e
        if not p.is_dir():
            raise WatchError(f"not a folder: {p}")
        if not _under_roots(p):
            raise WatchError(f"{p} is outside the allowed source folders (STUDIO_SOURCE_ROOTS)")
        if p == Path.home().resolve():
            raise WatchError("watch a recordings folder, not the whole home folder")
        key = str(p)
        if key in (x["path"] for x in folders):
            continue
        folders.append({"path": key,
                        "added_at": old.get(key, {}).get("added_at") or now.isoformat(),
                        "recursive": bool(f.get("recursive")) if isinstance(f, dict) else False})
    cfg = {"enabled": bool(body.get("enabled", False)), "folders": folders,
           "settle_s": _int(body, "settle_s", 5, 3600),
           "interval_s": _int(body, "interval_s", 5, 3600),
           "min_bytes": _int(body, "min_bytes", 0, 1024**3)}
    row = s.get(AppSetting, SETTINGS_KEY) or AppSetting(key=SETTINGS_KEY)
    row.value, row.updated_at = cfg, utcnow()
    s.add(row)
    s.commit()
    return cfg


def _int(body: dict, key: str, lo: int, hi: int) -> int:
    v = body.get(key, DEFAULTS[key])
    try:
        v = int(v)
    except (TypeError, ValueError) as e:
        raise WatchError(f"{key} must be a number") from e
    if not lo <= v <= hi:
        raise WatchError(f"{key} must be between {lo} and {hi}")
    return v


# ---------------------------------------------------------------- scanning


def list_videos(folder: Path, recursive: bool) -> list[Path]:
    """Video files in a folder (hidden and temp files skipped). Never follows symlinked dirs."""
    out: list[Path] = []

    def walk(d: Path, depth: int) -> None:
        try:
            entries = list(os.scandir(d))
        except OSError:
            return
        for e in entries:
            if e.name.startswith((".", "~")):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if recursive and depth < MAX_DEPTH:
                        walk(Path(e.path), depth + 1)
                elif e.is_file() and Path(e.name).suffix.lower() in VIDEO_EXTS \
                        and not e.name.lower().endswith(TEMP_SUFFIXES):
                    out.append(Path(e.path))
            except OSError:
                continue

    walk(folder, 0)
    return sorted(out)


def _parse_ts(v: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


def scan(s: Session, now: datetime | None = None, *, auto_import: bool = True) -> dict:
    """One pass over every watched folder. Returns counts + what was imported."""
    cfg = get_config(s)
    now = now or utcnow()
    counts = {"seen": 0, "new": 0, "imported": [], "duplicates": 0, "settling": 0,
              "missing_folders": []}
    seen_paths: set[str] = set()
    for f in cfg["folders"]:
        folder = Path(f["path"])
        if not folder.is_dir():
            counts["missing_folders"].append(f["path"])  # e.g. the Windows partition unmounted
            continue
        added_at = _parse_ts(f.get("added_at"))
        for p in list_videos(folder, bool(f.get("recursive"))):
            try:
                st = p.stat()
            except OSError:
                continue
            key = str(p)
            seen_paths.add(key)
            counts["seen"] += 1
            row = s.exec(select(WatchedFile).where(WatchedFile.path == key)).first()
            if row is None:
                mtime = datetime.fromtimestamp(st.st_mtime, UTC)
                existing = added_at is not None and mtime < added_at
                row = WatchedFile(folder=f["path"], path=key, size_bytes=st.st_size,
                                  mtime_ns=st.st_mtime_ns,
                                  status="existing" if existing else "settling",
                                  note="was in the folder before it was watched" if existing
                                  else "")
                s.add(row)
                counts["new"] += 1
                continue
            same = row.size_bytes == st.st_size and row.mtime_ns == st.st_mtime_ns
            if row.status in ("settling", "gone"):
                row.stable_scans = row.stable_scans + 1 if same else 0
                row.status = "settling"
                row.size_bytes, row.mtime_ns = st.st_size, st.st_mtime_ns
                row.updated_at = now
            elif not same and row.status in ("imported", "duplicate"):
                row.note = "the file changed after it was imported (re-check it in its project)"
                row.updated_at = now
            s.add(row)
            if row.status == "settling" and settled(row, now, cfg):
                if row.size_bytes < cfg["min_bytes"]:
                    row.status, row.note = "ignored", "too small to be a recording"
                elif auto_import:
                    res = import_file(s, row)
                    if res == "imported":
                        counts["imported"].append({"path": key, "project_id": row.project_id})
                    elif res == "duplicate":
                        counts["duplicates"] += 1
                else:
                    row.status = "ready"
            elif row.status == "settling":
                counts["settling"] += 1
    # files that were settling and vanished (renamed by OBS remux, deleted)
    for row in s.exec(select(WatchedFile).where(WatchedFile.status == "settling")).all():
        if row.path not in seen_paths and not Path(row.path).exists():
            row.status, row.note, row.updated_at = "gone", "the file disappeared", now
            s.add(row)
    s.commit()
    return counts


def settled(row: WatchedFile, now: datetime, cfg: dict) -> bool:
    """Unchanged on two scans and old enough: nothing is writing it any more."""
    age_s = now.timestamp() - row.mtime_ns / 1e9
    return row.stable_scans >= 1 and age_s >= cfg["settle_s"]


def find_duplicate(s: Session, path: str, size: int, phash: str) -> MediaAsset | None:
    """Media already in the studio with this file: the same path, or the same fingerprint
    (a copy or a renamed file). Merged projects count too (their media moved, not gone)."""
    q = select(MediaAsset).where(MediaAsset.kind == "video")
    for a in s.exec(q.where(MediaAsset.source_path == path)).all():
        return a
    for a in s.exec(q.where(MediaAsset.source_partial_hash == phash)).all():
        if (a.source_size_bytes or 0) == size:
            return a
    return None


def import_file(s: Session, row: WatchedFile, *, force: bool = False) -> str:
    """Make a draft project for one watched file. Returns imported | duplicate | error.
    `force` imports a duplicate anyway (the creator asked)."""
    from studio import services

    p = Path(row.path)
    try:
        if not _under_roots(p.resolve()):
            raise WatchError("outside the allowed source folders now")
        st = p.stat()
        row.size_bytes, row.mtime_ns = st.st_size, st.st_mtime_ns
        row.partial_hash = partial_hash(p, st.st_size)
    except (OSError, WatchError) as e:
        row.status, row.note, row.updated_at = "error", str(e)[:300], utcnow()
        s.add(row)
        s.commit()
        return "error"
    dup = None if force else find_duplicate(s, str(p), row.size_bytes, row.partial_hash)
    if dup is None and not force:
        twin = s.exec(select(WatchedFile).where(
            WatchedFile.partial_hash == row.partial_hash, WatchedFile.id != row.id,
            WatchedFile.status == "imported")).first()
        if twin is not None and twin.size_bytes == row.size_bytes:
            dup = s.get(MediaAsset, twin.asset_id) if twin.asset_id else None
            if dup is None:
                row.status, row.note = "duplicate", f"same file as {Path(twin.path).name}"
                row.updated_at = utcnow()
                s.add(row)
                s.commit()
                return "duplicate"
    if dup is not None:
        row.status, row.duplicate_of = "duplicate", dup.id
        row.project_id = dup.project_id
        row.note = f"already in the studio as {dup.original_filename}"
        row.updated_at = utcnow()
        s.add(row)
        s.commit()
        return "duplicate"
    proj = Project(title=draft_title(p), origin="watch")
    s.add(proj)
    s.commit()
    asset, _job = services.add_local_media(s, proj.id, p, "reference")
    row.status, row.project_id, row.asset_id = "imported", proj.id, asset.id
    row.note, row.updated_at = "", utcnow()
    s.add(row)
    s.commit()
    try:
        from studio import pipeline

        pipeline.on_imported(s, proj.id)
    except ImportError:  # pragma: no cover - J3 not present
        pass
    return "imported"


def draft_title(p: Path) -> str:
    """OBS names files by date ("2026-12-14 21-03-55.mkv"): keep it, readable."""
    stem = p.stem.replace("_", " ").strip()
    return f"Draft · {stem}"[:120]


def files(s: Session, status: str | None = None, limit: int = 300) -> list[WatchedFile]:
    q = select(WatchedFile).order_by(WatchedFile.first_seen_at.desc()).limit(limit)  # type: ignore[attr-defined]
    if status:
        q = q.where(WatchedFile.status == status)
    return list(s.exec(q).all())


def file_out(r: WatchedFile) -> dict:
    return {"id": r.id, "folder": r.folder, "path": r.path, "name": Path(r.path).name,
            "size_bytes": r.size_bytes, "mtime": datetime.fromtimestamp(r.mtime_ns / 1e9, UTC)
            if r.mtime_ns else None, "status": r.status, "project_id": r.project_id,
            "asset_id": r.asset_id, "duplicate_of": r.duplicate_of, "note": r.note,
            "first_seen_at": as_utc(r.first_seen_at)}


# ---------------------------------------------------------------- worker hook

_last_scan = 0.0


def maybe_scan(s: Session) -> dict | None:
    """Called by the worker while idle: scans at most every `interval_s`, only when enabled."""
    global _last_scan
    cfg = get_config(s)
    if not cfg["enabled"] or not cfg["folders"]:
        return None
    if time.monotonic() - _last_scan < cfg["interval_s"]:
        return None
    _last_scan = time.monotonic()
    return scan(s)

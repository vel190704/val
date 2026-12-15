"""J1: watched folders (studio/watch.py). Settings, the files seen, scan now, import / ignore."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from studio import watch
from studio.db.models import WatchedFile, utcnow
from studio.db.session import get_session

router = APIRouter(tags=["watch"])


@router.get("/watch")
def get_watch(s: Session = Depends(get_session)) -> dict:
    return watch.get_config(s)


@router.put("/watch")
def put_watch(body: dict, s: Session = Depends(get_session)) -> dict:
    """Folders must be under STUDIO_SOURCE_ROOTS. Files already in a newly added folder are
    listed as `existing`, not imported."""
    try:
        return watch.set_config(s, body)
    except watch.WatchError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/watch/files")
def list_files(status: str | None = None, s: Session = Depends(get_session)) -> list[dict]:
    return [watch.file_out(r) for r in watch.files(s, status)]


@router.post("/watch/scan")
def scan_now(s: Session = Depends(get_session)) -> dict:
    """Scan every watched folder once now (also works while watching is off: nothing is
    imported then, settled files show as `ready`)."""
    cfg = watch.get_config(s)
    if not cfg["folders"]:
        raise HTTPException(409, "add a folder to watch first")
    return watch.scan(s, auto_import=cfg["enabled"])


def _row(s: Session, file_id: str) -> WatchedFile:
    r = s.get(WatchedFile, file_id)
    if r is None:
        raise HTTPException(404, "file not found")
    return r


@router.post("/watch/files/{file_id}/import")
def import_one(file_id: str, force: bool = False, s: Session = Depends(get_session)) -> dict:
    """Import a listed file now (existing, ready, ignored, or a duplicate with `force`)."""
    r = _row(s, file_id)
    if r.status == "imported":
        raise HTTPException(409, "already imported")
    if r.status == "settling":
        raise HTTPException(409, "still being written: wait until it settles")
    if r.status == "duplicate" and not force:
        raise HTTPException(409, f"{r.note}; import it anyway with force")
    res = watch.import_file(s, r, force=force)
    if res == "error":
        raise HTTPException(409, r.note)
    return watch.file_out(r)


@router.post("/watch/files/{file_id}/ignore")
def ignore_one(file_id: str, s: Session = Depends(get_session)) -> dict:
    r = _row(s, file_id)
    if r.status == "imported":
        raise HTTPException(409, "already imported: delete or merge its draft project instead")
    r.status, r.note, r.updated_at = "ignored", "ignored by you", utcnow()
    s.add(r)
    s.commit()
    return watch.file_out(r)

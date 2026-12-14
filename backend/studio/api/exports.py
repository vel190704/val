"""H1: exports of finished renders (presets, cover frame, history) and comparing two renders."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from studio import export as ex
from studio import services
from studio.api.schemas import JobOut, RenderOut
from studio.config import get_settings
from studio.db.models import Export, JobType, Render
from studio.db.session import as_utc, get_session
from studio.worker import queue

router = APIRouter(tags=["exports"])


class ExportIn(BaseModel):
    preset: str | None = "youtube"
    width: int | None = None
    fps: int | None = None
    quality: str | None = None
    cover_ms: int | None = Field(None, ge=0, description="output time of the cover frame")


def _out(e: Export) -> dict:
    exists = bool(e.path) and Path(e.path).is_file()
    rep = e.report or {}
    return {"id": e.id, "project_id": e.project_id, "render_id": e.render_id,
            "job_id": e.job_id, "preset": e.preset,
            "preset_name": ex.PRESETS[e.preset][0] if e.preset in ex.PRESETS else "Custom",
            "settings": e.settings, "cover_ms": e.cover_ms, "status": e.status,
            "path": e.path, "file_exists": exists, "size_bytes": e.size_bytes, "report": rep,
            "file_url": f"/api/exports/{e.id}/file" if exists else None,
            "cover_url": f"/api/exports/{e.id}/cover" if exists and rep.get("cover") else None,
            "created_at": as_utc(e.created_at), "finished_at": as_utc(e.finished_at)}


@router.get("/export/presets")
def presets() -> list[dict]:
    return [{"id": k, "name": n, "description": d, "width": st.width, "height": st.height,
             "fps": st.fps, "quality": st.quality} for k, (n, d, st) in ex.PRESETS.items()]


@router.post("/renders/{render_id}/exports", status_code=201)
def create_export(render_id: str, body: ExportIn, s: Session = Depends(get_session)) -> dict:
    """Queue an export of a finished render. The master itself is never changed."""
    r = s.get(Render, render_id)
    if r is None or r.status != "succeeded":
        raise HTTPException(409, "only a finished render can be exported")
    val = (r.report or {}).get("validation") or {}
    try:
        preset, st = ex.resolve(body.preset, body.width, body.fps, body.quality,
                                master_fps=val.get("fps") or 30)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    dur = (r.report or {}).get("duration_ms")
    if body.cover_ms is not None and dur and body.cover_ms >= dur:
        raise HTTPException(422, "the cover frame is after the end of the render")
    e = Export(project_id=r.project_id, render_id=r.id, preset=preset,
               settings={"width": st.width, "fps": st.fps, "quality": st.quality},
               cover_ms=body.cover_ms)
    s.add(e)
    s.flush()
    job = queue.enqueue(s, JobType.export, {"export_id": e.id}, r.project_id)
    e.job_id = job.id
    s.add(e)
    s.commit()
    return {**_out(e), "job": JobOut.of(job).model_dump(mode="json")}


@router.get("/projects/{project_id}/exports")
def list_exports(project_id: str, s: Session = Depends(get_session)) -> list[dict]:
    services.get_project(s, project_id)
    rows = s.exec(select(Export).where(Export.project_id == project_id)
                  .order_by(col(Export.created_at).desc())).all()
    return [_out(e) for e in rows]


def _export(s: Session, export_id: str) -> Export:
    e = s.get(Export, export_id)
    if e is None:
        raise HTTPException(404, "export not found")
    return e


@router.get("/exports/{export_id}/file")
def export_file(export_id: str, s: Session = Depends(get_session)) -> FileResponse:
    e = _export(s, export_id)
    if not e.path or not Path(e.path).is_file():
        raise HTTPException(404, "the exported file is gone")
    return FileResponse(e.path, media_type="video/mp4", filename=Path(e.path).name)


@router.get("/exports/{export_id}/cover")
def export_cover(export_id: str, s: Session = Depends(get_session)) -> FileResponse:
    e = _export(s, export_id)
    name = (e.report or {}).get("cover")
    p = Path(e.path).with_name(name) if e.path and name else None
    if p is None or not p.is_file():
        raise HTTPException(404, "no cover for this export")
    return FileResponse(p, media_type="image/jpeg")


@router.delete("/exports/{export_id}", status_code=204)
def delete_export(export_id: str, delete_file: bool = False,
                  s: Session = Depends(get_session)) -> None:
    """Forget an export. Its files are deleted only when asked, and only inside the export
    folder (the cover and sidecar with it)."""
    e = _export(s, export_id)
    if e.status in ("queued", "running"):
        raise HTTPException(409, "this export is still being made")
    if delete_file and e.path:
        p = Path(e.path).resolve()
        root = get_settings().export_path.resolve()
        if not p.is_relative_to(root):
            raise HTTPException(409, "the file is outside the export folder: delete it by hand")
        for f in (p, p.with_suffix(".json"), p.with_suffix(".cover.jpg")):
            f.unlink(missing_ok=True)
    s.delete(e)
    s.commit()


@router.get("/projects/{project_id}/renders/compare")
def compare_renders(project_id: str, a: str, b: str, s: Session = Depends(get_session)) -> dict:
    """Two renders of this project side by side (facts only)."""
    ra, rb = s.get(Render, a), s.get(Render, b)
    if ra is None or rb is None or {ra.project_id, rb.project_id} != {project_id}:
        raise HTTPException(404, "both renders must belong to this project")
    da, db = (RenderOut.of(x).model_dump(mode="json") for x in (ra, rb))
    return {"a": a, "b": b, "rows": ex.compare(da, db)}

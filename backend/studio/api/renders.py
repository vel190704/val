from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from studio import compose, services
from studio.api.schemas import RenderOut
from studio.db.models import Render
from studio.db.session import get_session

router = APIRouter(tags=["renders"])


@router.get("/projects/{project_id}/renders", response_model=list[RenderOut])
def list_renders(project_id: str, s: Session = Depends(get_session)) -> list[RenderOut]:
    rows = s.exec(select(Render).where(Render.project_id == project_id)
                  .order_by(Render.created_at.desc())).all()
    return [RenderOut.of(r) for r in rows]


@router.get("/renders/{render_id}", response_model=RenderOut)
def get_render(render_id: str, s: Session = Depends(get_session)) -> RenderOut:
    r = s.get(Render, render_id)
    if r is None:
        raise HTTPException(404, "render not found")
    return RenderOut.of(r)


@router.get("/renders/{render_id}/file")
def render_file(render_id: str, s: Session = Depends(get_session)) -> FileResponse:
    r = s.get(Render, render_id)
    p = services.storage_abs(r.output_path) if r else None
    if p is None or not p.is_file():
        raise HTTPException(404, "render output not available")
    return FileResponse(p, media_type="video/mp4", filename=f"short-{render_id[:8]}.mp4")


@router.get("/renders/{render_id}/cover/{i}")
def render_cover(render_id: str, i: int, s: Session = Depends(get_session)) -> FileResponse:
    """A suggested cover frame (small JPEG written next to the MP4)."""
    r = s.get(Render, render_id)
    out = services.storage_abs(r.output_path) if r else None
    covers = ((r.report or {}).get("covers") or []) if r else []
    if out is None or not 0 <= i < len(covers) or not covers[i].get("file"):
        raise HTTPException(404, "no such cover suggestion")
    p = out.with_name(covers[i]["file"])
    if not p.is_file():
        raise HTTPException(404, "cover image missing")
    return FileResponse(p, media_type="image/jpeg")


# ---------- M6: batches + upload package ----------


class BatchItem(BaseModel):
    project_id: str
    variant_id: str | None = None


class BatchIn(BaseModel):
    items: list[BatchItem] = Field(default_factory=list, max_length=100)
    all_variants_of: list[str] = Field(
        default_factory=list, description="project ids: render as edited + every variant")


@router.post("/renders/batch", status_code=201)
def create_batch(body: BatchIn, s: Session = Depends(get_session)) -> dict:
    """Queue many renders at once (the worker still renders one at a time)."""
    from studio.db.models import new_id

    items = [(i.project_id, i.variant_id) for i in body.items]
    for pid in body.all_variants_of:
        c = compose.get_composition(services.get_project(s, pid))
        if c is None:
            raise HTTPException(409, f"project {pid}: pick a clip first")
        items += [(pid, None)] + [(pid, v.id) for v in c.variants]
    if not items:
        raise HTTPException(422, "nothing to render")
    if len(items) > 100:
        raise HTTPException(422, "at most 100 renders per batch")
    for pid, vid in items:  # validate everything before queueing anything
        c = compose.get_composition(services.get_project(s, pid))
        if c is None:
            raise HTTPException(409, f"project {pid}: pick a clip first")
        if vid is not None and vid not in {v.id for v in c.variants}:
            raise HTTPException(422, f"project {pid}: no variant {vid!r}")
    batch_id = new_id()
    renders = [RenderOut.of(services.queue_render(s, pid, vid, batch_id)[0])
               for pid, vid in items]
    return {"batch_id": batch_id, "renders": [r.model_dump(mode="json") for r in renders]}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str, s: Session = Depends(get_session)) -> dict:
    rows = s.exec(select(Render).where(Render.batch_id == batch_id)
                  .order_by(Render.created_at)).all()
    if not rows:
        raise HTTPException(404, "batch not found")
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.status] = counts.get(r.status, 0) + 1
    return {"batch_id": batch_id, "counts": counts,
            "renders": [RenderOut.of(r).model_dump(mode="json") for r in rows]}


@router.get("/renders/{render_id}/package")
def upload_package(render_id: str, s: Session = Depends(get_session)) -> dict:
    """Everything needed to upload the Short by hand: title, description (with credits), tags.
    Nothing is uploaded (rule 4)."""
    from studio.db.models import Project
    from studio.publish import package

    r = s.get(Render, render_id)
    if r is None or r.status != "succeeded":
        raise HTTPException(404, "no finished render")
    p = s.get(Project, r.project_id)
    c = compose.get_composition(p) if p else None
    if c is None:
        raise HTTPException(404, "project has no composition")
    return package(p.title, c.with_variant(r.variant_id), (r.report or {}).get("credits", []),
                   variant_name=r.variant_name)

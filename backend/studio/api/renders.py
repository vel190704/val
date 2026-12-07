from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlmodel import Session, select

from studio import services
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

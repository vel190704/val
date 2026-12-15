from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from studio import services
from studio.api.schemas import MediaOut, ProjectCreate, ProjectOut
from studio.db.models import MediaAsset, Project
from studio.db.session import get_session

router = APIRouter(tags=["projects"])


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectCreate, s: Session = Depends(get_session)) -> ProjectOut:
    return ProjectOut.of(services.create_project(s, body.title))


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(include_merged: bool = False,
                  s: Session = Depends(get_session)) -> list[ProjectOut]:
    """Drafts merged into another project (J2) are hidden unless asked for: kept, not deleted."""
    rows = s.exec(select(Project).order_by(Project.created_at.desc())).all()
    return [ProjectOut.of(p) for p in rows if include_merged or p.origin != "merged"]


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, s: Session = Depends(get_session)) -> ProjectOut:
    return ProjectOut.of(services.get_project(s, project_id))


@router.get("/projects/{project_id}/media", response_model=list[MediaOut])
def list_media(project_id: str, s: Session = Depends(get_session)) -> list[MediaOut]:
    services.get_project(s, project_id)
    rows = s.exec(select(MediaAsset).where(MediaAsset.project_id == project_id)
                  .order_by(MediaAsset.created_at)).all()
    out = []
    for a in rows:
        services.refresh_source_status(s, a)
        out.append(MediaOut.of(a, services.audio_streams(s, a.id)))
    return out

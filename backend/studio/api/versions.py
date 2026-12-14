"""Version history of a project's edit (phase D, studio/versions.py)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session

from studio import compose, services, versions
from studio.db.models import CompositionVersion
from studio.db.session import get_session

router = APIRouter(tags=["versions"])


class VersionOut(BaseModel):
    id: str
    label: str
    auto: bool
    created_at: datetime
    summary: dict

    @classmethod
    def of(cls, v: CompositionVersion) -> VersionOut:
        c = v.composition or {}
        clip = c.get("clip") or {}
        hooks = c.get("hooks") or {}
        return cls(id=v.id, label=v.label, auto=v.auto, created_at=v.created_at, summary={
            "clip_ms": (clip.get("out_ms") or 0) - (clip.get("in_ms") or 0),
            "layout": (c.get("layout") or {}).get("type"),
            "captions": len((c.get("captions") or {}).get("segments") or []),
            "overlays": len(c.get("overlays") or []),
            "hooks": len(hooks.get("freeze_frames") or []) + len(hooks.get("replays") or [])
            + len(hooks.get("speed_ramps") or []) + (1 if hooks.get("cold_open") else 0),
        })


class NameIn(BaseModel):
    label: str = Field(min_length=1, max_length=80)


def _version(s: Session, vid: str) -> CompositionVersion:
    v = s.get(CompositionVersion, vid)
    if v is None:
        raise HTTPException(404, "version not found")
    return v


@router.get("/projects/{project_id}/versions", response_model=list[VersionOut])
def list_versions(project_id: str, s: Session = Depends(get_session)):
    services.get_project(s, project_id)
    return [VersionOut.of(v) for v in versions.list_versions(s, project_id)]


@router.post("/projects/{project_id}/versions", response_model=VersionOut, status_code=201)
def save_version(project_id: str, body: NameIn, s: Session = Depends(get_session)):
    """Keep the current edit under a name (the editor saves pending edits first)."""
    p = services.get_project(s, project_id)
    if not p.composition:
        raise HTTPException(409, "nothing to save yet")
    v = versions.snapshot(s, p, body.label.strip())
    s.commit()
    s.refresh(v)
    return VersionOut.of(v)


@router.get("/versions/{version_id}")
def get_version(version_id: str, s: Session = Depends(get_session)) -> dict:
    return _version(s, version_id).composition


@router.post("/versions/{version_id}/restore")
def restore(version_id: str, s: Session = Depends(get_session)) -> dict:
    """Make this version the current edit. The current one is kept first ("before restoring")."""
    v = _version(s, version_id)
    p = services.get_project(s, v.project_id)
    try:
        c = compose.validate_for_project(s, p.id, v.composition)
    except compose.CompositionInvalid as e:
        raise HTTPException(409, f"this version can't be restored as it is: {e}") from e
    compose.save_composition(s, p, c, snapshot=f"before restoring “{v.label or 'a version'}”")
    return c.model_dump(mode="json")


@router.delete("/versions/{version_id}", status_code=204)
def delete(version_id: str, s: Session = Depends(get_session)) -> None:
    s.delete(_version(s, version_id))
    s.commit()

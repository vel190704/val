"""Presets (phase D, studio/presets.py): save a Short's style, apply it to another."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from studio import compose, presets, services
from studio.db.models import LibraryItem, Preset
from studio.db.session import get_session

router = APIRouter(tags=["presets"])


class PresetOut(BaseModel):
    id: str
    name: str
    parts: list[str]
    created_at: datetime
    notes: list[str] = []  # on save: what was left out (project-only files, E4)

    @classmethod
    def of(cls, p: Preset) -> PresetOut:
        return cls(id=p.id, name=p.name, parts=[k for k in presets.PARTS if k in p.data],
                   created_at=p.created_at)


class PresetIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    project_id: str
    parts: list[str] = Field(min_length=1)


class ApplyIn(BaseModel):
    parts: list[str] | None = None


class RenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


def _preset(s: Session, pid: str) -> Preset:
    p = s.get(Preset, pid)
    if p is None:
        raise HTTPException(404, "preset not found")
    return p


@router.get("/presets/parts")
def parts() -> dict[str, str]:
    return presets.PARTS


@router.get("/presets", response_model=list[PresetOut])
def list_presets(s: Session = Depends(get_session)):
    return [PresetOut.of(p) for p in s.exec(select(Preset).order_by(col(Preset.name)))]


@router.post("/presets", response_model=PresetOut, status_code=201)
def create(body: PresetIn, s: Session = Depends(get_session)):
    """Save the chosen parts of a project's current edit as a preset."""
    proj = services.get_project(s, body.project_id)
    if not proj.composition:
        raise HTTPException(409, "this project has no edit yet")
    notes: list[str] = []
    lib = set(s.exec(select(LibraryItem.id)))
    try:
        data = presets.capture(proj.composition, body.parts, library_ids=lib, notes=notes)
    except presets.PresetError as e:
        raise HTTPException(422, str(e)) from e
    p = Preset(name=body.name.strip(), data=data)
    s.add(p)
    s.commit()
    s.refresh(p)
    return PresetOut.of(p).model_copy(update={"notes": notes})


@router.patch("/presets/{preset_id}", response_model=PresetOut)
def rename(preset_id: str, body: RenameIn, s: Session = Depends(get_session)):
    p = _preset(s, preset_id)
    p.name = body.name.strip()
    s.add(p)
    s.commit()
    return PresetOut.of(p)


@router.delete("/presets/{preset_id}", status_code=204)
def delete(preset_id: str, s: Session = Depends(get_session)) -> None:
    s.delete(_preset(s, preset_id))
    s.commit()


@router.post("/projects/{project_id}/presets/{preset_id}/apply")
def apply(project_id: str, preset_id: str, body: ApplyIn, s: Session = Depends(get_session)
          ) -> dict:
    """Apply a preset (all its parts, or `parts`). The edit before is kept in the history."""
    proj = services.get_project(s, project_id)
    pr = _preset(s, preset_id)
    if not proj.composition:
        raise HTTPException(409, "set up the project's clip first")
    notes: list[str] = []
    try:
        doc = presets.apply(proj.composition, pr.data, body.parts, notes=notes)
        c = compose.validate_for_project(s, project_id, doc)
    except presets.PresetError as e:
        raise HTTPException(422, str(e)) from e
    except compose.CompositionInvalid as e:
        raise HTTPException(422, f"the preset doesn't fit this project: {e}") from e
    compose.save_composition(s, proj, c, snapshot=f"before preset “{pr.name}”")
    from studio import preferences

    preferences.record(s, "preset", "used", {
        "preset": pr.name, "caption_preset": c.captions.style_preset
        if "captions_style" in (body.parts or list(pr.data)) else None}, project_id)
    return {"composition": c.model_dump(mode="json"), "notes": notes}

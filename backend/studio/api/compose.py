"""Composition (project.json) + AI-draft jobs (transcribe, TTS) + renders."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session

from studio import compose, services
from studio.api.schemas import JobOut, RenderOut
from studio.db.models import JobType
from studio.db.session import get_session
from studio.worker import queue

router = APIRouter(tags=["composition"])


class InitIn(BaseModel):
    media_id: str
    in_ms: int | None = Field(None, ge=0)
    out_ms: int | None = Field(None, gt=0)


class TranscribeIn(BaseModel):
    track_ids: list[str] = Field(default_factory=list)
    model: str | None = None  # tiny|base|small|medium|large-v3 (or *.en); default from settings
    language: str | None = None  # None = auto-detect


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    provider: Literal["edge", "espeak"] | None = None
    voice: str | None = None
    rate: str | None = Field(None, pattern=r"^[+-]\d{1,3}%$")


def _invalid(e: compose.CompositionInvalid) -> HTTPException:
    return HTTPException(422, detail=e.errors)


@router.get("/projects/{project_id}/composition")
def get_composition(project_id: str, s: Session = Depends(get_session)) -> dict:
    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(404, "no composition yet")
    return c.model_dump(mode="json")


@router.get("/projects/{project_id}/publish-draft")
def publish_draft(project_id: str, s: Session = Depends(get_session)) -> dict:
    """Generated title / description / tags for the current edit (the Render step's upload
    details start from these; the saved ones live in composition.publish)."""
    from studio.library import credits
    from studio.publish import draft

    p = services.get_project(s, project_id)
    c = compose.get_composition(p)
    if c is None:
        raise HTTPException(404, "no composition yet")
    return draft(p.title, c, credits(s, compose.referenced_asset_ids(c)))


@router.post("/projects/{project_id}/music/analyse")
def analyse_music(project_id: str, s: Session = Depends(get_session)) -> dict:
    """Tempo, first beat and energy of the project's music (library item or project file).
    Returns the analysis; the editor stores bpm + beat_offset_ms in audio.music (its own
    state wins, so nothing is saved here). Library items keep a copy for the picker."""
    from studio.beats import analyse_file
    from studio.db.models import LibraryItem
    from studio.media.ffmpeg import FFmpegError

    c = compose.get_composition(services.get_project(s, project_id))
    m = c.audio.music if c else None
    if m is None or not m.asset_id:
        raise HTTPException(404, "no music in this project")
    try:
        a = analyse_file(compose.DbResolver(s, project_id).asset(m.asset_id, None))
    except (FFmpegError, ValueError) as e:
        raise HTTPException(422, f"couldn't analyse the music: {e}") from e
    it = s.get(LibraryItem, m.asset_id)
    if it is not None:
        it.bpm, it.beat_offset_ms, it.energy = a.bpm, a.beat_offset_ms, a.energy
        it.mood_auto, it.beats_sure = a.mood, a.sure
        s.add(it)
        s.commit()
    return a.to_json()


@router.put("/projects/{project_id}/composition")
def put_composition(project_id: str, body: dict, s: Session = Depends(get_session)) -> dict:
    p = services.get_project(s, project_id)
    try:
        c = compose.validate_for_project(s, project_id, body)
    except compose.CompositionInvalid as e:
        raise _invalid(e) from e
    compose.save_composition(s, p, c)
    return c.model_dump(mode="json")


@router.post("/projects/{project_id}/composition/init")
def init_composition(project_id: str, body: InitIn, s: Session = Depends(get_session)) -> dict:
    p = services.get_project(s, project_id)
    m = services.get_asset(s, body.media_id)
    if m.project_id != project_id:
        raise HTTPException(404, "media not in this project")
    try:
        c = compose.default_composition(p, m, s, body.in_ms, body.out_ms)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    compose.save_composition(s, p, c)
    return c.model_dump(mode="json")


@router.get("/projects/{project_id}/preview")
def preview(project_id: str, s: Session = Depends(get_session)) -> dict:
    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(404, "no composition yet")
    return compose.preview_payload(s, c)


def _require_composition(s: Session, project_id: str) -> None:
    if compose.get_composition(services.get_project(s, project_id)) is None:
        raise HTTPException(409, "pick a clip first (no composition yet)")


@router.post("/projects/{project_id}/transcribe", response_model=JobOut, status_code=201)
def transcribe(project_id: str, body: TranscribeIn, s: Session = Depends(get_session)):
    _require_composition(s, project_id)
    job = queue.enqueue(s, JobType.transcribe, {"project_id": project_id, **body.model_dump()},
                        project_id)
    return JobOut.of(job)


@router.post("/projects/{project_id}/tts", response_model=JobOut, status_code=201)
def tts(project_id: str, body: TtsIn, s: Session = Depends(get_session)):
    services.get_project(s, project_id)
    job = queue.enqueue(s, JobType.tts, {"project_id": project_id, **body.model_dump()},
                        project_id)
    return JobOut.of(job)


@router.get("/tts/voices")
def voices(provider: Literal["edge", "espeak"] = "edge") -> list[dict]:
    from studio.speech.tts import get_provider

    return [v.model_dump() for v in get_provider(provider).voices()]


class RenderCreated(RenderOut):
    job: JobOut


class RenderIn(BaseModel):
    variant_id: str | None = None


@router.post("/projects/{project_id}/renders", response_model=RenderCreated, status_code=201)
def create_render(project_id: str, body: RenderIn | None = None,
                  s: Session = Depends(get_session)):
    try:
        r, job = services.queue_render(s, project_id, body.variant_id if body else None)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return RenderCreated(**RenderOut.of(r).model_dump(), job=JobOut.of(job))


@router.post("/projects/{project_id}/variants/suggest")
def suggest_variants(project_id: str, s: Session = Depends(get_session)) -> dict:
    """2–3 hook variants around the clip's payoff (deterministic presets, not saved)."""
    from sqlmodel import col, select

    from studio.db.models import Job, JobStatus
    from studio.variants import suggest_variants as suggest

    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(409, "pick a clip first (no composition yet)")
    last = s.exec(select(Job).where(Job.type == JobType.highlights,
                                    Job.status == JobStatus.succeeded,
                                    Job.project_id == project_id)
                  .order_by(col(Job.created_at).desc())).first()
    media_id = c.source(c.clip.source_id).media_id
    moments = (last.result.get("moments", [])
               if last and last.result and last.result.get("media_id") == media_id else [])
    vs, why = suggest(c, moments)
    return {"variants": [v.model_dump(mode="json") for v in vs], "payoff": why}


# ---------- M5: edit-by-chat ----------


class AssistIn(BaseModel):
    brief: str = Field(min_length=3, max_length=4000)


class PatchIn(BaseModel):
    patch: list[dict]
    base_hash: str | None = Field(None, description="the proposal's base; 409 if it changed")
    keep: list[int] | None = Field(None, description="0-based operations to apply; None = all")


@router.post("/projects/{project_id}/assist", response_model=JobOut, status_code=201)
def assist(project_id: str, body: AssistIn, s: Session = Depends(get_session)):
    """Ask the assistant for an edit proposal (a JSON Patch to review, never applied here)."""
    if compose.get_composition(services.get_project(s, project_id)) is None:
        raise HTTPException(409, "pick a clip first (no composition yet)")
    job = queue.enqueue(s, JobType.assist, {"project_id": project_id, "brief": body.brief},
                        project_id)
    return JobOut.of(job)


@router.post("/projects/{project_id}/composition/patch")
def patch_composition(project_id: str, body: PatchIn, s: Session = Depends(get_session)) -> dict:
    """Accept a proposal: apply the JSON Patch with the same validation as a manual edit."""
    from studio import assistant

    p = services.get_project(s, project_id)
    c = compose.get_composition(p)
    if c is None:
        raise HTTPException(404, "no composition yet")
    doc = c.model_dump(mode="json")
    if body.base_hash and body.base_hash != assistant.doc_hash(doc):
        raise HTTPException(409, "the project changed since this proposal: ask again")
    try:
        ops = body.patch if body.keep is None else assistant.select_ops(doc, body.patch, body.keep)
        after = assistant.apply_patch(doc, ops)
    except assistant.PatchError as e:
        raise HTTPException(422, str(e)) from e
    bad = assistant.protected_changes(doc, after)
    if bad:
        raise HTTPException(422, f"the patch changes protected fields: {bad}")
    try:
        new = compose.validate_for_project(s, project_id, after)
    except compose.CompositionInvalid as e:
        raise _invalid(e) from e
    compose.save_composition(s, p, new, snapshot="before AI edit")
    return new.model_dump(mode="json")

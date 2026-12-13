"""Player profiles (reusable across matches) and the sync-offset suggestion job."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from studio import compose, services
from studio.api.schemas import JobOut
from studio.db.models import JobType, Player
from studio.db.session import get_session
from studio.worker import queue

router = APIRouter(tags=["players"])


class PlayerIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    is_friend: bool = True
    main_agent_id: str | None = Field(None, pattern=r"^[a-z0-9_]+$")
    notes: str | None = Field(None, max_length=1000)


class PlayerPatch(BaseModel):
    username: str | None = Field(None, min_length=1, max_length=64)
    is_friend: bool | None = None
    main_agent_id: str | None = Field(None, pattern=r"^[a-z0-9_]+$")
    notes: str | None = Field(None, max_length=1000)


class PlayerOut(PlayerIn):
    id: str


def _get(s: Session, pid: str) -> Player:
    p = s.get(Player, pid)
    if p is None:
        raise HTTPException(404, f"player {pid} not found")
    return p


@router.get("/players", response_model=list[PlayerOut])
def list_players(s: Session = Depends(get_session)):
    return [PlayerOut(**p.model_dump()) for p in s.exec(select(Player).order_by(Player.username))]


@router.post("/players", response_model=PlayerOut, status_code=201)
def create_player(body: PlayerIn, s: Session = Depends(get_session)):
    dup = s.exec(select(Player).where(Player.username == body.username)).first()
    if dup:
        raise HTTPException(409, f"{body.username} already exists")
    p = Player(**body.model_dump())
    s.add(p)
    s.commit()
    s.refresh(p)
    return PlayerOut(**p.model_dump())


@router.patch("/players/{player_id}", response_model=PlayerOut)
def update_player(player_id: str, body: PlayerPatch, s: Session = Depends(get_session)):
    p = _get(s, player_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(p, k, v)
    s.add(p)
    s.commit()
    s.refresh(p)
    return PlayerOut(**p.model_dump())


@router.delete("/players/{player_id}", status_code=204)
def delete_player(player_id: str, s: Session = Depends(get_session)):
    """Profiles only: rosters already in projects keep their copy of the username."""
    s.delete(_get(s, player_id))
    s.commit()


class SyncIn(BaseModel):
    source_id: str | None = None
    track_id: str | None = None
    method: Literal["audio", "replay_clock"] = Field(
        "audio", description="replay_clock: read VALORANT's replay clock in both POVs")


@router.post("/projects/{project_id}/sync-suggest", response_model=JobOut, status_code=201)
def sync_suggest(project_id: str, body: SyncIn, s: Session = Depends(get_session)):
    """Suggest `sync_offset_ms` for a teammate POV (source_id) or a speaker file (track_id)."""
    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(409, "pick a clip first (no composition yet)")
    if bool(body.source_id) == bool(body.track_id):
        raise HTTPException(422, "give exactly one of source_id / track_id")
    if body.method == "replay_clock" and not body.source_id:
        raise HTTPException(
            422, "the replay clock syncs a teammate POV (source_id), not a voice file")
    job = queue.enqueue(
        s, JobType.sync, {"project_id": project_id, **body.model_dump()}, project_id
    )
    return JobOut.of(job)


# ---------- M4: OCR drafts ----------


class RegionIn(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class ChatOcrIn(BaseModel):
    from_ms: int | None = Field(None, ge=0, description="clip time; default whole clip")
    to_ms: int | None = Field(None, ge=0)
    region: RegionIn | None = Field(None, description="chat box in the source frame (fractions)")
    fps: float = Field(2.0, ge=0.5, le=5)


class ScoreboardIn(BaseModel):
    at_ms: int | None = Field(None, ge=0, description="clip time of a frame showing the scoreboard")
    path: str | None = Field(None, description="or a screenshot file under a source root")


def _need_comp(s: Session, project_id: str):  # noqa: ANN202
    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(409, "pick a clip first (no composition yet)")
    return c


@router.post("/projects/{project_id}/ocr/chat", response_model=JobOut, status_code=201)
def chat_ocr(project_id: str, body: ChatOcrIn, s: Session = Depends(get_session)):
    """Read in-game chat from the clip → draft chat cards for the creator to confirm."""
    _need_comp(s, project_id)
    if body.region and (body.region.x + body.region.w > 1 or body.region.y + body.region.h > 1):
        raise HTTPException(422, "region must lie inside the frame")
    job = queue.enqueue(
        s, JobType.chat_ocr, {"project_id": project_id, **body.model_dump(mode="json")}, project_id
    )
    return JobOut.of(job)


@router.post("/projects/{project_id}/ocr/scoreboard", response_model=JobOut, status_code=201)
def scoreboard_ocr(project_id: str, body: ScoreboardIn, s: Session = Depends(get_session)):
    """Player names from a scoreboard frame or screenshot → roster suggestions."""
    from studio.api.fs import ensure_under_roots

    if (body.at_ms is None) == (body.path is None):
        raise HTTPException(422, "give exactly one of at_ms / path")
    payload: dict = {"project_id": project_id}
    if body.path is not None:
        p = ensure_under_roots(body.path)
        if p.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
            raise HTTPException(422, "pick an image (png / jpg / webp)")
        payload["path"] = str(p)
    else:
        _need_comp(s, project_id)
        payload["at_ms"] = body.at_ms
    job = queue.enqueue(s, JobType.scoreboard_ocr, payload, project_id)
    return JobOut.of(job)

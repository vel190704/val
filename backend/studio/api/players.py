"""Player profiles (reusable across matches) and the sync-offset suggestion job."""

from __future__ import annotations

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


@router.post("/projects/{project_id}/sync-suggest", response_model=JobOut, status_code=201)
def sync_suggest(project_id: str, body: SyncIn, s: Session = Depends(get_session)):
    """Suggest `sync_offset_ms` for a teammate POV (source_id) or a speaker file (track_id)."""
    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(409, "pick a clip first (no composition yet)")
    if bool(body.source_id) == bool(body.track_id):
        raise HTTPException(422, "give exactly one of source_id / track_id")
    job = queue.enqueue(s, JobType.sync, {"project_id": project_id, **body.model_dump()},
                        project_id)
    return JobOut.of(job)

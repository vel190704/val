"""Gameplay analysis (F1): queue a HUD scan of a recording, list what it found, and let the
creator confirm, reject or correct each observation."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from studio import services
from studio.analysis import store
from studio.api.schemas import JobOut
from studio.db.models import AnalysisRun, JobType, Observation
from studio.db.session import get_session
from studio.worker import queue

router = APIRouter(tags=["analysis"])


class AnalyseIn(BaseModel):
    fps: float = Field(2.0, ge=0.5, le=4)
    force: bool = False  # redo even when a run for this recording + settings exists


class ObservationOut(BaseModel):
    id: str
    media_id: str
    t_ms: int
    end_ms: int
    kind: str
    value: dict
    confidence: float
    basis: str
    evidence: dict
    verdict: str
    corrected: dict | None
    updated_at: datetime


class ObservationsOut(BaseModel):
    run: dict | None  # analyzer, version, stats, created_at
    observations: list[ObservationOut]


class VerdictIn(BaseModel):
    verdict: str
    corrected: dict | None = None


@router.post("/media/{asset_id}/analyse", status_code=201)
def analyse(asset_id: str, body: AnalyseIn, s: Session = Depends(get_session)) -> JobOut:
    """Read the HUD of a recording (local OCR, no external service)."""
    a = services.get_asset(s, asset_id)
    if a.kind != "video" or a.status != "ready":
        raise HTTPException(409, "the recording must be ingested first")
    job = queue.enqueue(s, JobType.analyse, {"media_id": a.id, "fps": body.fps,
                                             "force": body.force}, a.project_id)
    return JobOut.of(job)


@router.get("/media/{asset_id}/observations")
def list_observations(asset_id: str, s: Session = Depends(get_session)) -> ObservationsOut:
    services.get_asset(s, asset_id)
    run = s.exec(select(AnalysisRun).where(AnalysisRun.media_id == asset_id)
                 .order_by(AnalysisRun.created_at.desc())).first()  # type: ignore[attr-defined]
    return ObservationsOut(
        run=None if run is None else {"id": run.id, "analyzer": run.analyzer,
                                      "version": run.version, "params": run.params,
                                      "stats": run.stats, "created_at": run.created_at},
        observations=[ObservationOut.model_validate(o, from_attributes=True)
                      for o in store.observations(s, asset_id)])


@router.patch("/observations/{obs_id}")
def set_verdict(obs_id: str, body: VerdictIn, s: Session = Depends(get_session)) -> ObservationOut:
    o = s.get(Observation, obs_id)
    if o is None:
        raise HTTPException(404, "observation not found")
    try:
        store.set_verdict(o, body.verdict, body.corrected)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    s.add(o)
    s.commit()
    s.refresh(o)
    return ObservationOut.model_validate(o, from_attributes=True)

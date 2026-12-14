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
from studio.db.models import AnalysisRun, IncidentRow, JobType, MomentRow, Observation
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


# ---------- incidents (F2) ----------


class IncidentOut(BaseModel):
    id: str
    key: str
    start_ms: int
    end_ms: int
    kind: str
    title: str
    confidence: float
    basis: str
    facts: list
    evidence: list
    contradictions: list
    summary: list
    clip: dict
    status: str
    override: dict | None
    built_at: datetime


class IncidentsOut(BaseModel):
    incidents: list[IncidentOut]
    notes: list[str]
    stale: bool  # the evidence changed since they were built
    sources: list[dict]  # media_id, label, offset_ms, analysed


class ReviewIn(BaseModel):
    status: str | None = None
    override: dict | None = None  # title / summary (list of {text}) / clip {in_ms, out_ms}


def _incidents_out(s: Session, project_id: str, build: bool) -> IncidentsOut:
    from studio import compose
    from studio.analysis import incidents as inc

    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(409, "pick a clip first")
    g = store.gather(s, project_id, c)
    if build:
        built = inc.build(g["sources"], g["obs"], g["highlights"], g["transcript"],
                          g["clip_in_ms"], g["roster"])
        store.save_incidents(s, project_id, built, g["signature"])
        s.commit()
    rows = store.list_incidents(s, project_id)
    notes = list(g["notes"])
    if not any(x.analysed for x in g["sources"]):
        notes.insert(0, "no recording has been read yet: use Read the HUD first")
    return IncidentsOut(
        incidents=[IncidentOut.model_validate(r, from_attributes=True) for r in rows],
        notes=notes, stale=bool(rows) and any(r.signature != g["signature"] for r in rows),
        sources=[{"media_id": x.media_id, "label": x.label, "offset_ms": x.offset_ms,
                  "analysed": x.analysed} for x in g["sources"]])


@router.post("/projects/{project_id}/incidents/build")
def build_incidents(project_id: str, s: Session = Depends(get_session)) -> IncidentsOut:
    """Group the observations of every POV into incidents (local, a few ms). Verdicts carry over."""
    return _incidents_out(s, project_id, build=True)


@router.get("/projects/{project_id}/incidents")
def list_incidents(project_id: str, s: Session = Depends(get_session)) -> IncidentsOut:
    return _incidents_out(s, project_id, build=False)


@router.patch("/incidents/{incident_id}")
def review_incident(incident_id: str, body: ReviewIn,
                    s: Session = Depends(get_session)) -> IncidentOut:
    row = s.get(IncidentRow, incident_id)
    if row is None:
        raise HTTPException(404, "incident not found")
    try:
        store.review_incident(row, body.status, body.override)
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e)) from e
    s.add(row)
    s.commit()
    s.refresh(row)
    return IncidentOut.model_validate(row, from_attributes=True)


# ---------- moment candidates (F3) ----------


class MomentOut(BaseModel):
    id: str
    key: str
    start_ms: int
    end_ms: int
    title: str
    why: list
    event_confidence: float | None
    event_basis: str | None
    entertainment: dict
    evidence: list
    uncertain: list
    clip: dict
    incident_ids: list
    anchor: str
    status: str
    override: dict | None
    built_at: datetime


class MomentsOut(BaseModel):
    moments: list[MomentOut]
    notes: list[str]
    stale: bool


class MomentReviewIn(BaseModel):
    status: str | None = None
    override: dict | None = None  # title / in_ms / out_ms (main recording time)


def _incident_dict(r: IncidentRow) -> dict:
    return {"id": r.id, "start_ms": r.start_ms, "end_ms": r.end_ms, "kind": r.kind,
            "title": r.title, "confidence": r.confidence, "basis": r.basis, "facts": r.facts,
            "evidence": r.evidence, "contradictions": r.contradictions, "status": r.status,
            "override": r.override}


def _moments_signature(c, g: dict, incidents: list[IncidentRow]) -> str:  # noqa: ANN001
    import hashlib
    import json

    data = [g["signature"], g["comms"], c.hooks.model_dump(mode="json"),
            sorted((r.id, r.status, r.override is not None) for r in incidents)]
    return hashlib.sha1(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _moments_out(s: Session, project_id: str, build: bool) -> MomentsOut:
    from studio import compose
    from studio.analysis import incidents as inc
    from studio.analysis import moments as mo

    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(409, "pick a clip first")
    g = store.gather(s, project_id, c)
    notes = list(g["notes"])
    if build:  # incidents first (verdicts carry over), then candidates from them
        built = inc.build(g["sources"], g["obs"], g["highlights"], g["transcript"],
                          g["clip_in_ms"], g["roster"])
        store.save_incidents(s, project_id, built, g["signature"])
        incs = store.list_incidents(s, project_id)
        cands, more = mo.build([_incident_dict(r) for r in incs], store.comms_seeds(g),
                               g["transcript"], c.hooks.model_dump(mode="json"),
                               store.moment_context(c, g))
        _, dropped = store.save_moments(s, project_id, cands,
                                        _moments_signature(c, g, incs))
        s.commit()
        notes += more + dropped
    rows = store.list_moments(s, project_id)
    sig = _moments_signature(c, g, store.list_incidents(s, project_id))
    rank = {"confirmed": 0, "candidate": 1, "rejected": 2}
    rows.sort(key=lambda r: (rank.get(r.status, 1), -r.entertainment.get("score", 0),
                             r.start_ms))
    return MomentsOut(moments=[MomentOut.model_validate(r, from_attributes=True) for r in rows],
                      notes=notes, stale=any(r.signature != sig for r in rows))


@router.post("/projects/{project_id}/moments/build")
def build_moments(project_id: str, s: Session = Depends(get_session)) -> MomentsOut:
    """Rebuild incidents, then rank moment candidates (local, milliseconds). Verdicts carry over."""
    return _moments_out(s, project_id, build=True)


@router.get("/projects/{project_id}/moments")
def list_moments(project_id: str, s: Session = Depends(get_session)) -> MomentsOut:
    return _moments_out(s, project_id, build=False)


@router.patch("/moments/{moment_id}")
def review_moment(moment_id: str, body: MomentReviewIn,
                  s: Session = Depends(get_session)) -> MomentOut:
    row = s.get(MomentRow, moment_id)
    if row is None:
        raise HTTPException(404, "moment not found")
    try:
        store.review_moment(row, body.status, body.override)
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e)) from e
    s.add(row)
    s.commit()
    s.refresh(row)
    return MomentOut.model_validate(row, from_attributes=True)


# ---------- POV recommendation (F4a) ----------


class PovIn(BaseModel):
    in_ms: int | None = Field(None, ge=0)  # main-recording time; default: the current clip
    out_ms: int | None = Field(None, ge=1)


@router.post("/projects/{project_id}/pov/recommend")
def recommend_pov(project_id: str, body: PovIn, s: Session = Depends(get_session)) -> dict:
    """Which POV tells this window best (coverage, sync, HUD evidence). Read-only: nothing is
    saved and the composition is not touched."""
    from studio import compose
    from studio.analysis import pov

    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(409, "pick a clip first")
    a = c.clip.in_ms if body.in_ms is None else body.in_ms
    b = c.clip.out_ms if body.out_ms is None else body.out_ms
    if b <= a:
        raise HTTPException(422, "out_ms must be after in_ms")
    g = store.gather(s, project_id, c)
    srcs = store.pov_sources(s, project_id, c, g)
    if not srcs:
        raise HTTPException(409, "no recording in this Short")
    return pov.recommend(srcs, g["obs"], a, b, g["notes"]).to_dict()

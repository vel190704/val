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


# ---------- context-aware memes (F5) ----------


RECENT_SHORTS = 10  # repeat-avoidance looks at this many other Shorts


def moment_candidates(s: Session, project_id: str, c) -> dict:  # noqa: ANN001
    """F3 candidates (saved ones not rejected, with the creator's title / in / out; else built
    in memory, nothing saved), the incidents and what the evidence families were. Shared by the
    meme, audio and story suggestions."""
    from studio.analysis import incidents as inc
    from studio.analysis import moments as mo

    g = store.gather(s, project_id, c)
    notes = list(g["notes"])
    rows = store.list_incidents(s, project_id)
    if rows:
        incs = [_incident_dict(r) for r in rows]
    else:
        built = inc.build(g["sources"], g["obs"], g["highlights"], g["transcript"],
                          g["clip_in_ms"], g["roster"])
        incs = [{**x.to_dict(), "id": x.key, "status": "candidate"} for x in built]
        if incs:
            notes.append("incidents built in memory for this (not saved): use Find candidates "
                         "in the Clip step to review them")
    saved = [r for r in store.list_moments(s, project_id) if r.status != "rejected"]
    mc = store.moment_context(c, g)
    if saved:
        cands = []
        for r in saved:
            ov = r.override or {}
            clip = dict(r.clip or {})
            if ov.get("in_ms") is not None and ov.get("out_ms") is not None:
                clip = {**clip, "in_ms": ov["in_ms"], "out_ms": ov["out_ms"],
                        "edges": [{"edge": "in", "basis": "evidence", "reason": "set by you"},
                                  {"edge": "out", "basis": "evidence", "reason": "set by you"}]}
            cands.append({"key": r.key, "id": r.id, "title": ov.get("title") or r.title,
                          "start_ms": r.start_ms, "end_ms": r.end_ms, "evidence": r.evidence,
                          "entertainment": r.entertainment, "incident_ids": r.incident_ids,
                          "event_confidence": r.event_confidence, "clip": clip,
                          "status": r.status})
    else:
        built_c, more = mo.build(incs, store.comms_seeds(g), g["transcript"],
                                 c.hooks.model_dump(mode="json"), mc)
        cands = [x.to_dict() for x in built_c]
        notes += more
    return {"cands": cands, "incs": incs, "notes": notes, "g": g,
            "families": {"comms": mc.comms, "transcript": mc.transcript}}


def moment_contexts(s: Session, project_id: str, c) -> tuple[list, list[str]]:  # noqa: ANN001
    """The candidates overlapping the clip, described by analysis/context.py."""
    from studio.analysis import context as cx

    m = moment_candidates(s, project_id, c)
    notes = m["notes"]
    inside = [x for x in m["cands"] if x["end_ms"] > c.clip.in_ms and x["start_ms"] < c.clip.out_ms]
    if m["cands"] and not inside:
        notes.append("no moment candidate overlaps the current clip")
    return [cx.describe(x, m["incs"], m["families"]) for x in inside], notes


@router.post("/projects/{project_id}/memes/recommend")
def recommend_memes(project_id: str, variant_id: str | None = None,
                    s: Session = Depends(get_session)) -> dict:
    """Memes that fit what the evidence says happened in the clip's moments. Read-only."""
    from sqlmodel import col

    from studio import compose, memes
    from studio.db.models import Project

    p = services.get_project(s, project_id)
    try:  # D-068: suggestions for a variant are made on that variant
        c = compose.composition_for(p, variant_id)
    except KeyError as e:
        raise HTTPException(404, f"no variant {variant_id!r}") from e
    if c is None:
        raise HTTPException(409, "pick a clip first")
    ctxs, notes = moment_contexts(s, project_id, c)
    doc = c.model_dump(mode="json")
    others = s.exec(select(Project).where(Project.id != project_id)
                    .order_by(col(Project.updated_at).desc()).limit(RECENT_SHORTS)).all()
    recent = memes.usage_counts([o.composition for o in others if o.composition])
    here = {}
    for o in doc["overlays"]:
        if o.get("asset_id"):
            here[o["asset_id"]] = here.get(o["asset_id"], 0) + 1
    spans = [(o["start_ms"], o["end_ms"]) for o in doc["overlays"] if o["type"] == "meme"]
    from studio import preferences

    out, more = memes.suggest(ctxs, memes.library_infos(s), clip_in_ms=c.clip.in_ms,
                              clip_ms=c.clip.duration_ms, used_here=here, used_recently=recent,
                              existing_memes=spans,
                              prefer_emotion=preferences.current(s).get("meme_emotion"))
    from studio.analysis.context import CATEGORIES

    return {"moments": [m.to_dict() for m in out], "notes": notes + more,
            "categories": CATEGORIES}


@router.post("/projects/{project_id}/audio/recommend")
def recommend_audio(project_id: str, variant_id: str | None = None,
                    s: Session = Depends(get_session)) -> dict:
    """F6: music / drops / SFX / level suggestions from the moments' context. Read-only."""
    from sqlmodel import col

    from studio import audio_suggest as au
    from studio import compose, memes
    from studio.db.models import Project

    p = services.get_project(s, project_id)
    try:  # D-068: suggestions for a variant are made on that variant
        c = compose.composition_for(p, variant_id)
    except KeyError as e:
        raise HTTPException(404, f"no variant {variant_id!r}") from e
    if c is None:
        raise HTTPException(409, "pick a clip first")
    ctxs, notes = moment_contexts(s, project_id, c)
    others = s.exec(select(Project).where(Project.id != project_id)
                    .order_by(col(Project.updated_at).desc()).limit(RECENT_SHORTS)).all()
    recent: dict[str, int] = {}
    for o in others:
        a = ((o.composition or {}).get("audio") or {}).get("music") or {}
        if a.get("asset_id"):
            recent[a["asset_id"]] = recent.get(a["asset_id"], 0) + 1
    out, summary, more = au.suggest(ctxs, c, au.music_infos(s),
                                    memes.library_infos(s, ("sfx",)), used_recently=recent)
    return {"suggestions": [x.to_dict() for x in out], "summary": summary,
            "moments": [{"key": x.key, "title": x.title,
                         "categories": [k.__dict__ for k in x.top()[:3]]} for x in ctxs],
            "notes": notes + more}


@router.post("/projects/{project_id}/story/suggest")
def suggest_story(project_id: str, s: Session = Depends(get_session)) -> dict:
    """G1: story plans (clip, sections, hooks, reasons) for the strongest moments. Read-only."""
    from studio import compose, story
    from studio.analysis import context as cx

    p = services.get_project(s, project_id)
    c = compose.get_composition(p)
    if c is None:
        raise HTTPException(409, "pick a clip first")
    m = moment_candidates(s, project_id, c)
    main = next((x for x in m["g"]["sources"] if x.source_id == c.clip.source_id), None)
    dur = getattr(main, "duration_ms", None) or c.clip.out_ms
    fam = m["families"]
    plans = [story.plan(x, cx.describe(x, m["incs"], fam), main_duration_ms=dur,
                        comms_scanned=fam["comms"] == "scanned", transcript=bool(fam["transcript"]))
             for x in m["cands"]]
    plans.sort(key=lambda p: -p.score)
    notes = m["notes"]
    if not plans:
        notes.append("no moment candidates yet: scan the HUD (Clip step) to find what happened")
    return {"plans": [x.to_dict() for x in plans[:3]], "notes": notes,
            "has_hooks": bool(c.hooks.cold_open or c.hooks.freeze_frames or c.hooks.replays
                              or c.hooks.speed_ramps)}


def recent_usage(s: Session, project_id: str) -> tuple[dict[str, int], dict[str, int]]:
    """(meme / sfx uses, music uses) across the other recent Shorts."""
    from sqlmodel import col

    from studio import memes
    from studio.db.models import Project

    others = s.exec(select(Project).where(Project.id != project_id)
                    .order_by(col(Project.updated_at).desc()).limit(RECENT_SHORTS)).all()
    docs = [o.composition for o in others if o.composition]
    music_recent: dict[str, int] = {}
    for d in docs:
        a = (d.get("audio") or {}).get("music") or {}
        if a.get("asset_id"):
            music_recent[a["asset_id"]] = music_recent.get(a["asset_id"], 0) + 1
    return memes.usage_counts(docs), music_recent


@router.post("/projects/{project_id}/proposals")
def proposals(project_id: str, s: Session = Depends(get_session)) -> dict:
    """F7: one editable proposal per strong moment (story, POV, memes, audio, transition, title,
    captions, confidence and uncertainty). Read-only; items are accepted one by one."""

    from studio import audio_suggest as au
    from studio import compose, memes, proposal, story
    from studio.analysis import context as cx
    from studio.analysis import pov

    p = services.get_project(s, project_id)
    c = compose.get_composition(p)
    if c is None:
        raise HTTPException(409, "pick a clip first")
    m = moment_candidates(s, project_id, c)
    g = m["g"]
    main = next((x for x in g["sources"] if x.source_id == c.clip.source_id), None)
    dur = getattr(main, "duration_ms", None) or c.clip.out_ms
    srcs = store.pov_sources(s, project_id, c, g)

    def pov_for(a: int, b: int) -> dict | None:
        return pov.recommend(srcs, g["obs"], a, b, []).to_dict() if len(srcs) > 1 else None

    recent, music_recent = recent_usage(s, project_id)
    meme_lib = memes.library_infos(s)
    music_lib, sfx_lib = au.music_infos(s), memes.library_infos(s, ("sfx",))
    fam = m["families"]
    scored = []
    for x in m["cands"]:
        ctx = cx.describe(x, m["incs"], fam)
        sp = story.plan(x, ctx, main_duration_ms=dur, comms_scanned=fam["comms"] == "scanned",
                        transcript=bool(fam["transcript"]))
        scored.append((sp.score, x, ctx))
    scored.sort(key=lambda t: -t[0])
    out = [proposal.build(x, ctx, m["incs"], c, main_duration_ms=dur, families=fam,
                          pov_for=pov_for, meme_lib=meme_lib, music_lib=music_lib,
                          sfx_lib=sfx_lib, used_recently=recent, music_recent=music_recent)
           for _, x, ctx in scored[:3]]
    notes = m["notes"]
    if not out:
        notes.append("no moment candidates yet: scan the HUD (Clip step) to find what happened")
    return {"proposals": [x.to_dict() for x in out], "notes": notes}

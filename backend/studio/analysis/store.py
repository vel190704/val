"""Analysis runs + observations in the DB (F1). A run is reused while the recording (its
fingerprint), the analyzer version and the parameters are unchanged. The creator's verdicts
(confirm / reject / correct) belong to the observation and survive as long as the run does."""

from __future__ import annotations

import hashlib
import json

from sqlmodel import Session, select

from studio.analysis.events import Obs
from studio.db.models import AnalysisRun, MediaAsset, Observation, utcnow

VERDICTS = ("none", "confirmed", "rejected", "corrected")


def cache_key(a: MediaAsset, analyzer: str, version: int, params: dict) -> str:
    ident = {"media": a.id, "hash": a.source_partial_hash, "size": a.source_size_bytes,
             "mtime": a.source_mtime_ns, "analyzer": analyzer, "version": version,
             "params": params}
    return hashlib.sha256(json.dumps(ident, sort_keys=True).encode()).hexdigest()[:32]


def find_run(s: Session, key: str) -> AnalysisRun | None:
    return s.exec(select(AnalysisRun).where(AnalysisRun.cache_key == key)
                  .order_by(AnalysisRun.created_at.desc())).first()  # type: ignore[attr-defined]


def save_run(s: Session, a: MediaAsset, analyzer: str, version: int, params: dict, key: str,
             obs: list[Obs], stats: dict) -> AnalysisRun:
    """Stores a run and its observations; older runs of the same analyzer on this recording
    (and their observations) are replaced."""
    for old in s.exec(select(AnalysisRun).where(AnalysisRun.media_id == a.id,
                                                AnalysisRun.analyzer == analyzer)).all():
        for o in s.exec(select(Observation).where(Observation.run_id == old.id)).all():
            s.delete(o)
        s.delete(old)
    s.flush()
    run = AnalysisRun(media_id=a.id, analyzer=analyzer, version=version, cache_key=key,
                      params=params, stats=stats)
    s.add(run)
    s.flush()
    for o in obs:
        s.add(Observation(run_id=run.id, media_id=a.id, t_ms=o.t_ms, end_ms=o.end_ms,
                          kind=o.kind, value=o.value, confidence=o.confidence, basis=o.basis,
                          evidence=o.evidence))
    s.flush()
    return run


def observations(s: Session, media_id: str) -> list[Observation]:
    return list(s.exec(select(Observation).where(Observation.media_id == media_id)
                       .order_by(Observation.t_ms, Observation.kind)).all())


def set_verdict(o: Observation, verdict: str, corrected: dict | None = None) -> None:
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {', '.join(VERDICTS)}")
    if verdict == "corrected" and not corrected:
        raise ValueError("a correction needs the corrected value")
    o.verdict = verdict
    o.corrected = corrected if verdict == "corrected" else None
    o.updated_at = utcnow()


# ---------- incidents (F2) ----------

STATUSES = ("candidate", "confirmed", "rejected")
OVERRIDE_KEYS = {"title", "summary", "clip"}


def _latest_run(s: Session, media_id: str) -> AnalysisRun | None:
    return s.exec(select(AnalysisRun).where(AnalysisRun.media_id == media_id)
                  .order_by(AnalysisRun.created_at.desc())).first()  # type: ignore[attr-defined]


def gather(s: Session, project_id: str, c) -> dict:  # noqa: ANN001
    """Everything the incident builder reads for a project, plus notes on what is missing and a
    signature of the inputs (to tell when built incidents are stale)."""
    from sqlmodel import col

    from studio.analysis import incidents as inc
    from studio.db.models import Job, JobStatus, JobType

    notes: list[str] = []
    main = c.source(c.clip.source_id)
    ordered = [main] + [x for x in c.sources if x.id != main.id]
    sources, obs_by_media, runs = [], {}, {}
    n_teammate = 0
    for src in ordered:
        if src.media_id is None:
            continue
        a = s.get(MediaAsset, src.media_id)
        if a is None:
            continue
        if src.id == main.id:
            label = "your POV"
        else:
            n_teammate += 1
            label = "teammate POV" + (f" {n_teammate}" if n_teammate > 1 else "")
        run = _latest_run(s, a.id)
        runs[a.id] = run.id if run else None
        if run is None:
            notes.append(f"{label}: HUD not read yet")
        obs_by_media[a.id] = [
            {"id": o.id, "t_ms": o.t_ms, "end_ms": o.end_ms, "kind": o.kind, "value": o.value,
             "confidence": o.confidence, "basis": o.basis, "evidence": o.evidence,
             "verdict": o.verdict, "corrected": o.corrected}
            for o in observations(s, a.id)]
        sources.append(inc.Source(src.id, a.id, label,
                                  0 if src.id == main.id else src.sync_offset_ms,
                                  int(a.duration_ms or 0), run is not None))
    # recordings of this project that are not in the composition have no offset: left out
    in_comp = {x.media_id for x in sources}
    for a in s.exec(select(MediaAsset).where(MediaAsset.project_id == project_id,
                                             MediaAsset.kind == "video")).all():
        if a.id not in in_comp and _latest_run(s, a.id) is not None:
            notes.append(f"{a.original_filename or a.id[:8]}: analysed but not in this Short, "
                         "so it can't be lined up (left out)")
    last = s.exec(select(Job).where(Job.type == JobType.highlights,
                                    Job.status == JobStatus.succeeded,
                                    Job.project_id == project_id)
                  .order_by(col(Job.created_at).desc())).first()
    highlights, comms = {}, "unscanned"
    if last and last.result and last.result.get("media_id") in in_comp:
        highlights[last.result["media_id"]] = last.result.get("moments", [])
        comms = "scanned" if last.result.get("comms_streams") else "no_tracks"
    segs = [seg.model_dump() for seg in c.captions.segments]
    roster = [(p.player_id, p.username) for p in c.roster.players]
    sig = inc.signature(sources, runs, last.id if highlights else None,
                        [f"{x['id']}:{x['start_ms']}:{x['text']}" for x in segs]
                        + [f"clip:{c.clip.in_ms}"]
                        + [f"{o['id']}:{o['verdict']}" for v in obs_by_media.values() for o in v])
    return {"sources": sources, "obs": obs_by_media, "highlights": highlights,
            "transcript": segs, "clip_in_ms": c.clip.in_ms, "roster": roster, "notes": notes,
            "signature": sig, "comms": comms}


def list_incidents(s: Session, project_id: str) -> list:
    from studio.db.models import IncidentRow

    return list(s.exec(select(IncidentRow).where(IncidentRow.project_id == project_id)
                       .order_by(IncidentRow.start_ms)).all())


def _overlap(a0: int, a1: int, b0: int, b1: int) -> float:
    inter = min(a1, b1) - max(a0, b0)
    return inter / max(1, min(a1 - a0, b1 - b0)) if inter > 0 else (1.0 if a0 == b0 else 0.0)


def save_incidents(s: Session, project_id: str, built: list, sig: str) -> list:
    """Replaces the project's incidents. The creator's status / override carry over to a new
    incident of the same kind covering at least half of the old one."""
    from studio.db.models import IncidentRow

    old = list_incidents(s, project_id)
    kept = [o for o in old if o.status != "candidate" or o.override]
    rows = []
    for b in built:
        d = b.to_dict()
        row = IncidentRow(project_id=project_id, key=d["key"], start_ms=d["start_ms"],
                          end_ms=d["end_ms"], kind=d["kind"], title=d["title"],
                          confidence=d["confidence"], basis=d["basis"], facts=d["facts"],
                          evidence=d["evidence"], contradictions=d["contradictions"],
                          summary=d["summary"], clip=d["clip"], signature=sig)
        for o in kept:
            if o.kind == row.kind and _overlap(o.start_ms, o.end_ms, row.start_ms,
                                               row.end_ms) >= 0.5:
                row.status, row.override = o.status, o.override
                kept.remove(o)
                break
        rows.append(row)
    for o in old:
        s.delete(o)
    s.flush()
    for r in rows:
        s.add(r)
    s.flush()
    return rows


def review_incident(row, status: str | None, override: dict | None) -> None:  # noqa: ANN001
    if status is not None:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        row.status = status
    if override is not None:
        bad = set(override) - OVERRIDE_KEYS
        if bad:
            raise ValueError(f"can only correct {', '.join(sorted(OVERRIDE_KEYS))}")
        clip = override.get("clip")
        if clip is not None and not (isinstance(clip, dict)
                                     and 0 <= int(clip.get("in_ms", -1))
                                     < int(clip.get("out_ms", -1))):
            raise ValueError("clip needs 0 <= in_ms < out_ms")
        row.override = {k: v for k, v in override.items() if v not in (None, "")} or None


# ---------- moment candidates (F3) ----------

MOMENT_OVERRIDE_KEYS = {"title", "in_ms", "out_ms"}


def moment_context(c, g: dict):  # noqa: ANN001, ANN201
    """F3 builder context from a composition + `gather` output."""
    from studio.analysis import moments as mo

    segs = g["transcript"]
    words = sum(len(x.get("words", [])) for x in segs)
    clip_s = max(1.0, c.clip.duration_ms / 1000)
    main = g["sources"][0] if g["sources"] else None
    return mo.Context(
        main_duration_ms=main.duration_ms if main else c.clip.out_ms,
        clip_in_ms=c.clip.in_ms, clip_out_ms=c.clip.out_ms, sources=g["sources"],
        comms=g["comms"], transcript=c.captions.source == "transcript" and bool(segs),
        words_per_s=words / clip_s if words else None)


def comms_seeds(g: dict) -> list:
    from studio.analysis import moments as mo

    out = []
    for src in g["sources"]:
        out += mo.comms_seeds(g["highlights"].get(src.media_id, []), src)
    return out


def list_moments(s: Session, project_id: str) -> list:
    from studio.db.models import MomentRow

    return list(s.exec(select(MomentRow).where(MomentRow.project_id == project_id)).all())


def save_moments(s: Session, project_id: str, built: list, sig: str) -> tuple[list, list[str]]:
    """Replaces the project's candidates. A verdict / edit carries over to the new candidate
    with the same anchor (event / reaction / hook) covering at least half of the old one;
    otherwise it is dropped and named in the returned notes."""
    from studio.db.models import MomentRow

    old = list_moments(s, project_id)
    kept = [o for o in old if o.status != "candidate" or o.override]
    rows = []
    for b in built:
        d = b.to_dict()
        row = MomentRow(project_id=project_id, key=d["key"], start_ms=d["start_ms"],
                        end_ms=d["end_ms"], title=d["title"], why=d["why"],
                        event_confidence=d["event_confidence"], event_basis=d["event_basis"],
                        entertainment=d["entertainment"], evidence=d["evidence"],
                        uncertain=d["uncertain"], clip=d["clip"],
                        incident_ids=d["incident_ids"], anchor=d["anchor"], signature=sig)
        for o in kept:
            if o.anchor == row.anchor and _overlap(o.start_ms, o.end_ms, row.start_ms,
                                                   row.end_ms) >= 0.5:
                row.status, row.override = o.status, o.override
                kept.remove(o)
                break
        rows.append(row)
    notes = [f"your {o.status if o.status != 'candidate' else 'edit'} of “{o.title}” was "
             "dropped: that moment is no longer found" for o in kept]
    for o in old:
        s.delete(o)
    s.flush()
    for r in rows:
        s.add(r)
    s.flush()
    return rows, notes


def review_moment(row, status: str | None, override: dict | None) -> None:  # noqa: ANN001
    if status is not None:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        row.status = status
    if override is not None:
        bad = set(override) - MOMENT_OVERRIDE_KEYS
        if bad:
            raise ValueError(f"can only correct {', '.join(sorted(MOMENT_OVERRIDE_KEYS))}")
        o = {k: v for k, v in override.items() if v not in (None, "")}
        a = int(o.get("in_ms", row.clip["in_ms"]))
        b = int(o.get("out_ms", row.clip["out_ms"]))
        if not 0 <= a < b:
            raise ValueError("needs 0 <= in_ms < out_ms")
        row.override = o or None


# ---------- POV recommendation (F4a) ----------


def sync_jobs(s: Session, project_id: str) -> dict[str, list[dict]]:
    """source id -> succeeded sync job results, newest first (pov.sync_status reads them)."""
    from sqlmodel import col

    from studio.db.models import Job, JobStatus, JobType

    jobs: dict[str, list[dict]] = {}
    for j in s.exec(select(Job).where(Job.type == JobType.sync, Job.status == JobStatus.succeeded,
                                      Job.project_id == project_id)
                    .order_by(col(Job.created_at).desc())).all():
        sid = (j.payload or {}).get("source_id")
        if sid and j.result:
            jobs.setdefault(sid, []).append(j.result)
    return jobs


def pov_sources(s: Session, project_id: str, c, g: dict) -> list:  # noqa: ANN001
    """`gather` sources + role, sync certainty (from sync jobs) and the POV's player name."""
    from studio.analysis import pov

    jobs = sync_jobs(s, project_id)
    names = {p.player_id: p.username for p in c.roster.players}
    labels = c.layout.dual.labels
    out = []
    for x in g["sources"]:
        src = c.source(x.source_id)
        is_main = x.source_id == c.clip.source_id
        status, note = pov.sync_status(x.source_id, src.sync_offset_ms, is_main,
                                       jobs.get(x.source_id, []))
        pid = labels.main_player_id if is_main else (
            labels.second_player_id if c.layout.dual.second_source_id == x.source_id else None)
        out.append(pov.PovSource(x.source_id, x.media_id, x.label, src.role, x.offset_ms,
                                 x.duration_ms, x.analysed, status, note,
                                 names.get(pid) if pid else None))
    return out

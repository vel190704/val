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

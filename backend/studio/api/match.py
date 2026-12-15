"""J2: match timeline of a project, and suggested groups of recordings made at the same time
(likely one match, several POVs) with a merge the creator confirms."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from studio import match, services
from studio.analysis import store
from studio.db.models import (
    AppSetting,
    AssetStatus,
    MediaAsset,
    Project,
    Render,
    WatchedFile,
    utcnow,
)
from studio.db.session import get_session

router = APIRouter(tags=["match"])
DISMISSED_KEY = "match_groups"


def _main_media(s: Session, p: Project) -> MediaAsset | None:
    """The composition's main POV, else the project's first ready video."""
    from studio import compose

    c = compose.get_composition(p)
    if c is not None:
        src = next((x for x in c.sources if x.role == "my_pov"), None)
        if src is not None:
            a = s.get(MediaAsset, src.media_id)
            if a is not None:
                return a
    return s.exec(select(MediaAsset).where(
        MediaAsset.project_id == p.id, MediaAsset.kind == "video",
        MediaAsset.status == AssetStatus.ready).order_by(MediaAsset.created_at)).first()


def _obs(s: Session, media_id: str) -> list[dict]:
    return [{"id": o.id, "t_ms": o.t_ms, "end_ms": o.end_ms, "kind": o.kind, "value": o.value,
             "verdict": o.verdict, "corrected": o.corrected}
            for o in store.observations(s, media_id)]


@router.get("/projects/{project_id}/match")
def match_timeline(project_id: str, s: Session = Depends(get_session)) -> dict:
    """Rounds of the main recording from the HUD banners, with the incidents and moments in each
    and the best moments. Read-only."""
    p = services.get_project(s, project_id)
    a = _main_media(s, p)
    if a is None:
        raise HTTPException(409, "add a recording first")
    rnds, notes = match.rounds(_obs(s, a.id), int(a.duration_ms or 0),
                               analysed=store._latest_run(s, a.id) is not None)
    incs = [{"id": r.id, "title": (r.override or {}).get("title") or r.title,
             "start_ms": r.start_ms, "status": r.status, "confidence": r.confidence}
            for r in store.list_incidents(s, project_id)]
    moms = [{"id": r.id, "title": (r.override or {}).get("title") or r.title,
             "start_ms": r.start_ms, "end_ms": r.end_ms, "status": r.status,
             "entertainment": r.entertainment}
            for r in store.list_moments(s, project_id)]
    if not moms:
        notes.append("no moment candidates built yet (Clip step → Candidates)")
    return {"media_id": a.id, "duration_ms": a.duration_ms, "notes": notes,
            **match.timeline(rnds, incs, moms)}


def _dismissed(s: Session) -> set[str]:
    row = s.get(AppSetting, DISMISSED_KEY)
    return set((row.value or {}).get("dismissed", [])) if row else set()


def _recs(s: Session) -> list[match.Rec]:
    projects = {p.id: p for p in s.exec(select(Project)).all() if p.origin != "merged"}
    out = []
    for a in s.exec(select(MediaAsset).where(MediaAsset.kind == "video",
                                             MediaAsset.status == AssetStatus.ready)).all():
        if a.project_id not in projects or not a.duration_ms or not a.source_mtime_ns:
            continue
        end = a.source_mtime_ns / 1e9
        out.append(match.Rec(a.project_id, a.id, a.original_filename,
                             end - a.duration_ms / 1000, end, match.banners(_obs(s, a.id)),
                             analysed=store._latest_run(s, a.id) is not None))
    return out


def _rendered(s: Session, project_id: str) -> bool:
    """A finished render makes a draft a real Short (cancelled / failed attempts don't)."""
    from studio.db.models import JobStatus

    return s.exec(select(Render.id).where(Render.project_id == project_id,
                                          Render.status == JobStatus.succeeded)).first() is not None


@router.get("/match-groups")
def match_groups(s: Session = Depends(get_session)) -> list[dict]:
    """Projects whose recordings were made at the same time: a suggestion from file times
    (+ HUD banners when both were read). Merging is the creator's call."""
    out = []
    for g in match.overlap_groups(_recs(s), _dismissed(s)):
        g["projects"] = [{"id": p.id, "title": p.title, "origin": p.origin,
                          "rendered": _rendered(s, p.id)}
                         for p in (s.get(Project, pid) for pid in g["project_ids"]) if p]
        out.append(g)
    return out


class DismissIn(BaseModel):
    key: str


@router.post("/match-groups/dismiss")
def dismiss(body: DismissIn, s: Session = Depends(get_session)) -> dict:
    """Not the same match: stop suggesting this group (a new recording makes a new group)."""
    row = s.get(AppSetting, DISMISSED_KEY) or AppSetting(key=DISMISSED_KEY)
    keys = list(dict.fromkeys([*((row.value or {}).get("dismissed", [])), body.key]))[-500:]
    row.value, row.updated_at = {"dismissed": keys}, utcnow()
    s.add(row)
    s.commit()
    return {"dismissed": len(keys)}


class MergeIn(BaseModel):
    main_project_id: str
    project_ids: list[str]


@router.post("/match-groups/merge")
def merge(body: MergeIn, s: Session = Depends(get_session)) -> dict:
    """Move the recordings of draft projects (made from a watched folder, never rendered) into
    one project, where they can be used as teammate POVs. Nothing is deleted: the emptied drafts
    are marked `merged` and hidden from the list. The main project's edit is not changed."""
    main = services.get_project(s, body.main_project_id)
    if main.origin == "merged":
        raise HTTPException(409, "that project was merged into another")
    others = [services.get_project(s, pid) for pid in dict.fromkeys(body.project_ids)
              if pid != main.id]
    if not others:
        raise HTTPException(422, "nothing to merge")
    for p in others:
        if p.origin != "watch":
            raise HTTPException(409, f"“{p.title}” was made by hand: add its recording to the "
                                     "other project yourself")
        if _rendered(s, p.id):
            raise HTTPException(409, f"“{p.title}” has renders; it stays as it is")
    moved = []
    for p in others:
        for a in s.exec(select(MediaAsset).where(MediaAsset.project_id == p.id)).all():
            a.project_id, a.updated_at = main.id, utcnow()
            s.add(a)
            moved.append(a.id)
            for w in s.exec(select(WatchedFile).where(WatchedFile.asset_id == a.id)).all():
                w.project_id = main.id
                s.add(w)
        if p.composition is not None:  # its media moved: keep the edit as a version, not live
            from studio import versions

            versions.snapshot(s, p, "before merge into another project")
            p.composition = None
        from studio import pipeline

        run = pipeline.active_run(s, p.id)  # a merged draft's run has nothing left to do
        if run is not None:
            pipeline.cancel(s, run)
        p.origin, p.updated_at = "merged", utcnow()
        p.title = f"{p.title} (merged)"
        s.add(p)
    s.commit()
    return {"project_id": main.id, "moved_media": moved,
            "merged_projects": [p.id for p in others]}

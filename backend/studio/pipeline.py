"""J3: the production pipeline (D-064). A per-project run of configurable steps that reuses
the existing jobs and builders; nothing new is decided here.

Each step has a mode: `auto` (runs on its own), `review` (waits for the creator to approve or
skip it) or `off`. A run is a small state machine stored in `pipeline_runs`, advanced whenever
one of its jobs finishes (the worker calls `on_job_done`), when the creator acts, and between
jobs. It never:
- uploads anything: `publish` hands over to the Render step (H2's confirmed upload);
- replaces an edit the creator made: the draft edit and the clip are only written while the
  project has no edit, or still holds the exact edit the pipeline itself made;
- deletes anything.

Optional steps (HUD read, comms signals, captions) may fail without stopping the run: what
depends on them says it's missing, as everywhere else.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import update
from sqlmodel import Session, col, select

from studio.db.models import (
    AppSetting,
    AssetStatus,
    Job,
    JobStatus,
    JobType,
    MediaAsset,
    PipelineRun,
    Project,
    Render,
    utcnow,
)
from studio.db.session import as_utc

SETTINGS_KEY = "pipeline"
MODES = ("auto", "review", "off")
PRIORITY = -5  # pipeline jobs yield to work the creator started by hand (J4)


@dataclass(frozen=True)
class Step:
    name: str
    label: str
    default: str
    allowed: tuple[str, ...] = MODES
    optional: bool = False


STEPS: tuple[Step, ...] = (
    Step("ingest", "Ingest (proxy, contact sheet)", "auto", ("auto",)),
    Step("draft_edit", "Start an edit from the recording", "auto"),
    Step("analyse", "Read the HUD (local OCR)", "auto", optional=True),
    Step("highlights", "Comms and killfeed signals", "auto", optional=True),
    Step("moments", "Incidents and moment candidates", "auto"),
    Step("clip", "Put the strongest moment in the clip", "review"),
    Step("transcribe", "Captions from the comms / mic tracks", "auto", optional=True),
    Step("proposals", "Story, POV, meme and audio proposals", "auto"),
    Step("variants", "Creative variants", "auto"),
    Step("render", "Render (with QA checks)", "review"),
    Step("package", "Publishing package (titles, description, checks)", "auto"),
    Step("publish", "Upload to YouTube", "review", ("review",)),
)
BY_NAME = {x.name: x for x in STEPS}
ACTIVE = ("running", "waiting")
DONE_STEP = ("done", "skipped", "failed", "handoff")


class StepError(RuntimeError):
    pass


# ---------------------------------------------------------------- config


def get_config(s: Session) -> dict:
    row = s.get(AppSetting, SETTINGS_KEY)
    v = dict(row.value) if row and row.value else {}
    modes = {x.name: x.default for x in STEPS}
    for k, m in (v.get("modes") or {}).items():
        if k in BY_NAME and m in BY_NAME[k].allowed:
            modes[k] = m
    return {"on_watch": bool(v.get("on_watch", False)), "modes": modes,
            "steps": [{"name": x.name, "label": x.label, "allowed": list(x.allowed),
                       "default": x.default, "optional": x.optional} for x in STEPS]}


def set_config(s: Session, body: dict) -> dict:
    modes = {}
    for k, m in (body.get("modes") or {}).items():
        if k not in BY_NAME:
            raise ValueError(f"unknown step {k!r}")
        if m not in BY_NAME[k].allowed:
            raise ValueError(f"{BY_NAME[k].label}: mode must be one of "
                             f"{', '.join(BY_NAME[k].allowed)}")
        modes[k] = m
    row = s.get(AppSetting, SETTINGS_KEY) or AppSetting(key=SETTINGS_KEY)
    row.value = {"on_watch": bool(body.get("on_watch", False)), "modes": modes}
    row.updated_at = utcnow()
    s.add(row)
    s.commit()
    return get_config(s)


# ---------------------------------------------------------------- runs


def active_run(s: Session, project_id: str) -> PipelineRun | None:
    return s.exec(select(PipelineRun).where(PipelineRun.project_id == project_id,
                                            col(PipelineRun.status).in_(ACTIVE))
                  .order_by(col(PipelineRun.created_at).desc())).first()


def start(s: Session, project_id: str, trigger: str = "manual",
          modes: dict | None = None) -> PipelineRun:
    """Start a run (or return the one already going). `modes` overrides the saved ones for
    this run only."""
    s.get(Project, project_id) or _raise(f"project {project_id} not found")
    cur = active_run(s, project_id)
    if cur is not None:
        return cur
    cfg = get_config(s)["modes"]
    for k, m in (modes or {}).items():
        if k in BY_NAME and m in BY_NAME[k].allowed:
            cfg[k] = m
    run = PipelineRun(project_id=project_id, trigger=trigger, steps=[
        {"name": x.name, "mode": cfg[x.name], "status": "pending", "job_ids": [],
         "summary": [], "error": "", "approved": False, "started_at": None,
         "finished_at": None} for x in STEPS])
    s.add(run)
    s.commit()
    advance(s, run.id)
    s.refresh(run)
    return run


def _raise(msg: str):  # noqa: ANN202
    raise LookupError(msg)


def on_imported(s: Session, project_id: str) -> None:
    """J1 hook: a watched recording became a draft. Runs only when the creator enabled it."""
    if get_config(s)["on_watch"]:
        start(s, project_id, trigger="watch")


def on_job_done(s: Session, project_id: str | None) -> None:
    if project_id is None:
        return
    run = active_run(s, project_id)
    if run is not None:
        advance(s, run.id)


def tick(s: Session) -> None:
    """Between jobs: advance every active run (cheap; catches anything a hook missed)."""
    for run in s.exec(select(PipelineRun).where(PipelineRun.status == "running")).all():
        advance(s, run.id)


def _save(s: Session, run: PipelineRun, steps: list, status: str | None = None,
          **extra) -> bool:  # noqa: ANN003
    """Compare-and-set on `rev`, so the API and the worker never both start the same step."""
    vals = {"steps": steps, "rev": run.rev + 1, "updated_at": utcnow(), **extra}
    if status:
        vals["status"] = status
    res = s.execute(update(PipelineRun).where(PipelineRun.id == run.id,
                                              PipelineRun.rev == run.rev).values(**vals))
    s.commit()
    return res.rowcount == 1


def advance(s: Session, run_id: str, max_moves: int = 40) -> None:
    for _ in range(max_moves):
        s.expire_all()
        run = s.get(PipelineRun, run_id)
        if run is None or run.status not in ACTIVE:
            return
        steps = copy.deepcopy(run.steps)
        i = next((k for k, st in enumerate(steps) if st["status"] not in DONE_STEP), None)
        if i is None:
            _save(s, run, steps, "done")
            return
        st, spec = steps[i], BY_NAME[steps[i]["name"]]
        if st["status"] == "starting":
            # a previous advance claimed it and died: allow a retry after a while
            started = as_utc(_ts(st.get("started_at")))
            if started and utcnow() - started > timedelta(minutes=10):
                st["status"] = "pending"
                _save(s, run, steps)
                continue
            return
        if st["status"] == "running":
            if not _jobs_finished(s, st["job_ids"]):
                if run.status != "running":
                    _save(s, run, steps, "running")
                return
            try:
                if spec.name in FINISH:  # what happened replaces "waiting for …"
                    st["summary"] = FINISH[spec.name](s, run, st) or st["summary"]
                failed = _failed_jobs(s, st["job_ids"])
                if failed:
                    raise StepError(failed)
                _close(st, "done")
            except StepError as e:
                _close(st, "failed", str(e))
            if st["status"] == "failed" and not spec.optional:
                _save(s, run, steps, "failed")
                return
            _save(s, run, steps, "running")
            continue
        if st["status"] == "waiting":
            if run.status != "waiting":
                _save(s, run, steps, "waiting")
            return
        # pending
        if st["mode"] == "off":
            _close(st, "skipped", summary="turned off")
            _save(s, run, steps, "running")
            continue
        if spec.name == "publish":  # always the creator's: the run ends handing over
            _close(st, "handoff", summary="the pipeline never uploads: check the package, then "
                   "upload from the Render step (private by default)")
            _save(s, run, steps, "running")
            continue
        if st["mode"] == "review" and not st.get("approved"):
            st["status"] = "waiting"
            _save(s, run, steps, "waiting")
            return
        st["status"], st["started_at"] = "starting", utcnow().isoformat()
        if not _save(s, run, steps, "running"):
            return  # someone else is advancing this run
        run = s.get(PipelineRun, run_id)
        steps = copy.deepcopy(run.steps)
        st = steps[i]
        extra = {}
        try:
            out = START[spec.name](s, run, st)
            if out.job_ids:
                st["status"], st["job_ids"] = "running", out.job_ids
                st["summary"] = out.summary
            else:
                _close(st, out.status, summary=out.summary)
            if out.draft_hash is not None:
                extra["draft_hash"] = out.draft_hash
        except StepError as e:
            _close(st, "failed", str(e))
        except Exception as e:  # noqa: BLE001 — a step bug must not wedge the run
            _close(st, "failed", f"{type(e).__name__}: {e}")
        s.expire_all()
        run = s.get(PipelineRun, run_id)
        stop = st["status"] == "failed" and not spec.optional
        _save(s, run, steps, "failed" if stop else "running", **extra)
        if stop:
            return


def _ts(v):  # noqa: ANN001, ANN202
    from datetime import datetime

    try:
        return datetime.fromisoformat(v) if v else None
    except (TypeError, ValueError):
        return None


def _close(st: dict, status: str, error: str = "", summary: list | str | None = None) -> None:
    st["status"], st["finished_at"] = status, utcnow().isoformat()
    if error:
        st["error"] = error[:500]
    if summary is not None:
        st["summary"] = [summary] if isinstance(summary, str) else list(summary)


def _jobs_finished(s: Session, ids: list[str]) -> bool:
    for j in (s.get(Job, i) for i in ids):
        if j is not None and j.status in (JobStatus.queued, JobStatus.running):
            return False
    return True


def _failed_jobs(s: Session, ids: list[str]) -> str:
    bad = [j for j in (s.get(Job, i) for i in ids)
           if j is not None and j.status in (JobStatus.failed, JobStatus.cancelled)]
    if not bad:
        return ""
    first = (bad[0].error or bad[0].status).strip().splitlines()[0][:200]
    return f"{len(bad)} job(s) {bad[0].status}: {first}"


# ---------------------------------------------------------------- creator actions


def _find(run: PipelineRun, name: str) -> tuple[list, dict]:
    steps = copy.deepcopy(run.steps)
    st = next((x for x in steps if x["name"] == name), None)
    if st is None:
        raise ValueError(f"no step {name!r}")
    return steps, st


def approve(s: Session, run: PipelineRun, name: str) -> None:
    steps, st = _find(run, name)
    if st["status"] != "waiting":
        raise ValueError(f"{BY_NAME[name].label} isn't waiting for you")
    if name == "publish":
        raise ValueError("uploading is done from the Render step, never by the pipeline")
    st["status"], st["approved"] = "pending", True
    _save(s, run, steps, "running")
    advance(s, run.id)


def skip(s: Session, run: PipelineRun, name: str) -> None:
    steps, st = _find(run, name)
    if st["status"] not in ("waiting", "pending", "failed"):
        raise ValueError(f"{BY_NAME[name].label} is {st['status']}")
    _close(st, "skipped", summary="skipped by you")
    _save(s, run, steps, "running")
    advance(s, run.id)


def retry(s: Session, run: PipelineRun, name: str) -> None:
    steps, st = _find(run, name)
    if st["status"] != "failed":
        raise ValueError(f"{BY_NAME[name].label} didn't fail")
    st.update(status="pending", error="", job_ids=[], summary=[], approved=True)
    _save(s, run, steps, "running")
    advance(s, run.id)


def cancel(s: Session, run: PipelineRun) -> None:
    """Stop the run; its queued jobs are cancelled, a running job finishes."""
    for st in run.steps:
        for jid in st.get("job_ids") or []:
            j = s.get(Job, jid)
            if j is not None and j.status == JobStatus.queued:
                j.status, j.finished_at = JobStatus.cancelled, utcnow()
                s.add(j)
    s.commit()
    _save(s, run, copy.deepcopy(run.steps), "cancelled")


def run_out(run: PipelineRun) -> dict:
    return {"id": run.id, "project_id": run.project_id, "status": run.status,
            "trigger": run.trigger, "created_at": as_utc(run.created_at),
            "updated_at": as_utc(run.updated_at),
            "steps": [{**st, "label": BY_NAME[st["name"]].label,
                       "optional": BY_NAME[st["name"]].optional} for st in run.steps]}


# ---------------------------------------------------------------- steps


@dataclass
class Out:
    status: str = "done"  # done | skipped (when no jobs)
    summary: list | None = None
    job_ids: list | None = None
    draft_hash: str | None = None


def _enqueue(s: Session, t: JobType, payload: dict, project_id: str) -> str:
    from studio.worker import queue

    return queue.enqueue(s, t, payload, project_id, priority=PRIORITY).id


def _videos(s: Session, project_id: str) -> list[MediaAsset]:
    return list(s.exec(select(MediaAsset).where(MediaAsset.project_id == project_id,
                                                MediaAsset.kind == "video")
                       .order_by(MediaAsset.created_at)).all())


def _comp(s: Session, run: PipelineRun):  # noqa: ANN202
    from studio import compose

    return compose.get_composition(s.get(Project, run.project_id))


def _hash(doc: dict | None) -> str:
    return hashlib.sha1(json.dumps(doc, sort_keys=True, default=str).encode()).hexdigest()


def _api(fn, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
    """Call an API route function directly; its HTTP errors become step errors."""
    from fastapi import HTTPException

    try:
        return fn(*a, **kw)
    except HTTPException as e:
        raise StepError(str(e.detail)) from e


def _start_ingest(s: Session, run: PipelineRun, st: dict) -> Out:
    from studio import services

    vids = _videos(s, run.project_id)
    if not vids:
        raise StepError("no recording in this project")
    waiting = []
    for a in vids:
        if a.status == AssetStatus.error:
            raise StepError(f"{a.original_filename}: {(a.error or 'ingest failed')[:200]}")
        if a.status in (AssetStatus.pending, AssetStatus.ingesting):
            j = s.exec(select(Job).where(Job.type == JobType.ingest,
                                         Job.project_id == run.project_id,
                                         col(Job.status).in_([JobStatus.queued,
                                                              JobStatus.running]))).all()
            mine = [x.id for x in j if (x.payload or {}).get("asset_id") == a.id]
            waiting += mine or [services.queue_ingest(s, a).id]
    if waiting:
        return Out(job_ids=waiting, summary=[f"waiting for {len(waiting)} ingest job(s)"])
    return Out(summary=[f"{len(vids)} recording(s) ready"])


def _finish_ingest(s: Session, run: PipelineRun, st: dict) -> list:
    vids = _videos(s, run.project_id)
    bad = [a for a in vids if a.status != AssetStatus.ready]
    if bad:
        raise StepError(f"{bad[0].original_filename}: {(bad[0].error or bad[0].status)[:200]}")
    return [f"{len(vids)} recording(s) ready"]


def _start_draft(s: Session, run: PipelineRun, st: dict) -> Out:
    from studio import compose

    p = s.get(Project, run.project_id)
    if p.composition is not None:
        return Out("skipped", ["you already have an edit: left as it is"])
    vids = [a for a in _videos(s, p.id) if a.status == AssetStatus.ready]
    if not vids:
        raise StepError("no ingested recording")
    c = compose.default_composition(p, vids[0], s)
    compose.save_composition(s, p, c)
    s.refresh(p)
    return Out(summary=[f"edit started from {vids[0].original_filename} (first "
                        f"{c.clip.duration_ms // 1000} s; the clip step can move it)"],
               draft_hash=_hash(p.composition))


def _start_analyse(s: Session, run: PipelineRun, st: dict) -> Out:
    from studio.analysis import store

    jobs, have = [], 0
    for a in _videos(s, run.project_id):
        if a.status != AssetStatus.ready:
            continue
        if store._latest_run(s, a.id) is not None:
            have += 1
            continue
        jobs.append(_enqueue(s, JobType.analyse, {"media_id": a.id, "fps": 2.0, "force": False},
                             run.project_id))
    if not jobs:
        return Out(summary=[f"already read ({have} recording(s))"])
    return Out(job_ids=jobs, summary=[f"reading {len(jobs)} recording(s)"])


def _finish_jobs(s: Session, run: PipelineRun, st: dict) -> list:
    n = sum(1 for i in st["job_ids"] if (j := s.get(Job, i)) and j.status == JobStatus.succeeded)
    return [f"{n} of {len(st['job_ids'])} job(s) succeeded"]


def _main_media(s: Session, run: PipelineRun) -> MediaAsset | None:
    c = _comp(s, run)
    if c is not None:
        return s.get(MediaAsset, c.source(c.clip.source_id).media_id)
    vids = [a for a in _videos(s, run.project_id) if a.status == AssetStatus.ready]
    return vids[0] if vids else None


def _start_highlights(s: Session, run: PipelineRun, st: dict) -> Out:
    a = _main_media(s, run)
    if a is None:
        raise StepError("no ingested recording")
    return Out(job_ids=[_enqueue(s, JobType.highlights, {"media_id": a.id,
                                                          "killfeed_region": None},
                                 run.project_id)], summary=["scanning comms and killfeed"])


def _start_moments(s: Session, run: PipelineRun, st: dict) -> Out:
    from studio.api.analysis import build_moments

    if _comp(s, run) is None:
        return Out("skipped", ["no edit yet: moments are built against an edit's sources"])
    out = _api(build_moments, run.project_id, s=s)
    ms = sorted((m for m in out.moments if m.status != "rejected"),
                key=lambda m: -float((m.entertainment or {}).get("score") or 0))
    summ = [f"{len(ms)} moment candidate(s)"]
    summ += [f"{m.title} ({_mmss(m.start_ms)}, entertainment "
             f"{(m.entertainment or {}).get('score', 0)})" for m in ms[:3]]
    return Out(summary=summ + list(out.notes)[:3])


def _mmss(ms: int) -> str:
    return f"{ms // 60000}:{(ms // 1000) % 60:02d}"


def _start_clip(s: Session, run: PipelineRun, st: dict) -> Out:
    from studio import compose, versions
    from studio.analysis import store

    p = s.get(Project, run.project_id)
    if p.composition is None:
        return Out("skipped", ["no edit yet"])
    if run.draft_hash is None or _hash(p.composition) != run.draft_hash:
        return Out("skipped", ["the edit isn't the pipeline's untouched draft: pick a "
                               "candidate yourself in the Clip step"])
    rows = [r for r in store.list_moments(s, p.id) if r.status != "rejected"]
    if not rows:
        return Out("skipped", ["no moment candidate to use"])
    best = max(rows, key=lambda r: float((r.entertainment or {}).get("score") or 0))
    ov = best.override or {}
    a = int(ov.get("in_ms", (best.clip or {}).get("in_ms", best.start_ms)))
    b = int(ov.get("out_ms", (best.clip or {}).get("out_ms", best.end_ms)))
    c = compose.get_composition(p)
    m = s.get(MediaAsset, c.source(c.clip.source_id).media_id)
    versions.snapshot(s, p, "before pipeline clip")
    new = compose.default_composition(p, m, s, a, b)
    compose.save_composition(s, p, new)
    s.refresh(p)
    title = (ov.get("title") or best.title)
    return Out(summary=[f"clip {_mmss(a)}–{_mmss(b)} from “{title}”"],
               draft_hash=_hash(p.composition))


COMMS = ("my_mic", "voice_chat")


def _start_transcribe(s: Session, run: PipelineRun, st: dict) -> Out:
    c = _comp(s, run)
    if c is None:
        return Out("skipped", ["no edit yet"])
    ids = [t.id for t in c.audio.tracks
           if (t.label or "") in COMMS or (t.label or "").startswith("player:")]
    if not ids:
        return Out("skipped", ["no comms or mic track is labelled (label the tracks to "
                               "caption them)"])
    return Out(job_ids=[_enqueue(s, JobType.transcribe, {"project_id": run.project_id,
                                                         "track_ids": ids, "model": None,
                                                         "language": None}, run.project_id)],
               summary=[f"captioning {len(ids)} track(s)"])


def _start_proposals(s: Session, run: PipelineRun, st: dict) -> Out:
    from studio.api.analysis import proposals

    if _comp(s, run) is None:
        return Out("skipped", ["no edit yet"])
    out = _api(proposals, run.project_id, s=s)
    ps = out["proposals"]
    summ = [f"{len(ps)} proposal(s): review them in the AI edit step"]
    summ += [f"{x.get('title') or 'proposal'}" for x in ps[:3]]
    return Out(summary=summ + out["notes"][:2])


def _start_variants(s: Session, run: PipelineRun, st: dict) -> Out:
    from studio.api.compose import suggest_variants

    if _comp(s, run) is None:
        return Out("skipped", ["no edit yet"])
    out = _api(suggest_variants, run.project_id, s=s)
    vs = out["variants"]

    def name(v: dict) -> str:  # F7: what it changes besides the hooks
        ch = (out["why"].get(v.get("id")) or {}).get("changes")
        return v.get("name", "") + (f" ({', '.join(ch)})" if ch else "")
    return Out(summary=[f"{len(vs)} variant(s) ({out['basis']}): add the ones you want in "
                        "the Hooks step", *[name(v) for v in vs[:4]]])


def _start_render(s: Session, run: PipelineRun, st: dict) -> Out:
    from studio import services

    if _comp(s, run) is None:
        raise StepError("no edit to render")
    try:
        r, job = services.queue_render(s, run.project_id)
    except ValueError as e:
        raise StepError(str(e)) from e
    job.priority = PRIORITY
    s.add(job)
    s.commit()
    return Out(job_ids=[job.id], summary=[f"render {r.id[:8]} queued"])


def _finish_render(s: Session, run: PipelineRun, st: dict) -> list:
    r = s.exec(select(Render).where(Render.job_id == st["job_ids"][0])).first()
    if r is None or r.status != JobStatus.succeeded:
        return []
    checks = ((r.report or {}).get("validation") or {}).get("checks") or []
    warn = [c.get("name") for c in checks if not c.get("ok") and c.get("warning")]
    return [f"render {r.id[:8]} done"
            + (f", QA warnings: {', '.join(warn)}" if warn else ", no QA warnings")]


def _start_package(s: Session, run: PipelineRun, st: dict) -> Out:
    from studio.api.compose import publish_suggestions

    if _comp(s, run) is None:
        return Out("skipped", ["no edit yet"])
    out = _api(publish_suggestions, run.project_id, s=s)
    titles = [t.get("text") or t.get("title") for t in out.get("titles", [])][:3]
    warn = [c["text"] for c in out.get("checks", []) if c.get("level") in ("warning", "error")]
    return Out(summary=[f"title ideas: {' · '.join(x for x in titles if x) or 'none'}",
                        f"{len(out.get('hashtags', []))} hashtag(s)",
                        *(f"check: {w}" for w in warn[:3])])


def _start_publish(s: Session, run: PipelineRun, st: dict) -> Out:  # pragma: no cover
    raise StepError("uploading is never done by the pipeline")


START = {"ingest": _start_ingest, "draft_edit": _start_draft, "analyse": _start_analyse,
         "highlights": _start_highlights, "moments": _start_moments, "clip": _start_clip,
         "transcribe": _start_transcribe, "proposals": _start_proposals,
         "variants": _start_variants, "render": _start_render, "package": _start_package,
         "publish": _start_publish}
FINISH = {"ingest": _finish_ingest, "analyse": _finish_jobs, "highlights": _finish_jobs,
          "transcribe": _finish_jobs, "render": _finish_render}

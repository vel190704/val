"""`studio worker`: poll the jobs table, run one job at a time, write progress/errors back.

Handlers receive a JobContext and return a JSON-able result dict. Any exception fails the job
with its message (FFmpegError includes the command + stderr tail). Ctrl-C/SIGTERM requeue the
running job instead of failing it.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field

from studio.config import get_settings
from studio.db.models import AssetStatus, Job, JobType, Render, utcnow
from studio.db.session import session_scope
from studio.media.ffmpeg import FFmpegError
from studio.storage import ensure_free_space
from studio.worker import queue

log = logging.getLogger("studio.worker")


@dataclass
class JobContext:
    job_id: str
    type: JobType
    payload: dict
    project_id: str | None
    min_interval_s: float = 0.5
    _last: float = field(default=0.0, repr=False)

    def progress(self, frac: float, stage: str | None = None) -> None:
        """Throttled progress + heartbeat write."""
        now = time.monotonic()
        if frac < 1.0 and now - self._last < self.min_interval_s:
            return
        self._last = now
        with session_scope() as s:
            queue.set_progress(s, self.job_id, frac, stage)


Handler = Callable[[JobContext], dict | None]
HANDLERS: dict[JobType, Handler] = {}


def handler(t: JobType) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        HANDLERS[t] = fn
        return fn
    return deco


# ---------------------------------------------------------------- handlers


@handler(JobType.ingest)
def _ingest(ctx: JobContext) -> dict:
    from studio import services
    from studio.media.ingest import ingest_file

    with session_scope() as s:
        asset = services.get_asset(s, ctx.payload["asset_id"])
        asset.status = AssetStatus.ingesting
        s.add(asset)
        s.commit()
        src, mode, project_id = services.source_abs_path(asset), asset.source_mode, asset.project_id
    try:
        res = ingest_file(src, project_id, asset.id, mode=mode,  # type: ignore[arg-type]
                          on_progress=lambda f, st: ctx.progress(f, st))
    except Exception as e:
        with session_scope() as s:
            a = services.get_asset(s, asset.id)
            a.status, a.error = AssetStatus.error, str(e)[-4000:]
            s.add(a)
            s.commit()
        raise
    with session_scope() as s:
        services.apply_ingest_result(s, services.get_asset(s, asset.id), res)
    return {"asset_id": asset.id, "duration_ms": res.probe.duration_ms,
            "audio_streams": len(res.probe.audio), "is_vfr": res.probe.video.is_vfr}


@handler(JobType.extract)
def _extract(ctx: JobContext) -> dict:
    from studio import services
    from studio.media.ingest import extract_range
    from studio.media.probe import ProbeResult

    p = ctx.payload
    with session_scope() as s:
        asset = services.get_asset(s, p["asset_id"])
        ref = services.source_fingerprint(asset)
        info = ProbeResult.model_validate(asset.probe) if asset.probe else None
        src = services.source_abs_path(asset)
    res = extract_range(src, asset.project_id, asset.id, int(p["in_ms"]), int(p["out_ms"]),
                        info=info, ref=ref, on_progress=lambda f, st: ctx.progress(f, st))
    out = res.model_dump()
    out["path"] = services.storage_rel(res.path)
    return out


@handler(JobType.render)
def _render(ctx: JobContext) -> dict:
    """M0 placeholder: the job type and Render row lifecycle exist; the pipeline lands in M1."""
    with session_scope() as s:
        r = s.get(Render, ctx.payload.get("render_id"))
        if r is not None:
            r.status, r.finished_at = "failed", utcnow()
            r.report = {"error": "render pipeline not implemented yet (M1)"}
            s.add(r)
            s.commit()
    raise NotImplementedError("render pipeline not implemented yet (arrives in M1)")


# ---------------------------------------------------------------- loop


def _format_error(e: BaseException) -> str:
    if isinstance(e, FFmpegError):
        return str(e)
    tb = "".join(traceback.format_exception(e, limit=6))
    return f"{type(e).__name__}: {e}\n\n{tb}"


def run_job(job: Job) -> bool:
    """Run one claimed job. Returns True on success."""
    ctx = JobContext(job.id, job.type, dict(job.payload), job.project_id)
    log.info("job %s (%s) started: %s", job.id, job.type, job.payload)
    try:
        ensure_free_space(get_settings().storage_dir)
        fn = HANDLERS.get(JobType(job.type))
        if fn is None:
            raise ValueError(f"no handler for job type {job.type!r}")
        result = fn(ctx)
    except KeyboardInterrupt:
        log.warning("job %s interrupted; requeueing", job.id)
        with session_scope() as s:
            queue.requeue(s, job.id)
        raise
    except Exception as e:  # noqa: BLE001 — every failure is recorded on the job
        log.error("job %s failed: %s", job.id, e)
        with session_scope() as s:
            queue.fail(s, job.id, _format_error(e))
        return False
    with session_scope() as s:
        queue.finish(s, job.id, result)
    log.info("job %s succeeded", job.id)
    return True


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def run_once(wid: str | None = None) -> bool | None:
    """Claim and run one job. None = queue empty."""
    with session_scope() as s:
        job = queue.claim_next(s, wid or worker_id())
    if job is None:
        return None
    return run_job(job)


def run_forever(poll_s: float | None = None, *, stop_when_idle: bool = False) -> None:
    poll_s = poll_s or get_settings().worker_poll_s
    wid = worker_id()
    # SIGTERM -> KeyboardInterrupt so `kill`/make dev shutdown requeues like Ctrl-C does
    if hasattr(signal, "SIGTERM"):
        try:
            signal.signal(signal.SIGTERM, signal.default_int_handler)
        except ValueError:  # not in main thread (e.g. tests)
            pass
    with session_scope() as s:
        n = queue.recover_orphans(s)  # single worker: anything 'running' is ours from a crash
    if n:
        log.warning("recovered %d orphaned job(s)", n)
    log.info("worker %s polling every %.1fs (storage %s)", wid, poll_s, get_settings().storage_dir)
    try:
        while True:
            ran = run_once(wid)
            if ran is None:
                if stop_when_idle:
                    return
                time.sleep(poll_s)
    except KeyboardInterrupt:
        # ignore the duplicate SIGINT/SIGTERM that a process-group shutdown delivers
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        log.info("worker stopping")

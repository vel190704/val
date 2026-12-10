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
    from studio.media.ingest import ingest_audio_file, ingest_file

    with session_scope() as s:
        asset = services.get_asset(s, ctx.payload["asset_id"])
        asset.status = AssetStatus.ingesting
        s.add(asset)
        s.commit()
        src, mode, project_id = services.source_abs_path(asset), asset.source_mode, asset.project_id
    try:
        if asset.kind == "video":
            res = ingest_file(src, project_id, asset.id, mode=mode,  # type: ignore[arg-type]
                              on_progress=lambda f, st: ctx.progress(f, st))
        else:
            res = ingest_audio_file(src, project_id, asset.id, mode=mode)  # type: ignore[arg-type]
    except Exception as e:
        with session_scope() as s:
            a = services.get_asset(s, asset.id)
            a.status, a.error = AssetStatus.error, str(e)[-4000:]
            s.add(a)
            s.commit()
        raise
    with session_scope() as s:
        a = services.get_asset(s, asset.id)
        if asset.kind == "video":
            services.apply_ingest_result(s, a, res)
        else:
            services.apply_audio_ingest(s, a, res)
    v = res.probe.video
    return {"asset_id": asset.id, "kind": asset.kind, "duration_ms": res.probe.duration_ms,
            "audio_streams": len(res.probe.audio), "is_vfr": v.is_vfr if v else None}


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


def _load_composition(s, project_id: str):  # noqa: ANN001, ANN202
    from studio import compose, services

    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise ValueError("project has no composition yet: pick a clip first")
    return c


@handler(JobType.transcribe)
def _transcribe(ctx: JobContext) -> dict:
    """Draft captions from the chosen comms tracks. Does NOT modify project.json (rule 4)."""
    from pathlib import Path

    from studio.captions.segment import segment_words
    from studio.compose import DbResolver
    from studio.render.pipeline import ensure_extract
    from studio.speech.transcribe import transcribe_range

    p = ctx.payload
    with session_scope() as s:
        c = _load_composition(s, p["project_id"])
        resolver = DbResolver(s, p["project_id"])
        rs = resolver.source(c.source(c.clip.source_id))
    by_id = {t.id: t for t in c.audio.tracks}
    track_ids = p.get("track_ids") or c.captions.transcript_track_ids
    if not track_ids:
        raise ValueError("choose which audio track(s) to caption (e.g. voice_chat)")
    stream_map = {a.index: 1 + i for i, a in enumerate(rs.info.audio)}
    streams = []
    for tid in track_ids:
        t = by_id.get(tid)
        if t is None or t.kind != "source" or t.stream_index not in stream_map:
            raise ValueError(f"track {tid!r} is not a source audio track of the clip")
        streams.append(stream_map[t.stream_index])
    ex = ensure_extract(rs, resolver.work_root, c.clip.in_ms, c.clip.out_ms,
                        lambda f: ctx.progress(0.3 * f, "extract"))
    tr = transcribe_range(Path(ex.path), streams, c.clip.in_ms - ex.start_ms, c.duration_ms,
                          resolver.work_root / "work", model=p.get("model"),
                          language=p.get("language"),
                          on_progress=lambda f, st: ctx.progress(0.3 + 0.7 * f, st))
    segs = segment_words(tr.words, clip_duration_ms=c.duration_ms)
    out = resolver.work_root / "work" / f"transcript-{ctx.job_id}.json"
    out.write_text(tr.model_dump_json(indent=2))
    return {"track_ids": track_ids, "language": tr.language, "model": tr.model,
            "device": tr.device, "text": tr.text,
            "words": [w.model_dump() for w in tr.words],
            "segments": [sg.model_dump(mode="json") for sg in segs]}


@handler(JobType.tts)
def _tts(ctx: JobContext) -> dict:
    """Narration audio + draft captions from the exact script (never rewritten by AI here)."""
    from studio import services
    from studio.captions.segment import script_words, segment_words
    from studio.config import get_settings
    from studio.db.models import MediaAsset
    from studio.speech.tts import get_provider
    from studio.storage import ProjectPaths

    p = ctx.payload
    st = get_settings()
    provider = get_provider(p.get("provider") or st.tts_provider)
    voice = p.get("voice") or (st.tts_voice if provider.name == "edge" else "en-us")
    rate = p.get("rate") or "+0%"
    with session_scope() as s:
        services.get_project(s, p["project_id"])
        asset = MediaAsset(project_id=p["project_id"], kind="narration",
                           original_filename="narration.wav", source_mode="copy",
                           status=AssetStatus.ingesting)
        s.add(asset)
        s.commit()
        aid = asset.id
    paths = ProjectPaths.for_project(p["project_id"]).ensure()
    out = paths.asset(aid, ".wav")
    ctx.progress(0.1, "synthesize")
    try:
        res = provider.synthesize(p["text"], voice, rate, out)
    except Exception as e:
        with session_scope() as s:
            a = services.get_asset(s, aid)
            a.status, a.error = AssetStatus.error, str(e)
            s.add(a)
            s.commit()
        raise
    words = [w.model_dump() for w in res.words] or script_words(res.text, res.duration_ms)
    segs = segment_words(words, id_prefix="n")
    with session_scope() as s:
        a = services.get_asset(s, aid)
        a.source_path = services.storage_rel(out)
        a.duration_ms = res.duration_ms
        a.status = AssetStatus.ready
        a.meta = res.model_dump()
        s.add(a)
        s.commit()
    return {"asset_id": aid, "duration_ms": res.duration_ms, "provider": res.provider,
            "voice": res.voice, "rate": res.rate, "text": res.text,
            "word_timing": "provider" if res.words else "estimated",
            "segments": [sg.model_dump(mode="json") for sg in segs]}


@handler(JobType.render)
def _render(ctx: JobContext) -> dict:
    from studio import services
    from studio.compose import DbResolver
    from studio.render.pipeline import render_composition
    from studio.storage import ProjectPaths

    rid = ctx.payload["render_id"]
    with session_scope() as s:
        r = s.get(Render, rid)
        if r is None:
            raise ValueError(f"render {rid} not found")
        r.status = "running"
        s.add(r)
        s.commit()
        paths = ProjectPaths.for_project(r.project_id).ensure()
        out = paths.render(rid)
        try:
            c = _load_composition(s, r.project_id)
            rep = render_composition(c, out, DbResolver(s, r.project_id),
                                     paths.root / "work" / f"render-{rid}",
                                     on_progress=lambda f, st: ctx.progress(f, st))
        except Exception as e:
            r.status, r.finished_at = "failed", utcnow()
            r.report = {"error": str(e)[-4000:]}
            s.add(r)
            s.commit()
            raise
        r.status = "succeeded" if rep.ok else "failed"
        r.output_path = services.storage_rel(out)
        from studio.compose import referenced_asset_ids
        from studio.library import credits

        r.report = {**rep.model_dump(mode="json"),
                    "credits": credits(s, referenced_asset_ids(c))}
        r.finished_at = utcnow()
        s.add(r)
        s.commit()
    if not rep.ok:
        bad = ", ".join(f"{c.name}={c.actual}" for c in rep.validation.checks if not c.ok)
        raise RuntimeError(f"render finished but failed validation: {bad}")
    return {"render_id": rid, "ok": rep.ok, "output": services.storage_rel(out),
            "timings_s": rep.timings_s}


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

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
from pathlib import Path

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
        """Throttled progress + heartbeat write. Raises JobCancelled when the creator cancelled
        this running job (J4): FFmpeg / Remotion children are stopped by their runners."""
        now = time.monotonic()
        if frac < 1.0 and now - self._last < self.min_interval_s:
            return
        self._last = now
        with session_scope() as s:
            queue.set_progress(s, self.job_id, frac, stage)
            if queue.cancel_requested(s, self.job_id):
                raise JobCancelled(self.job_id)


class JobCancelled(BaseException):  # noqa: N818
    """The creator cancelled a running job; raised from its next progress report. A
    BaseException (like Ctrl-C) so handlers' `except Exception` cleanup doesn't record it as a
    failure; the subprocess runners still stop their child on it."""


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
    """Draft captions from the chosen comms tracks. Does NOT modify project.json (rule 4).

    Tracks labelled `player:<id>` (a per-speaker file, or a stream that is one person) are
    transcribed one by one and their lines get that speaker; other tracks of the same source
    are mixed and transcribed together (speaker unknown, assignable in the editor)."""
    from studio.captions.segment import segment_words
    from studio.compose import DbResolver
    from studio.media.probe import probe
    from studio.render.pipeline import sync_source
    from studio.speech.transcribe import transcribe_range

    p = ctx.payload
    with session_scope() as s:
        c = _load_composition(s, p["project_id"])
        resolver = DbResolver(s, p["project_id"])
        by_id = {t.id: t for t in c.audio.tracks}
        track_ids = p.get("track_ids") or c.captions.transcript_track_ids
        if not track_ids:
            raise ValueError("choose which audio track(s) to caption (e.g. voice_chat)")
        roster = {pl.player_id for pl in c.roster.players}
        clip_ms = c.clip.duration_ms
        # (speaker, path, [stream index], start in file, lead before file starts)
        groups: list[tuple[str | None, Path, list[int], int, int]] = []
        mixed: dict[str, list[int]] = {}
        synced = {}
        for tid in track_ids:
            t = by_id.get(tid)
            if t is None or t.kind not in ("source", "speaker"):
                raise ValueError(f"track {tid!r} is not a comms track (source or speaker)")
            who = t.label[7:] if t.label and t.label.startswith("player:") else None
            who = who if who in roster else None
            if t.kind == "speaker":
                f = resolver.asset(t.asset_id, t.path)
                pos = c.clip.in_ms + t.sync_offset_ms
                groups.append((who, f, [probe(f).audio[0].index], max(0, pos), max(0, -pos)))
                continue
            sid = t.source_id or c.clip.source_id
            if sid not in synced:
                synced[sid] = sync_source(c, c.source(sid), resolver,
                                          lambda f: ctx.progress(0.2 * f, "extract"))
            ss = synced[sid]
            idx = int(ss.stream(t.stream_index or 0))
            if who:
                groups.append((who, Path(ss.ex.path), [idx], ss.seek_ms, ss.lead_ms))
            else:
                mixed.setdefault(sid, []).append(idx)
        for sid, idxs in mixed.items():
            ss = synced[sid]
            groups.append((None, Path(ss.ex.path), idxs, ss.seek_ms, ss.lead_ms))
        work = resolver.work_root / "work"

    segs, words, texts = [], [], []
    tr = None
    n = len(groups)
    for gi, (who, path, idxs, start, lead) in enumerate(groups):
        span = max(100, clip_ms - lead)
        tr = transcribe_range(path, idxs, start, span, work, model=p.get("model"),
                              language=p.get("language"),
                              on_progress=lambda f, st, gi=gi: ctx.progress(
                                  0.2 + 0.8 * (gi + f) / n, st))
        ws = [w.model_copy(update={"s": w.s + lead, "e": w.e + lead}) for w in tr.words]
        for sg in segment_words(ws, clip_duration_ms=clip_ms):
            segs.append(sg.model_copy(update={"id": f"{sg.id}_{gi}" if n > 1 else sg.id,
                                              "speaker_player_id": who}))
        words += [w.model_dump() for w in ws]
        texts.append(tr.text)
    segs.sort(key=lambda sg: sg.start_ms)
    assert tr is not None
    return {"track_ids": track_ids, "language": tr.language, "model": tr.model,
            "device": tr.device, "text": " ".join(texts), "words": words,
            "segments": [sg.model_dump(mode="json") for sg in segs],
            "speakers": sorted({g[0] for g in groups if g[0]})}


@handler(JobType.sync)
def _sync(ctx: JobContext) -> dict:
    """Suggest sync_offset_ms (target time - main time) by cross-correlating audio onsets:
    teammate POV game audio vs ours, or a speaker file vs our voice_chat track."""
    from studio.compose import DbResolver
    from studio.media.probe import probe
    from studio.sync import suggest_offset

    p = ctx.payload
    if p.get("method") == "replay_clock":
        return _sync_replay_clock(ctx)
    with session_scope() as s:
        c = _load_composition(s, p["project_id"])
        resolver = DbResolver(s, p["project_id"])
        main_src = c.source(c.clip.source_id)
        main = resolver.source(main_src)

        def stream_for(src, label: str, info) -> int:  # noqa: ANN001
            for lab in src.audio_tracks:
                if lab.label == label:
                    return lab.index
            if not info.audio:
                raise ValueError("no audio to sync with")
            return info.audio[0].index

        if p.get("source_id"):
            other = c.source(p["source_id"])
            rs = resolver.source(other)
            a_stream = stream_for(main_src, "game", main.info)
            b_path, b_stream = rs.path, stream_for(other, "game", rs.info)
            b_dur = rs.info.duration_ms
        else:
            t = next((x for x in c.audio.tracks if x.id == p["track_id"]), None)
            if t is None or t.kind != "speaker":
                raise ValueError("pick a speaker track to sync")
            b_path = resolver.asset(t.asset_id, t.path)
            info = probe(b_path)
            a_stream = stream_for(main_src, "voice_chat", main.info)
            b_stream, b_dur = info.audio[0].index, info.duration_ms
        work = resolver.work_root / "work"
    ctx.progress(0.2, "analyse")
    sug = suggest_offset(main.path, a_stream, b_path, b_stream, work,
                         a_start_ms=c.clip.in_ms, a_dur_ms=min(60_000, c.clip.duration_ms),
                         b_dur_ms=b_dur, max_offset_ms=max(b_dur, main.info.duration_ms))
    return {"offset_ms": sug.offset_ms, "confidence": sug.confidence, "method": "audio",
            "source_id": p.get("source_id"), "track_id": p.get("track_id")}


def _sync_replay_clock(ctx: JobContext) -> dict:
    """Exact POV sync for VALORANT replay recordings: both show the match clock (D-038)."""
    import shutil

    from studio import ocr, replay_sync
    from studio.compose import DbResolver
    from studio.media.source_ref import require_source

    p = ctx.payload
    engine = ocr.get_engine()  # fail fast with the install hint
    with session_scope() as s:
        c = _load_composition(s, p["project_id"])
        resolver = DbResolver(s, p["project_id"])
        other_src = c.source(p["source_id"])
        recs = []
        for src in (c.source(c.clip.source_id), other_src):
            r = resolver.source(src)
            if r.ref is not None:
                require_source(r.ref, rehash=False)
            v = r.info.video
            if v is None:
                raise ValueError("the replay clock needs a video recording")
            recs.append(replay_sync.Recording(r.path, v.width, v.height, v.cfr_fps,
                                              r.info.duration_ms))
        work = resolver.work_root / "work" / f"clock-{ctx.job_id}"
    try:
        res = replay_sync.suggest_offset(
            engine, recs[0], recs[1], in_ms=c.clip.in_ms, out_ms=c.clip.out_ms,
            current_offset_ms=other_src.sync_offset_ms, work=work, progress=ctx.progress)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {**res, "source_id": p["source_id"], "track_id": None}


@handler(JobType.chat_ocr)
def _chat_ocr(ctx: JobContext) -> dict:
    """Read in-game chat from the clip: sample the chat region at 2 fps, OCR, parse, merge
    repeated readings, match senders to the roster. Returns drafts only (rule 4)."""
    import shutil

    from studio import ocr
    from studio.compose import DbResolver
    from studio.media.ffmpeg import run_ffmpeg

    p = ctx.payload
    engine = ocr.get_engine()  # fail fast with the install hint
    with session_scope() as s:
        c = _load_composition(s, p["project_id"])
        resolver = DbResolver(s, p["project_id"])
        src = resolver.source(c.source(c.clip.source_id))
        frames_dir = resolver.work_root / "work" / f"chat-{ctx.job_id}"
    clip_ms = c.clip.duration_ms
    a, b = max(0, int(p.get("from_ms") or 0)), min(clip_ms, int(p.get("to_ms") or clip_ms))
    if b <= a:
        raise ValueError("empty range to read chat from")
    reg = ocr.Region(**p["region"]) if p.get("region") else ocr.CHAT_REGION
    fps = float(p.get("fps") or 2.0)
    frames_dir.mkdir(parents=True, exist_ok=True)
    try:
        ctx.progress(0.05, "frames")
        run_ffmpeg(ocr.sample_frames_args(src.path, c.clip.in_ms + a, b - a, reg, fps,
                                          frames_dir / "f%05d.png"))
        files = sorted(frames_dir.glob("f*.png"))
        seen = []
        for i, f in enumerate(files):
            t = a + round(int(f.stem[1:]) * 1000 / fps)
            seen.append((t, ocr.group_rows(engine.read(f))))
            ctx.progress(0.1 + 0.85 * (i + 1) / max(1, len(files)), "reading chat")
    finally:
        shutil.rmtree(frames_dir, ignore_errors=True)
    drafts = ocr.merge_chat(seen)
    roster = [(rp.player_id, rp.username) for rp in c.roster.players]
    out = []
    for d in drafts:
        d.player_id, _ = ocr.match_player(d.sender, roster)
        out.append({"channel": d.channel, "sender": d.sender, "message": d.message,
                    "first_ms": d.first_ms, "last_ms": d.last_ms, "conf": round(d.conf, 2),
                    "frames": d.frames, "player_id": d.player_id, "uncertain": d.uncertain})
    return {"frames": len(seen), "drafts": out}


@handler(JobType.scoreboard_ocr)
def _scoreboard_ocr(ctx: JobContext) -> dict:
    """Player names from a scoreboard: a screenshot file, or the recording at a clip time.
    Matches against the Players list; agents are left for the creator to pick."""
    import shutil

    from sqlmodel import select

    from studio import ocr
    from studio.compose import DbResolver
    from studio.db.models import Player
    from studio.media.ffmpeg import run_ffmpeg

    p = ctx.payload
    engine = ocr.get_engine()
    with session_scope() as s:
        players = [(pl.id, pl.username) for pl in s.exec(select(Player)).all()]
        tmp = None
        if p.get("path"):
            image = Path(p["path"])
        else:
            c = _load_composition(s, p["project_id"])
            resolver = DbResolver(s, p["project_id"])
            src = resolver.source(c.source(c.clip.source_id))
            tmp = resolver.work_root / "work" / f"scoreboard-{ctx.job_id}"
            tmp.mkdir(parents=True, exist_ok=True)
            image = tmp / "frame.png"
            at = c.clip.in_ms + int(p.get("at_ms") or 0)
            run_ffmpeg(ocr.frame_grab_args(src.path, at, image))
    try:
        ctx.progress(0.3, "reading names")
        # one box per name: joining boxes into rows can glue header words onto names
        bs = sorted(engine.read(image), key=lambda b: (round((b.y0 + b.y1) / 20), b.x0))
        rows = [ocr.Row(b.text, b.conf, (b.y0 + b.y1) / 2) for b in bs]
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
    names = ocr.scoreboard_names(rows, players)
    return {"candidates": [{"text": n.text, "conf": round(n.conf, 2), "player_id": n.player_id,
                            "username": n.username, "score": n.score} for n in names]}


@handler(JobType.analyse)
def _analyse(ctx: JobContext) -> dict:
    """Read the HUD (round banners, spike, defusing, killfeed rows, callouts, health) and find
    scene cuts in a recording (F1). Observations with evidence; reused while nothing changed."""
    from studio import ocr, services
    from studio.analysis import scan, store
    from studio.db.models import MediaAsset
    from studio.media.source_ref import require_source

    p = ctx.payload
    params = {"fps": float(p.get("fps") or 2.0)}
    with session_scope() as s:
        a = s.get(MediaAsset, p["media_id"])
        if a is None or a.kind != "video" or not a.duration_ms or not a.width or not a.height:
            raise ValueError("pick an ingested recording")
        key = store.cache_key(a, scan.ANALYZER, scan.VERSION, params)
        run = store.find_run(s, key)
        if run is not None and not p.get("force"):
            return {"media_id": a.id, "run_id": run.id, "cached": True, "stats": run.stats}
        ref = services.source_fingerprint(a)
        if ref is not None:
            require_source(ref, rehash=False)
        src, w, h, dur = services.source_abs_path(a), a.width, a.height, a.duration_ms
    engine = ocr.get_engine("crops")  # fails fast with the install hint
    ctx.progress(0.02, "reading the HUD")
    res = scan.scan(src, w, h, dur, engine, fps=params["fps"], on_progress=ctx.progress)
    stats = {"frames": res.frames, "ocr_reads": res.ocr_reads, "seconds": res.seconds,
             "observations": len(res.observations)}
    with session_scope() as s:
        a = s.get(MediaAsset, p["media_id"])
        assert a is not None
        run = store.save_run(s, a, scan.ANALYZER, scan.VERSION, params, key, res.observations,
                             stats)
        s.commit()
        return {"media_id": a.id, "run_id": run.id, "cached": False, "stats": stats}


@handler(JobType.highlights)
def _highlights(ctx: JobContext) -> dict:
    """Rank likely moments in a whole recording (comms spikes, killfeed changes, laughter in an
    existing transcript). Signals with their evidence, never claims about what happened."""
    from sqlmodel import select

    from studio import compose, highlights, services
    from studio.db.models import AudioStream, MediaAsset
    from studio.media.source_ref import require_source

    p = ctx.payload
    with session_scope() as s:
        a = s.get(MediaAsset, p["media_id"])
        if a is None or a.kind != "video" or not a.duration_ms:
            raise ValueError("pick an ingested recording")
        ref = services.source_fingerprint(a)
        if ref is not None:
            require_source(ref, rehash=False)
        src = services.source_abs_path(a)
        streams = s.exec(select(AudioStream).where(AudioStream.asset_id == a.id)).all()
        comms = [st.stream_index for st in streams
                 if st.label in ("voice_chat", "my_mic") or (st.label or "").startswith("player:")]
        duration = a.duration_ms
        transcript: list[tuple[int, str]] = []
        c = compose.get_composition(services.get_project(s, a.project_id))
        if c is not None and c.source(c.clip.source_id).media_id == a.id:
            transcript = [(c.clip.in_ms + seg.start_ms, seg.text) for seg in c.captions.segments]
    region = tuple(p["killfeed_region"]) if p.get("killfeed_region") else highlights.KILLFEED_REGION
    ctx.progress(0.05, "comms")
    moments = highlights.analyse(src, duration, comms, region, transcript, on_progress=ctx.progress)
    return {
        "media_id": p["media_id"], "comms_streams": comms,
        "moments": [{"t_ms": m.t_ms, "score": m.score, "start_ms": m.start_ms, "end_ms": m.end_ms,
                     "signals": [{"t_ms": x.t_ms, "kind": x.kind, "score": x.score,
                                  "evidence": x.evidence} for x in m.signals]}
                    for m in moments],
    }


@handler(JobType.cleanup_scan)
def _cleanup_scan(ctx: JobContext) -> dict:
    """Find still bands in a recording (a replay/player control bar, black borders) and suggest a
    cleanup. A draft: nothing changes until the creator applies it."""
    import numpy as np

    from studio import services
    from studio.db.models import MediaAsset
    from studio.media import cleanup
    from studio.media.ffmpeg import stream_ffmpeg
    from studio.media.source_ref import require_source

    p = ctx.payload
    with session_scope() as s:
        a = s.get(MediaAsset, p["media_id"])
        if a is None or a.kind != "video" or not a.duration_ms:
            raise ValueError("pick an ingested recording")
        ref = services.source_fingerprint(a)
        if ref is not None:
            require_source(ref, rehash=False)
        src = services.source_abs_path(a)
        duration = a.duration_ms
    times = cleanup.scan_times(duration, start_ms=p.get("in_ms") or 0, end_ms=p.get("out_ms"))
    frames = []
    for i, t in enumerate(times):
        size = cleanup.SCAN_W * cleanup.SCAN_H
        raw = b"".join(stream_ffmpeg(cleanup.gray_frame_args(src, t), size))
        if len(raw) == cleanup.SCAN_W * cleanup.SCAN_H:
            frames.append(np.frombuffer(raw, np.uint8).reshape(cleanup.SCAN_H, cleanup.SCAN_W))
        ctx.progress(0.8 * (i + 1) / len(times), "frames")
    if len(frames) < 8:
        raise ValueError("couldn't read enough frames from the recording")
    res = cleanup.suggest(np.stack(frames))
    res["media_id"] = p["media_id"]
    res["label"] = None
    band = res["cut_band"]
    if band:  # name it when OCR can read the replay bar's round counter / speed
        try:
            res["label"] = _band_label(src, times[len(times) // 2], band)
        except Exception as e:  # OCR is optional; the band stands on its own
            log.info("cleanup scan: no band label (%s)", e)
    ctx.progress(1.0, "done")
    return res


def _band_label(src, at_ms: int, band: dict) -> str | None:  # noqa: ANN001
    import tempfile

    from studio import ocr
    from studio.media import cleanup
    from studio.media.ffmpeg import run_ffmpeg

    with tempfile.TemporaryDirectory() as d:
        img = Path(d) / "band.png"
        h = band["y1"] - band["y0"]
        run_ffmpeg(["-ss", f"{at_ms / 1000:.3f}", "-i", src, "-frames:v", "1", "-an", "-vf",
                    f"crop=iw:ih*{h:.4f}:0:ih*{band['y0']:.4f},scale=iw*2:ih*2", img])
        texts = [b.text for b in ocr.get_engine().read(img)]
    return "valorant_replay_bar" if cleanup.looks_like_replay_bar(texts) else None


@handler(JobType.assist)
def _assist(ctx: JobContext) -> dict:
    """Edit-by-chat: ask the model for a JSON Patch to project.json. Returns a proposal for the
    creator to review; nothing is saved here (rule 4)."""
    from sqlmodel import col, select

    from studio import assistant, compose, conversation, services
    from studio.db.models import AssistTurn, Job, JobStatus, LibraryItem

    p = ctx.payload
    pid = p["project_id"]
    turn_id = p.get("turn_id")
    history: list[dict] | None = None
    items: list[dict] | None = None
    with session_scope() as s:
        c = _load_composition(s, pid)
        doc = c.model_dump(mode="json")
        if turn_id:  # G4: the conversation so far + the items it can refer to
            t = s.get(AssistTurn, turn_id)
            before = [x for x in conversation.turns(s, t.session_id) if x.n < t.n] if t else []
            history = conversation.history_for_prompt(before)
            items = conversation.items_index(doc, conversation.added_by_turn(before))
        media_id = c.source(c.clip.source_id).media_id
        last = s.exec(select(Job).where(Job.type == JobType.highlights,
                                        Job.status == JobStatus.succeeded,
                                        Job.project_id == pid)
                      .order_by(col(Job.created_at).desc())).first()
        moments = []
        if last and last.result and last.result.get("media_id") == media_id:
            for m in last.result.get("moments", []):
                t = m["t_ms"] - c.clip.in_ms
                if 0 <= t < c.clip.duration_ms:
                    moments.append({"t_ms": t, "score": m["score"],
                                    "evidence": [x["evidence"] for x in m["signals"]]})
        library = [{"id": it.id, "kind": it.kind, "name": it.name, "tags": it.tags,
                    "duration_ms": it.duration_ms}
                   for it in s.exec(select(LibraryItem)).all()
                   if it.kind in ("meme_image", "meme_video", "sfx")]

    def validate(d: dict) -> None:
        with session_scope() as s2:
            compose.validate_for_project(s2, pid, d)

    ctx.progress(0.1, "asking the model")
    try:
        prop = assistant.propose(doc, p["brief"], moments=moments, library=library,
                                 validate=validate, history=history, items=items)
    except Exception as e:
        if turn_id:
            with session_scope() as s:
                t = s.get(AssistTurn, turn_id)
                if t:
                    t.status, t.error = "failed", str(e).split("\n")[0][:500]
                    s.add(t)
                    s.commit()
        raise
    out = {"summary": prop.summary, "patch": prop.patch, "uncertain": prop.uncertain,
           "changes": assistant.describe(doc, prop.patch), "attempts": prop.attempts,
           "base_hash": assistant.doc_hash(doc), "turn_id": turn_id}
    with session_scope() as s:
        services.get_project(s, pid)  # still exists
        t = s.get(AssistTurn, turn_id) if turn_id else None
        if t:
            t.status = "proposed"
            t.summary, t.patch, t.changes = out["summary"], out["patch"], out["changes"]
            t.uncertain, t.base_hash = out["uncertain"], out["base_hash"]
            s.add(t)
            s.commit()
    return out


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


def _record_final(s, r: Render, c, duration_ms: int) -> None:  # noqa: ANN001
    from studio import preferences
    from studio.db.models import LibraryItem

    try:
        mood = None
        music = c.audio.music
        if music and music.asset_id:
            it = s.get(LibraryItem, music.asset_id)
            mood = getattr(it, "mood_auto", None) if it else None
        data = preferences.final_choices(c.model_dump(mode="json"), duration_ms, mood)
        data |= {"render_id": r.id, "variant": r.variant_id}
        preferences.record(s, "final", "final", data, r.project_id, commit=False)
        if r.variant_id:
            preferences.record(s, "variant", "used", {"approach": r.variant_id,
                                                      "render_id": r.id},
                               r.project_id, commit=False)
    except Exception as e:  # learning must never fail a render
        log.warning("couldn't record the render's choices: %s", e)


def failure_report(e: BaseException) -> dict:
    """D-069A: a failed render's report: the error, the stage it stopped in, the encoder, the
    stage timings so far and, for the common machine problems, what to do."""
    from studio.render.pipeline import failure_hint

    rep: dict = {"error": str(e)[-4000:], "kind": type(e).__name__}
    for key, attr in (("stage", "render_stage"), ("encoder", "render_encoder"),
                      ("timings_s", "render_timings")):
        if getattr(e, attr, None) is not None:
            rep[key] = getattr(e, attr)
    if (h := failure_hint(e)) is not None:
        rep["hint"] = h
    return rep


def _rmdir_if_empty(d: Path) -> None:
    try:
        d.rmdir()
    except OSError:  # missing, or keeps files someone asked to keep
        pass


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
        work = paths.root / "work" / f"render-{rid}"
        try:
            c = _load_composition(s, r.project_id).with_variant(r.variant_id)
            rep = render_composition(c, out, DbResolver(s, r.project_id), work,
                                     on_progress=lambda f, st: ctx.progress(f, st))
        except Exception as e:
            r.status, r.finished_at = "failed", utcnow()
            r.report = failure_report(e)
            s.add(r)
            s.commit()
            raise
        finally:
            _rmdir_if_empty(work)
        r.status = "succeeded" if rep.ok else "failed"
        r.output_path = services.storage_rel(out)
        from studio.compose import referenced_asset_ids
        from studio.library import credits

        r.report = {**rep.model_dump(mode="json"),
                    "credits": credits(s, referenced_asset_ids(c))}
        r.finished_at = utcnow()
        s.add(r)
        if rep.ok:  # I1: what this Short shipped with (manual adjustments included)
            _record_final(s, r, c, rep.duration_ms)
        s.commit()
    if not rep.ok:
        bad = ", ".join(f"{c.name}={c.actual}" for c in rep.validation.checks if not c.ok)
        raise RuntimeError(f"render finished but failed validation: {bad}")
    return {"render_id": rid, "ok": rep.ok, "output": services.storage_rel(out),
            "timings_s": rep.timings_s}


@handler(JobType.export)
def _export(ctx: JobContext) -> dict:  # noqa: C901
    """H1: make an export of a finished render (copy or re-encode), check it against the master,
    write the chosen cover and a sidecar next to it."""
    import json

    from studio import compose, services
    from studio import export as ex
    from studio.db.models import Export, Project
    from studio.media.audio_mix import measure_loudness
    from studio.media.encoder import detect_h264_encoder, run_encode
    from studio.media.ffmpeg import run_ffmpeg
    from studio.render.validate import extract_frame, validate_output

    eid = ctx.payload["export_id"]
    with session_scope() as s:
        e = s.get(Export, eid)
        if e is None:
            raise ValueError(f"export {eid} not found")
        r = s.get(Render, e.render_id)
        p = s.get(Project, e.project_id)
        master = services.storage_abs(r.output_path) if r else None
        if r is None or r.status != "succeeded" or master is None or not master.is_file():
            raise ValueError("the render to export is missing (re-render first)")
        rep = r.report or {}
        val = rep.get("validation") or {}
        st = ex.Settings(**e.settings)
        c = compose.get_composition(p)
        cv = c.with_variant(r.variant_id) if c and r.variant_id and any(
            v.id == r.variant_id for v in c.variants) else c
        ln = cv.audio.loudness if cv else None
        ceiling = ln.true_peak_db if ln and ln.enabled else None
        abr = cv.output.audio_bitrate_kbps if cv else 256
        out = ex.target_path(get_settings().export_path, p.title,
                             cv.title_bar.text if cv and cv.title_bar.text else None,
                             r.variant_name, e.preset, utcnow())
        e.status = "running"
        s.add(e)
        s.commit()
        credits = rep.get("credits") or []
    out.parent.mkdir(parents=True, exist_ok=True)
    ensure_free_space(out.parent, master.stat().st_size)
    part = out.with_suffix(".part.mp4")
    try:
        ctx.progress(0.1, "encoding" if not ex.is_copy(st) else "copying")
        run_encode(lambda enc: ["-y", *ex.ffmpeg_args(master, part, st, enc, abr)],
                   detect_h264_encoder())
        copied = ex.audio_copied(st, abr)
        fix = None
        if not copied and ceiling is not None:  # AAC again: keep the true peak under the ceiling
            tp = measure_loudness(part)["true_peak_dbtp"]
            if tp is not None and tp > ceiling + 0.05:
                fix = round(tp - ceiling + 0.1, 2)
                fixed = out.with_suffix(".fix.mp4")
                run_ffmpeg(["-y", "-i", part, "-map", "0", "-c:v", "copy", "-af",
                            f"volume=-{fix}dB", "-c:a", "aac", "-b:a",
                            f"{ex.QUALITY[st.quality][2]}k", "-movflags", "+faststart", fixed])
                fixed.replace(part)
        part.replace(out)
        ctx.progress(0.7, "checking")
        fps = st.fps or round(val.get("fps") or (cv.output.fps if cv else 30))
        v = validate_output(out, width=st.width, height=st.height, fps=fps,
                            duration_ms=rep.get("duration_ms") or val.get("duration_ms") or 0,
                            target_lufs=None, true_peak_db=None)
        checks = [ch.model_dump() for ch in v.checks]
        checks += ex.loudness_checks(val.get("loudness"), v.loudness,
                                     ceiling if not copied else None, copied)
        ok = all(ch["ok"] or ch.get("warning") for ch in checks)
        cover = None
        if e.cover_ms is not None:
            t = max(0, min(e.cover_ms, (v.duration_ms or 1) - 1))
            cover = extract_frame(out, t, out.with_suffix(".cover.jpg"), size=None).name
        report = {"ok": ok, "checks": checks, "loudness": v.loudness, "fps": v.fps,
                  "duration_ms": v.duration_ms, "audio": "copied" if copied else "re-encoded",
                  "peak_fix_db": fix, "cover": cover, "file": out.name}
        out.with_suffix(".json").write_text(json.dumps({
            "project": p.title, "variant": r.variant_name, "render_id": r.id,
            "preset": e.preset, "settings": e.settings, "cover_ms": e.cover_ms,
            "credits": credits, **report}, indent=2, ensure_ascii=False))
    except BaseException as err:  # a cancel too (D-069A): never leave half a file behind
        part.unlink(missing_ok=True)
        out.with_suffix(".fix.mp4").unlink(missing_ok=True)
        if isinstance(err, Exception):
            with session_scope() as s:
                e = s.get(Export, eid)
                e.status, e.finished_at = "failed", utcnow()
                e.report = {**(e.report or {}), "error": str(err)[-4000:]}
                s.add(e)
                s.commit()
        raise
    with session_scope() as s:
        e = s.get(Export, eid)
        e.status = "succeeded" if ok else "failed"
        e.path, e.size_bytes, e.report = str(out), out.stat().st_size, report
        e.finished_at = utcnow()
        s.add(e)
        s.commit()
    if not ok:
        bad = ", ".join(f"{ch['name']}={ch['actual']}" for ch in checks
                        if not ch["ok"] and not ch.get("warning"))
        raise RuntimeError(f"export written but failed its checks: {bad}")
    return {"export_id": eid, "path": str(out), "ok": ok}


@handler(JobType.youtube_upload)
def _youtube_upload(ctx: JobContext) -> dict:
    """H2: upload one confirmed Short (resuming the session if there is one), then the cover."""
    import tempfile

    from studio import youtube as yt
    from studio.db.models import YoutubeUpload
    from studio.render.validate import extract_frame

    uid = ctx.payload["upload_id"]

    def save(**kw) -> None:  # noqa: ANN003
        with session_scope() as s:
            u = s.get(YoutubeUpload, uid)
            for k, v in kw.items():
                setattr(u, k, v)
            s.add(u)
            s.commit()

    with session_scope() as s:
        u = s.get(YoutubeUpload, uid)
        if u is None or u.status == "cancelled":
            return {"upload_id": uid, "skipped": True}
        path, session, privacy = Path(u.path), u.session_uri, u.privacy
        meta = yt.body(u.title, u.description, list(u.tags), privacy)
        cover_ms = u.cover_ms
    try:
        if not path.is_file():
            raise yt.YouTubeError("the file to upload is gone (export or render again)")
        size = path.stat().st_size
        save(status="uploading", size_bytes=size, error="")
        start = 0
        if session:
            start, done = yt.resume_offset(session, size)
        else:
            session = yt.open_session(meta, size)
            save(session_uri=session)
            done = None

        def progress(sent: int, total: int) -> None:
            save(bytes_sent=sent)
            ctx.progress(0.05 + 0.9 * sent / max(1, total), "uploading")

        video = done or yt.send(session, path, start, progress)
        vid = video.get("id")
        warnings: list[str] = []
        got = (video.get("status") or {}).get("privacyStatus")
        if got and got != privacy:
            warnings.append(f"YouTube set the video to {got} (you chose {privacy})")
        if cover_ms is not None and vid:
            with tempfile.TemporaryDirectory() as d:
                jpg = extract_frame(path, cover_ms, Path(d) / "cover.jpg", size=None)
                why = yt.set_thumbnail(vid, jpg)
                if why:
                    warnings.append(why)
        save(status="succeeded", video_id=vid, bytes_sent=size, warnings=warnings,
             session_uri=None, finished_at=utcnow())
    except Exception as e:
        extra = {} if session else {"quota_units": 0}  # nothing reached YouTube: no quota used
        save(status="failed", error=str(e).split("\n")[0][:500], finished_at=utcnow(), **extra)
        raise
    return {"upload_id": uid, "video_id": vid}


# ---------------------------------------------------------------- loop


def _format_error(e: BaseException) -> str:
    if isinstance(e, FFmpegError):
        return str(e)
    tb = "".join(traceback.format_exception(e, limit=6))
    return f"{type(e).__name__}: {e}\n\n{tb}"


_last_beat = 0.0


def _heartbeat(state: str, force: bool = False) -> None:
    """J4/J5: the worker says it's alive (app_settings `worker`), at most every 10 s. Lets
    diagnostics tell "no worker running" from "queue empty", and spot a second worker."""
    global _last_beat
    if not force and time.monotonic() - _last_beat < 10:
        return
    _last_beat = time.monotonic()
    from studio.db.models import AppSetting

    try:
        with session_scope() as s:
            row = s.get(AppSetting, "worker") or AppSetting(key="worker")
            prev = dict(row.value or {})
            seen = {k: v for k, v in (prev.get("seen") or {}).items()}
            seen[worker_id()] = utcnow().isoformat()
            row.value = {"id": worker_id(), "state": state, "at": utcnow().isoformat(),
                         "pid": os.getpid(), "seen": dict(sorted(seen.items(),
                                                                 key=lambda kv: kv[1])[-5:])}
            row.updated_at = utcnow()
            s.add(row)
            s.commit()
    except Exception as e:  # noqa: BLE001
        log.debug("heartbeat failed: %s", e)


def run_job(job: Job) -> bool:
    """Run one claimed job. Returns True on success."""
    _heartbeat(f"running {job.type}", force=True)
    ctx = JobContext(job.id, job.type, dict(job.payload), job.project_id)
    log.info("job %s (%s) started: %s", job.id, job.type, job.payload)
    try:
        ensure_free_space(get_settings().storage_dir)
        fn = HANDLERS.get(JobType(job.type))
        if fn is None:
            raise ValueError(f"no handler for job type {job.type!r}")
        result = fn(ctx)
    except JobCancelled:
        log.warning("job %s cancelled while running", job.id)
        with session_scope() as s:
            queue.mark_cancelled(s, job.id)
        _after(job)
        return False
    except KeyboardInterrupt:
        log.warning("job %s interrupted; requeueing", job.id)
        with session_scope() as s:
            queue.requeue(s, job.id)
        raise
    except Exception as e:  # noqa: BLE001 — every failure is recorded on the job
        log.error("job %s failed: %s", job.id, e)
        with session_scope() as s:
            queue.fail(s, job.id, _format_error(e))
        _after(job)
        return False
    with session_scope() as s:
        queue.finish(s, job.id, result)
    log.info("job %s succeeded", job.id)
    _after(job)
    return True


def _after(job: Job) -> None:
    """J3: a finished job may let the project's pipeline run move on."""
    from studio import pipeline

    try:
        with session_scope() as s:
            pipeline.on_job_done(s, job.project_id)
    except Exception as e:  # noqa: BLE001 — never fail the job for the pipeline's sake
        log.warning("pipeline after job %s: %s", job.id, e)


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def run_once(wid: str | None = None) -> bool | None:
    """Claim and run one job. None = queue empty."""
    with session_scope() as s:
        job = queue.claim_next(s, wid or worker_id())
    if job is None:
        return None
    return run_job(job)


def _idle_tasks() -> None:
    """Work done between jobs: J1 folder scan (only when enabled, throttled), J3 pipeline runs."""
    from studio import pipeline, watch

    _heartbeat("idle")
    try:
        with session_scope() as s:
            res = watch.maybe_scan(s)
        if res and res["imported"]:
            log.info("watch: imported %d new recording(s)", len(res["imported"]))
    except Exception as e:  # noqa: BLE001 — a scan problem must never stop the worker
        log.warning("watch scan failed: %s", e)
    try:
        with session_scope() as s:
            pipeline.tick(s)
    except Exception as e:  # noqa: BLE001
        log.warning("pipeline tick failed: %s", e)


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
                _idle_tasks()
                time.sleep(poll_s)
    except KeyboardInterrupt:
        # ignore the duplicate SIGINT/SIGTERM that a process-group shutdown delivers
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        log.info("worker stopping")

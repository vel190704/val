"""J5: monitoring and diagnostics (D-065). What ran, how long it took, what failed and why, what
the machine has, which optional engines are usable, and a report the creator can save.

Nothing here contacts a service. Secrets are never read into the output: only whether they are
set. Text that may carry private content (job errors, paths) goes through `redact`: the home
folder becomes `~`, tokens / keys / emails are masked, and file names of recordings outside the
studio's storage are reduced to their last component. Transcripts, chat and titles are left out
of the report entirely.
"""

from __future__ import annotations

import importlib.util
import platform
import re
import shutil
import statistics
from datetime import datetime, timedelta
from pathlib import Path

from sqlmodel import Session, col, select

from studio.config import get_settings
from studio.db.models import AnalysisRun, AppSetting, Job, JobStatus, Observation, Render, utcnow
from studio.db.session import as_utc

_SECRETS = [
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 ***"),
    (re.compile(r"\bya29\.[A-Za-z0-9._-]+"), "***"),  # Google access tokens
    (re.compile(r"\b1//[A-Za-z0-9._-]{10,}"), "***"),  # Google refresh tokens
    (re.compile(r"\bsk-ant-[A-Za-z0-9_-]+"), "***"),
    (re.compile(r"(?i)\b(api[_-]?key|token|secret|password|client_secret|refresh_token|"
                r"access_token|code)(\"?\s*[:=]\s*\"?)[^\s\"',&]+"), r"\1\2***"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<email>"),
]
_ABS_PATH = re.compile(r"(?<![\w.:/])(/(?:[^\s/\"':]+/)+)([^\s/\"':]+)")


def redact(text: str | None, limit: int = 600) -> str:
    if not text:
        return ""
    out = text
    for rx, rep in _SECRETS:
        out = rx.sub(rep, out)
    storage = str(get_settings().storage_dir.resolve())
    home = str(Path.home())

    def path(m: re.Match) -> str:
        full = m.group(0)
        if full.startswith(storage):
            return "<storage>" + full[len(storage):]
        if full.startswith(("/usr/", "/bin/", "/opt/", "/proc/", "/tmp/")):
            return full
        return f"…/{m.group(2)}"  # a recording or a folder of the creator's: name only

    out = _ABS_PATH.sub(path, out)
    out = out.replace(home, "~")
    return out[:limit]


# ---------------------------------------------------------------- jobs


def _pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    k = min(len(xs) - 1, max(0, round(p * (len(xs) - 1))))
    return round(xs[k], 1)


def job_stats(jobs: list[dict]) -> list[dict]:
    """Per job type: counts by outcome, failure rate, duration median / p95 (seconds), the most
    recent failure's first line. Pure; `jobs` are dicts with type, status, started_at,
    finished_at, error."""
    by: dict[str, list[dict]] = {}
    for j in jobs:
        by.setdefault(str(j["type"]), []).append(j)
    out = []
    for t, js in sorted(by.items()):
        counts: dict[str, int] = {}
        for j in js:
            counts[str(j["status"])] = counts.get(str(j["status"]), 0) + 1
        durs = [(j["finished_at"] - j["started_at"]).total_seconds() for j in js
                if j["status"] == JobStatus.succeeded and j.get("started_at")
                and j.get("finished_at")]
        ended = counts.get("succeeded", 0) + counts.get("failed", 0)
        fails = sorted((j for j in js if j["status"] == JobStatus.failed),
                       key=lambda j: j.get("finished_at") or datetime.min, reverse=True)
        out.append({
            "type": t, "total": len(js), "counts": counts,
            "failure_rate": round(counts.get("failed", 0) / ended, 2) if ended else None,
            "median_s": round(statistics.median(durs), 1) if durs else None,
            "p95_s": _pct(durs, 0.95),
            "last_failure": redact((fails[0].get("error") or "").strip().splitlines()[0]
                                   if fails and fails[0].get("error") else "", 200),
        })
    return out


def jobs_window(s: Session, days: int = 7) -> list[dict]:
    since = utcnow() - timedelta(days=days)
    rows = s.exec(select(Job).where(Job.created_at >= since)).all()
    return [{"type": j.type, "status": j.status, "started_at": as_utc(j.started_at),
             "finished_at": as_utc(j.finished_at), "error": j.error} for j in rows]


def queue_state(s: Session) -> dict:
    running = s.exec(select(Job).where(Job.status == JobStatus.running)).all()
    queued = s.exec(select(Job).where(Job.status == JobStatus.queued)).all()
    now = utcnow()
    stale = [j.id for j in running
             if j.heartbeat_at and now - as_utc(j.heartbeat_at) > timedelta(minutes=5)]
    return {"running": len(running), "queued": len(queued), "stale_running": stale,
            "oldest_queued_s": round(min(((now - as_utc(j.created_at)).total_seconds()
                                          for j in queued), default=0), 0)}


def worker_state(s: Session, now: datetime | None = None) -> dict:
    now = now or utcnow()
    row = s.get(AppSetting, "worker")
    v = (row.value or {}) if row else {}
    at = _iso(v.get("at"))
    alive = bool(at and now - at < timedelta(seconds=60))
    recent = [k for k, t in (v.get("seen") or {}).items()
              if (x := _iso(t)) and now - x < timedelta(seconds=60)]
    notes = []
    if not alive:
        notes.append("no worker has reported in the last minute: start it (`make dev` or "
                     "`studio worker`), or jobs will wait")
    if len(recent) > 1:
        notes.append(f"{len(recent)} workers are running: heavy GPU jobs (renders, captions, "
                     "OCR) could run at once. One worker is the measured setup")
    return {"alive": alive, "state": v.get("state"), "last_seen": at, "workers_recent":
            len(recent), "notes": notes}


def _iso(v: str | None) -> datetime | None:
    try:
        return as_utc(datetime.fromisoformat(v)) if v else None
    except ValueError:
        return None


# ---------------------------------------------------------------- engines / providers


def _has(mod: str) -> bool:
    try:
        return importlib.util.find_spec(mod) is not None
    except (ImportError, ValueError):
        return False


def providers() -> list[dict]:
    """What each optional engine needs and whether it's there. No network, no model loading."""
    st = get_settings()
    from studio import youtube

    yt = youtube.status()
    models = st.models_path
    whisper_dl = sorted(p.name for p in models.glob("*whisper*")) if models.exists() else []
    out = [
        {"name": "ffmpeg", "ok": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
         "detail": "needed for everything media"},
        {"name": "node (renderer)", "ok": bool(st.node_bin or shutil.which("node")),
         "detail": "Remotion renders the overlays"},
        {"name": "speech to text (faster-whisper)", "ok": _has("faster_whisper"),
         "detail": f"model {st.whisper_model} on {st.whisper_device}; "
                   + (f"downloaded: {', '.join(whisper_dl)}" if whisper_dl
                      else "downloads on first use")},
        {"name": "HUD / chat OCR (RapidOCR)", "ok": _has("rapidocr_onnxruntime") or
         _has("rapidocr"), "detail": "local; nothing is sent anywhere"},
        {"name": "AI edit / titles (Claude)", "ok": _has("anthropic") and bool(
            st.anthropic_api_key.get_secret_value() or _env("ANTHROPIC_API_KEY")),
         "detail": f"model {st.llm_model}; sends the edit as text only, when you ask"},
        {"name": "YouTube", "ok": bool(yt["connected"]),
         "detail": "connected" if yt["connected"] else
         ("client set up, not connected" if yt["client"] else "not set up")},
        {"name": "text to speech", "ok": True, "detail": f"provider {st.tts_provider}"},
        {"name": "visual gameplay model", "ok": False,
         "detail": "none: deferred until a measured local model or an approved provider exists "
                   "(D-044)"},
    ]
    try:
        from studio.media.encoder import detect_h264_encoder

        enc = detect_h264_encoder()
        out.insert(1, {"name": "H.264 encoder", "ok": True,
                       "detail": f"{enc}" + (" (GPU)" if "nvenc" in enc else " (CPU)")})
    except Exception as e:  # noqa: BLE001
        out.insert(1, {"name": "H.264 encoder", "ok": False, "detail": redact(str(e), 160)})
    return out


def _env(k: str) -> str:
    import os

    return os.environ.get(k, "")


# ---------------------------------------------------------------- caches, renders


def cache_status(s: Session) -> dict:
    from studio import resources

    root = get_settings().storage_dir
    runs = s.exec(select(AnalysisRun)).all()
    n_obs = len(s.exec(select(Observation.id)).all())
    rem = root / "cache" / "remotion"
    return {"analysis_runs": len(runs), "observations": n_obs,
            "analysis_by": _count(r.analyzer for r in runs),
            "renderer_cache_bytes": resources.du(rem)[0] if rem.exists() else 0}


def _count(xs) -> dict:  # noqa: ANN001
    out: dict[str, int] = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out


def render_health(s: Session, last: int = 20) -> dict:
    rows = s.exec(select(Render).order_by(col(Render.created_at).desc()).limit(last)).all()
    counts = _count(str(r.status) for r in rows)
    warn: dict[str, int] = {}
    invalid = 0
    for r in rows:
        v = (r.report or {}).get("validation") or {}
        if r.status == JobStatus.succeeded and v and not v.get("ok", True):
            invalid += 1
        for c in v.get("checks") or []:
            if not c.get("ok") and c.get("warning"):
                warn[c.get("name", "?")] = warn.get(c.get("name", "?"), 0) + 1
    done = counts.get("succeeded", 0) + counts.get("failed", 0)
    return {"last": len(rows), "counts": counts,
            "failure_rate": round(counts.get("failed", 0) / done, 2) if done else None,
            "invalid": invalid, "qa_warnings": dict(sorted(warn.items(), key=lambda kv: -kv[1]))}


# ---------------------------------------------------------------- the whole picture


def overview(s: Session, days: int = 7) -> dict:
    from studio import resources

    return {"generated_at": utcnow(), "resources": resources.snapshot(),
            "worker": worker_state(s), "queue": queue_state(s),
            "jobs": job_stats(jobs_window(s, days)), "days": days,
            "providers": providers(), "caches": cache_status(s), "renders": render_health(s)}


def report(s: Session) -> dict:
    """The overview plus non-secret settings and versions, for saving or sharing. Contains no
    transcript, chat, title or credential."""
    st = get_settings()
    from importlib.metadata import PackageNotFoundError, version

    try:
        v = version("studio")
    except PackageNotFoundError:
        v = "dev"
    settings = {
        "storage_dir": redact(str(st.storage_dir)), "min_free_bytes": st.min_free_bytes,
        "source_roots": len(st.source_root_paths), "whisper_model": st.whisper_model,
        "whisper_device": st.whisper_device, "llm_model": st.llm_model,
        "llm_effort": st.llm_effort, "tts_provider": st.tts_provider,
        "render_concurrency": st.render_concurrency, "force_encoder": st.force_encoder or None,
        "anthropic_api_key_set": bool(st.anthropic_api_key.get_secret_value()),
        "database": "sqlite" if st.db_url.startswith("sqlite") else "other",
    }
    o = overview(s)
    for d in o["resources"]["disk"].values():
        d["path"] = redact(d["path"])
    return {"studio_version": v, "python": platform.python_version(),
            "platform": f"{platform.system()} {platform.release()} {platform.machine()}",
            "settings": settings, **o}

"""H2: YouTube channel connection + confirmed uploads. Tokens never leave the server."""

from __future__ import annotations

import html
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from studio import services
from studio import youtube as yt
from studio.config import get_settings
from studio.db.models import Export, JobType, Render, YoutubeUpload
from studio.db.session import as_utc, get_session
from studio.worker import queue

router = APIRouter(tags=["youtube"])


def _quota(s: Session) -> dict:
    day = yt.pacific_day()
    used = sum(u.quota_units for u in s.exec(select(YoutubeUpload)
                                             .where(YoutubeUpload.quota_day == day)).all())
    return {"day": day, "used": used, "limit": get_settings().youtube_daily_quota,
            "per_upload": yt.COST["insert"]}


@router.get("/youtube/status")
def status(s: Session = Depends(get_session)) -> dict:
    return {**yt.status(), "quota": _quota(s)}


@router.post("/youtube/client")
def set_client(body: dict) -> dict:
    """The creator's own OAuth client (Desktop app) JSON. Stored 0600, never returned."""
    try:
        return yt.save_client(body)
    except yt.YouTubeError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/youtube/connect")
def connect() -> dict:
    try:
        return {"auth_url": yt.start_auth(get_settings().youtube_redirect_base)}
    except yt.YouTubeError as e:
        raise HTTPException(409, str(e)) from e


def _page(title: str, text: str) -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
                        f"<body style='font-family:sans-serif;padding:2em'><h2>"
                        f"{html.escape(title)}</h2><p>{html.escape(text)}</p>"
                        "<p>You can close this tab.</p></body>")


@router.get("/youtube/oauth/callback", response_class=HTMLResponse)
def callback(code: str = "", state: str = "", error: str = "") -> HTMLResponse:
    if error:
        return _page("Not connected", f"Google said: {error}")
    try:
        ch = yt.finish_auth(code, state)
    except yt.YouTubeError as e:
        return _page("Not connected", str(e))
    return _page("YouTube connected", f"Uploads will go to “{ch['title']}”, private unless "
                 "you choose otherwise for each upload.")


@router.post("/youtube/disconnect", status_code=204)
def disconnect() -> None:
    yt.disconnect()


class UploadIn(BaseModel):
    title: str = Field(max_length=200)
    description: str = ""
    tags: list[str] = Field(default_factory=list, max_length=60)
    privacy: str = "private"
    export_id: str | None = None
    cover_ms: int | None = Field(None, ge=0)
    confirm: bool = False
    confirm_visibility: str | None = Field(
        None, description="must repeat `privacy` for unlisted / public (typed by the creator)")
    again: bool = False


def _out(u: YoutubeUpload) -> dict:
    return {"id": u.id, "project_id": u.project_id, "render_id": u.render_id,
            "export_id": u.export_id, "job_id": u.job_id, "file": Path(u.path).name,
            "title": u.title, "privacy": u.privacy, "status": u.status,
            "bytes_sent": u.bytes_sent, "size_bytes": u.size_bytes, "video_id": u.video_id,
            "studio_url": f"https://studio.youtube.com/video/{u.video_id}/edit"
            if u.video_id else None,
            "watch_url": f"https://youtube.com/shorts/{u.video_id}" if u.video_id else None,
            "channel_title": u.channel_title, "warnings": u.warnings, "error": u.error,
            "resumable": bool(u.session_uri), "created_at": as_utc(u.created_at),
            "finished_at": as_utc(u.finished_at)}


@router.post("/renders/{render_id}/youtube", status_code=201)
def upload(render_id: str, body: UploadIn, s: Session = Depends(get_session)) -> dict:
    """Queue an upload the creator confirmed. Private unless they chose and re-typed otherwise."""
    if not body.confirm:
        raise HTTPException(422, "confirm the upload first")
    if body.privacy != "private" and body.confirm_visibility != body.privacy:
        raise HTTPException(422, f"type “{body.privacy}” to confirm that this video will be "
                            f"{body.privacy} on your channel")
    bad = yt.check_metadata(body.title, body.description, body.tags, body.privacy)
    if bad:
        raise HTTPException(422, "; ".join(bad))
    st = yt.status()
    if not st["connected"]:
        raise HTTPException(409, "connect your YouTube channel first")
    r = s.get(Render, render_id)
    if r is None or r.status != "succeeded":
        raise HTTPException(409, "only a finished render can be uploaded")
    if body.export_id:
        e = s.get(Export, body.export_id)
        if e is None or e.render_id != r.id or e.status != "succeeded" or not e.path:
            raise HTTPException(409, "that export isn't a finished export of this render")
        path = Path(e.path)
    else:
        path = services.storage_abs(r.output_path)
    if path is None or not path.is_file():
        raise HTTPException(409, "the file to upload is gone (render or export again)")
    dup = s.exec(select(YoutubeUpload).where(YoutubeUpload.path == str(path),
                                             col(YoutubeUpload.status).in_(
                                                 ["queued", "uploading", "succeeded"]))).first()
    if dup and not body.again:
        raise HTTPException(409, "this file was already uploaded (or is uploading): "
                            "send again only if you mean a second copy")
    q = _quota(s)
    need = yt.quota_needed(body.cover_ms is not None)
    if q["used"] + need > q["limit"]:
        raise HTTPException(429, f"this would use {need} of the {q['limit'] - q['used']} YouTube "
                            f"quota units left today (resets at midnight Pacific)")
    u = YoutubeUpload(project_id=r.project_id, render_id=r.id, export_id=body.export_id,
                      path=str(path), title=body.title.strip(), description=body.description,
                      tags=[t.strip() for t in body.tags if t.strip()], privacy=body.privacy,
                      cover_ms=body.cover_ms, quota_day=q["day"], quota_units=need,
                      channel_title=(st.get("channel") or {}).get("title"))
    s.add(u)
    s.flush()
    job = queue.enqueue(s, JobType.youtube_upload, {"upload_id": u.id}, r.project_id)
    u.job_id = job.id
    s.add(u)
    s.commit()
    return _out(u)


@router.get("/projects/{project_id}/youtube/uploads")
def uploads(project_id: str, s: Session = Depends(get_session)) -> list[dict]:
    services.get_project(s, project_id)
    rows = s.exec(select(YoutubeUpload).where(YoutubeUpload.project_id == project_id)
                  .order_by(col(YoutubeUpload.created_at).desc())).all()
    return [_out(u) for u in rows]


def _upload(s: Session, upload_id: str) -> YoutubeUpload:
    u = s.get(YoutubeUpload, upload_id)
    if u is None:
        raise HTTPException(404, "upload not found")
    return u


@router.post("/youtube/uploads/{upload_id}/retry")
def retry(upload_id: str, s: Session = Depends(get_session)) -> dict:
    """Try a failed upload again: it resumes where YouTube stopped while the session lives."""
    u = _upload(s, upload_id)
    if u.status != "failed":
        raise HTTPException(409, f"this upload is {u.status}")
    if "expired" in u.error:
        u.session_uri = None
    if not u.session_uri:
        q = _quota(s)
        need = yt.quota_needed(u.cover_ms is not None)
        if q["used"] + need > q["limit"]:
            raise HTTPException(429, "not enough YouTube quota left today")
        u.quota_day, u.quota_units = q["day"], u.quota_units + need
    u.status, u.error = "queued", ""
    job = queue.enqueue(s, JobType.youtube_upload, {"upload_id": u.id}, u.project_id)
    u.job_id = job.id
    s.add(u)
    s.commit()
    return _out(u)


@router.post("/youtube/uploads/{upload_id}/cancel")
def cancel(upload_id: str, s: Session = Depends(get_session)) -> dict:
    u = _upload(s, upload_id)
    if u.status != "queued":
        raise HTTPException(409, "only an upload that hasn't started can be cancelled")
    u.status, u.quota_units = "cancelled", 0
    s.add(u)
    s.commit()
    return _out(u)


# ---------- I2: analytics of the creator's own uploads ----------


@router.post("/youtube/analytics/connect")
def connect_analytics() -> dict:
    """Ask Google for read-only analytics access too (a separate consent)."""
    from studio import analytics

    try:
        return {"auth_url": yt.start_auth(get_settings().youtube_redirect_base,
                                          (analytics.ANALYTICS_SCOPE,))}
    except yt.YouTubeError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/youtube/analytics/refresh")
def refresh_analytics(s: Session = Depends(get_session)) -> dict:
    """Fetch the numbers of every Short this app uploaded (on request only)."""
    from studio import analytics
    from studio.db.models import VideoStats

    if not yt.status()["connected"]:
        raise HTTPException(409, "connect your YouTube channel first")
    ups = s.exec(select(YoutubeUpload).where(YoutubeUpload.status == "succeeded")).all()
    ups = [u for u in ups if u.video_id]
    if not ups:
        return {"fetched": 0, "retention": analytics.has_analytics_scope()}
    try:
        stats = analytics.fetch_stats([u.video_id for u in ups])
        n = 0
        for u in ups:
            st = stats.get(u.video_id)
            if st is None:
                continue
            ret = analytics.fetch_retention(u.video_id, (u.finished_at or u.created_at).date())
            s.add(VideoStats(upload_id=u.id, video_id=u.video_id, views=st["views"],
                             likes=st["likes"], comments=st["comments"],
                             avg_view_pct=(ret or {}).get("avg_view_pct"),
                             avg_view_s=(ret or {}).get("avg_view_s"),
                             curve=(ret or {}).get("curve") or []))
            n += 1
    except yt.NotConnected as e:
        raise HTTPException(409, str(e)) from e
    except yt.YouTubeError as e:
        raise HTTPException(502, str(e)) from e
    s.commit()
    return {"fetched": n, "retention": analytics.has_analytics_scope()}


@router.get("/analytics")
def analytics_report(s: Session = Depends(get_session)) -> dict:
    """Each uploaded Short's latest numbers next to how it was edited, and descriptive
    patterns (never causes)."""
    from studio import analytics
    from studio.db.models import FeedbackEvent, Project, VideoStats

    finals = {e.data.get("render_id"): e.data for e in s.exec(
        select(FeedbackEvent).where(FeedbackEvent.kind == "final")).all()}
    latest: dict[str, VideoStats] = {}
    for v in s.exec(select(VideoStats).order_by(col(VideoStats.fetched_at))).all():
        latest[v.upload_id] = v
    titles = {p.id: p.title for p in s.exec(select(Project)).all()}
    shorts = []
    for u in s.exec(select(YoutubeUpload).where(YoutubeUpload.status == "succeeded")
                    .order_by(col(YoutubeUpload.created_at).desc())).all():
        v = latest.get(u.id)
        f = finals.get(u.render_id) or {}
        from studio.preferences import duration_bucket

        feats = {"hook_style": f.get("hooks"), "layout": f.get("layout"),
                 "caption_preset": f.get("caption_preset"), "transition": f.get("transition"),
                 "pacing": f.get("pacing"), "variant": f.get("variant") or "as edited",
                 "duration": duration_bucket(f["duration_ms"]) if f.get("duration_ms")
                 else None}
        shorts.append({"upload_id": u.id, "title": u.title, "project": titles.get(u.project_id),
                       "video_id": u.video_id, "privacy": u.privacy,
                       "uploaded": as_utc(u.finished_at or u.created_at),
                       "views": v.views if v else None, "likes": v.likes if v else None,
                       "comments": v.comments if v else None,
                       "avg_view_pct": v.avg_view_pct if v else None,
                       "avg_view_s": v.avg_view_s if v else None,
                       "curve": v.curve if v else [],
                       "fetched_at": as_utc(v.fetched_at) if v else None,
                       "features": {k: x for k, x in feats.items() if x}})
    return {"shorts": shorts, "retention": analytics.has_analytics_scope(),
            "patterns": analytics.patterns(shorts, "views")
            + analytics.patterns(shorts, "avg_view_pct")}

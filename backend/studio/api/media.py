"""Media: register a local file (reference mode), streamed upload (copy mode), metadata,
audio labels, proxy/contact-sheet serving (Range-capable), clip extracts."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from studio import services
from studio.api.fs import ensure_under_roots
from studio.api.schemas import AudioLabelIn, ExtractIn, JobOut, LocalMediaIn, MediaOut
from studio.config import get_settings
from studio.db.models import AudioStream, JobType, MediaAsset
from studio.db.session import get_session
from studio.storage import ProjectPaths, ensure_free_space
from studio.worker import queue

router = APIRouter(tags=["media"])

VIDEO_EXTS = {".mkv", ".mp4", ".mov", ".webm", ".avi", ".m4v", ".ts", ".flv"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"}


def _exts(kind: str) -> set[str]:
    return VIDEO_EXTS if kind == "video" else AUDIO_EXTS


class _Created(MediaOut):
    job: JobOut


def _out(s: Session, a: MediaAsset, probe: bool = False) -> MediaOut:
    return MediaOut.of(a, services.audio_streams(s, a.id), with_probe=probe)


@router.post("/projects/{project_id}/media/local", response_model=_Created, status_code=201)
def add_local(project_id: str, body: LocalMediaIn, s: Session = Depends(get_session)):
    """Reference a file already on disk (e.g. the mounted Windows partition / CLIPS_DIR)."""
    path = ensure_under_roots(body.path)
    if not path.is_file():
        raise HTTPException(400, f"not a file: {path}")
    if path.suffix.lower() not in _exts(body.kind):
        raise HTTPException(400, f"unsupported {body.kind} file type {path.suffix}")
    asset, job = services.add_local_media(
        s, project_id, path, "copy" if body.copy_into_storage else "reference", kind=body.kind)
    return _Created(**_out(s, asset).model_dump(), job=JobOut.of(job))


@router.post("/projects/{project_id}/media/upload", response_model=_Created, status_code=201)
async def upload(
    project_id: str, request: Request, filename: str = Query(..., min_length=1),
    kind: str = Query("video", pattern="^(video|music|speaker)$"),
    s: Session = Depends(get_session),
):
    """Raw-body streaming upload (`Content-Type: application/octet-stream`).

    Streams straight to storage/source/ in chunks; never buffered in memory or /tmp.
    """
    services.get_project(s, project_id)
    suffix = Path(filename).suffix.lower()
    if suffix not in _exts(kind):
        raise HTTPException(400, f"unsupported {kind} file type {suffix or '(none)'}")
    length = int(request.headers.get("content-length") or 0)
    if length > get_settings().max_upload_bytes:
        raise HTTPException(413, "file too large (STUDIO_MAX_UPLOAD_BYTES)")
    paths = ProjectPaths.for_project(project_id).ensure()
    ensure_free_space(paths.root, needed_bytes=length * 2)  # upload + proxy headroom

    asset = MediaAsset(project_id=project_id, original_filename=Path(filename).name,
                       source_mode="copy", kind=kind)
    dst = paths.source(asset.id, suffix)
    tmp = dst.with_suffix(dst.suffix + ".part")
    written = 0
    try:
        with open(tmp, "wb") as f:
            async for chunk in request.stream():
                written += len(chunk)
                if written > get_settings().max_upload_bytes:
                    raise HTTPException(413, "file too large")
                f.write(chunk)
        if written == 0:
            raise HTTPException(400, "empty upload")
        tmp.replace(dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    asset.source_path = services.storage_rel(dst)
    s.add(asset)
    s.commit()
    job = services.queue_ingest(s, asset)
    return _Created(**_out(s, asset).model_dump(), job=JobOut.of(job))


@router.get("/media/{asset_id}", response_model=MediaOut)
def get_media(asset_id: str, probe: bool = False, s: Session = Depends(get_session)):
    a = services.get_asset(s, asset_id)
    services.refresh_source_status(s, a)
    return _out(s, a, probe)


@router.patch("/media/{asset_id}/audio/{stream_id}", response_model=MediaOut)
def label_audio(asset_id: str, stream_id: str, body: AudioLabelIn,
                s: Session = Depends(get_session)):
    a = services.get_asset(s, asset_id)
    st = s.get(AudioStream, stream_id)
    if st is None or st.asset_id != asset_id:
        raise HTTPException(404, "audio stream not found")
    st.label = body.label
    s.add(st)
    s.commit()
    return _out(s, a)


@router.post("/media/{asset_id}/reingest", response_model=JobOut, status_code=201)
def reingest(asset_id: str, s: Session = Depends(get_session)):
    return JobOut.of(services.queue_ingest(s, services.get_asset(s, asset_id)))


@router.post("/media/{asset_id}/extract", response_model=JobOut, status_code=201)
def extract(asset_id: str, body: ExtractIn, s: Session = Depends(get_session)):
    a = services.get_asset(s, asset_id)
    if body.out_ms <= body.in_ms:
        raise HTTPException(422, "out_ms must be greater than in_ms")
    job = queue.enqueue(s, JobType.extract, {"asset_id": a.id, "in_ms": body.in_ms,
                                             "out_ms": body.out_ms}, a.project_id)
    return JobOut.of(job)


class CleanupScanIn(BaseModel):
    in_ms: int | None = Field(None, ge=0)
    out_ms: int | None = Field(None, ge=0)


@router.post("/media/{asset_id}/cleanup-scan", response_model=JobOut, status_code=201)
def cleanup_scan(asset_id: str, body: CleanupScanIn | None = None,
                 s: Session = Depends(get_session)):
    """Look for a control bar / black borders to remove (a suggestion, nothing is changed)."""
    a = services.get_asset(s, asset_id)
    if a.kind != "video":
        raise HTTPException(422, "only recordings can be scanned")
    b = body or CleanupScanIn()
    job = queue.enqueue(s, JobType.cleanup_scan,
                        {"media_id": a.id, "in_ms": b.in_ms, "out_ms": b.out_ms}, a.project_id)
    return JobOut.of(job)


class HighlightsIn(BaseModel):
    killfeed_region: list[float] | None = Field(
        None, min_length=4, max_length=4, description="x, y, w, h of the source frame (fractions)")


@router.post("/media/{asset_id}/highlights", response_model=JobOut, status_code=201)
def find_highlights(asset_id: str, body: HighlightsIn, s: Session = Depends(get_session)):
    """Rank likely moments in a recording (comms spikes, killfeed changes, laughter)."""
    a = services.get_asset(s, asset_id)
    if a.kind != "video" or a.status != "ready":
        raise HTTPException(409, "the recording must be ingested first")
    r = body.killfeed_region
    if r and (any(v < 0 for v in r) or r[0] + r[2] > 1 or r[1] + r[3] > 1 or min(r[2:]) <= 0):
        raise HTTPException(422, "killfeed_region must lie inside the frame")
    job = queue.enqueue(s, JobType.highlights, {"media_id": a.id, "killfeed_region": r},
                        a.project_id)
    return JobOut.of(job)


def _file(rel: str | None, media_type: str) -> FileResponse:
    p = services.storage_abs(rel)
    if p is None or not p.is_file():
        raise HTTPException(404, "file not ready")
    return FileResponse(p, media_type=media_type)


@router.get("/media/{asset_id}/proxy")
def proxy(asset_id: str, s: Session = Depends(get_session)) -> FileResponse:
    return _file(services.get_asset(s, asset_id).proxy_path, "video/mp4")


@router.get("/media/{asset_id}/contact-sheet")
def contact_sheet(asset_id: str, s: Session = Depends(get_session)) -> FileResponse:
    return _file(services.get_asset(s, asset_id).contact_sheet_path, "image/jpeg")


@router.get("/media/{asset_id}/audio/{stream_index}")
def preview_audio(asset_id: str, stream_index: int, s: Session = Depends(get_session)):
    """Per-stream preview audio (AAC) made at ingest, for mixing tracks in the browser."""
    a = services.get_asset(s, asset_id)
    p = ProjectPaths.for_project(a.project_id).preview_audio(a.id, stream_index)
    if not p.is_file():
        raise HTTPException(404, "no preview audio for this stream (re-ingest the clip)")
    return FileResponse(p, media_type="audio/mp4")


AUDIO_MIME = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac",
              ".flac": "audio/flac", ".ogg": "audio/ogg", ".opus": "audio/ogg"}


@router.get("/media/{asset_id}/file")
def asset_file(asset_id: str, s: Session = Depends(get_session)):
    """Serve audio assets (narration, music). Videos are served via their proxy only."""
    a = services.get_asset(s, asset_id)
    if a.kind == "video":
        raise HTTPException(400, "use the proxy for video assets")
    p = services.source_abs_path(a)
    if not p.is_file():
        raise HTTPException(404, "file missing")
    return FileResponse(p, media_type=AUDIO_MIME.get(p.suffix.lower(), "application/octet-stream"))

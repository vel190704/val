"""Use-cases shared by the API and the CLI. Keep FastAPI out of here."""

from __future__ import annotations

from pathlib import Path

from sqlmodel import Session, select

from studio.config import get_settings
from studio.db.models import (
    AssetStatus,
    AudioStream,
    Job,
    JobType,
    MediaAsset,
    Project,
    guess_audio_label,
    utcnow,
)
from studio.media.ingest import IngestResult
from studio.media.source_ref import SourceFingerprint, SourceStatus, check_source
from studio.worker.queue import enqueue


class NotFound(LookupError):
    pass


def storage_rel(path: str | Path) -> str:
    """Absolute path inside storage -> storage-relative string."""
    return str(Path(path).resolve().relative_to(get_settings().storage_dir.resolve()))


def storage_abs(rel: str | None) -> Path | None:
    return None if rel is None else get_settings().storage_dir / rel


def create_project(s: Session, title: str) -> Project:
    p = Project(title=title)
    s.add(p)
    s.commit()
    s.refresh(p)
    return p


def get_project(s: Session, project_id: str) -> Project:
    p = s.get(Project, project_id)
    if p is None:
        raise NotFound(f"project {project_id}")
    return p


def get_asset(s: Session, asset_id: str) -> MediaAsset:
    a = s.get(MediaAsset, asset_id)
    if a is None:
        raise NotFound(f"media {asset_id}")
    return a


def add_local_media(
    s: Session, project_id: str, path: str | Path, mode: str = "reference", kind: str = "video"
) -> tuple[MediaAsset, Job]:
    """Register an on-disk original (e.g. on the NTFS partition) and queue its ingest.
    mode="copy" copies it into storage during ingest."""
    get_project(s, project_id)
    p = Path(path).expanduser().resolve(strict=True)
    if not p.is_file():
        raise ValueError(f"not a file: {p}")
    asset = MediaAsset(project_id=project_id, original_filename=p.name,
                       source_mode=mode, source_path=str(p), kind=kind)
    s.add(asset)
    s.commit()
    job = enqueue(s, JobType.ingest, {"asset_id": asset.id}, project_id)
    return asset, job


def queue_ingest(s: Session, asset: MediaAsset) -> Job:
    return enqueue(s, JobType.ingest, {"asset_id": asset.id}, asset.project_id)


def source_fingerprint(asset: MediaAsset) -> SourceFingerprint | None:
    if asset.source_partial_hash is None or asset.source_path is None:
        return None
    path = asset.source_path
    if asset.source_mode == "copy":
        path = str(storage_abs(path))
    return SourceFingerprint(path=path, size_bytes=asset.source_size_bytes or 0,
                             mtime_ns=asset.source_mtime_ns or 0,
                             partial_hash=asset.source_partial_hash)


def source_abs_path(asset: MediaAsset) -> Path:
    if asset.source_path is None:
        raise ValueError(f"asset {asset.id} has no source path")
    p = Path(asset.source_path)
    # absolute: a referenced original, or a copy-mode original not yet copied into storage
    return p if p.is_absolute() else storage_abs(asset.source_path)


def refresh_source_status(s: Session, asset: MediaAsset) -> str:
    """Cheap stat-only check, persisted. Used when listing/opening media."""
    ref = source_fingerprint(asset)
    if ref is None:
        return asset.source_status
    status = check_source(ref).value
    if status != asset.source_status:
        asset.source_status = status
    asset.source_checked_at = utcnow()
    s.add(asset)
    s.commit()
    return status


def apply_ingest_result(s: Session, asset: MediaAsset, res: IngestResult) -> MediaAsset:
    v = res.probe.video
    asset.source_mode = res.source_mode
    asset.source_path = res.source_path if res.source_mode == "reference" else storage_rel(
        res.source_path)
    asset.source_size_bytes = res.source.size_bytes
    asset.source_mtime_ns = res.source.mtime_ns
    asset.source_partial_hash = res.source.partial_hash
    asset.source_status = SourceStatus.ok.value
    asset.source_checked_at = utcnow()
    asset.proxy_path = storage_rel(res.proxy_path)
    asset.contact_sheet_path = storage_rel(res.contact_sheet_path)
    asset.duration_ms = res.probe.duration_ms
    if v:
        asset.width, asset.height, asset.fps = v.width, v.height, v.fps
        asset.cfr_fps, asset.is_vfr = v.cfr_fps, v.is_vfr
    asset.probe = res.probe.model_dump(mode="json")
    asset.status = AssetStatus.ready
    asset.error = None
    asset.updated_at = utcnow()
    s.add(asset)

    existing = {a.stream_index: a for a in s.exec(
        select(AudioStream).where(AudioStream.asset_id == asset.id)).all()}
    for a in res.probe.audio:
        row = existing.get(a.index) or AudioStream(
            asset_id=asset.id, stream_index=a.index, audio_index=a.audio_index,
            codec=a.codec, channels=a.channels, sample_rate=a.sample_rate,
            label=guess_audio_label(a.title))
        row.title, row.language = a.title, a.language
        s.add(row)
    s.commit()
    s.refresh(asset)
    return asset


def apply_audio_ingest(s: Session, asset: MediaAsset, res) -> MediaAsset:  # noqa: ANN001
    """Music/narration assets: fingerprint + duration, no proxy."""
    asset.source_mode = res.source_mode
    asset.source_path = res.source_path if res.source_mode == "reference" else storage_rel(
        res.source_path)
    asset.source_size_bytes = res.source.size_bytes
    asset.source_mtime_ns = res.source.mtime_ns
    asset.source_partial_hash = res.source.partial_hash
    asset.source_status = SourceStatus.ok.value
    asset.duration_ms = res.probe.duration_ms
    asset.probe = res.probe.model_dump(mode="json")
    asset.status = AssetStatus.ready
    asset.error = None
    asset.updated_at = utcnow()
    s.add(asset)
    s.commit()
    s.refresh(asset)
    return asset


def audio_streams(s: Session, asset_id: str) -> list[AudioStream]:
    return list(s.exec(select(AudioStream).where(AudioStream.asset_id == asset_id)
                       .order_by(AudioStream.stream_index)).all())


def queue_render(s: Session, project_id: str, variant_id: str | None = None,
                 batch_id: str | None = None):  # noqa: ANN201
    """Create a Render row + its job. `variant_id` must name a hook variant of the project."""
    from studio import compose
    from studio.db.models import JobType, Render

    c = compose.get_composition(get_project(s, project_id))
    if c is None:
        raise ValueError("pick a clip first (no composition yet)")
    name = None
    if variant_id is not None:
        v = next((x for x in c.variants if x.id == variant_id), None)
        if v is None:
            raise ValueError(f"no variant {variant_id!r} in this project")
        name = v.name
    r = Render(project_id=project_id, variant_id=variant_id, variant_name=name, batch_id=batch_id)
    s.add(r)
    s.commit()
    job = enqueue(s, JobType.render, {"render_id": r.id}, project_id)
    r.job_id = job.id
    s.add(r)
    s.commit()
    return r, job

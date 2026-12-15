"""API request/response models (kept separate from DB tables so the wire format is explicit)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from studio.db.models import AUDIO_LABEL_RE, AudioStream, Job, MediaAsset, Project, Render
from studio.db.session import as_utc


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ProjectOut(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    has_composition: bool
    origin: str | None = None  # None = made by hand | watch (draft) | merged (J2)

    @classmethod
    def of(cls, p: Project) -> ProjectOut:
        return cls(id=p.id, title=p.title, created_at=as_utc(p.created_at),
                   updated_at=as_utc(p.updated_at), has_composition=p.composition is not None,
                   origin=p.origin)


class AudioStreamOut(BaseModel):
    id: str
    stream_index: int
    audio_index: int
    codec: str
    channels: int
    sample_rate: int
    title: str | None
    language: str | None
    label: str | None

    @classmethod
    def of(cls, a: AudioStream) -> AudioStreamOut:
        return cls.model_validate(a, from_attributes=True)


class AudioLabelIn(BaseModel):
    label: str | None

    @field_validator("label")
    @classmethod
    def _check(cls, v: str | None) -> str | None:
        if v is not None and not AUDIO_LABEL_RE.match(v):
            raise ValueError("label must be game|my_mic|voice_chat|music|ignore|player:<id>")
        return v


class MediaOut(BaseModel):
    id: str
    project_id: str
    kind: str
    status: str
    error: str | None
    original_filename: str
    source_mode: str
    source_path: str | None
    source_status: str
    duration_ms: int | None
    width: int | None
    height: int | None
    fps: float | None
    cfr_fps: int | None
    is_vfr: bool | None
    proxy_url: str | None
    contact_sheet_url: str | None
    audio_streams: list[AudioStreamOut]
    probe: dict | None = None
    meta: dict | None = None
    created_at: datetime

    @classmethod
    def of(cls, a: MediaAsset, streams: list[AudioStream], with_probe: bool = False) -> MediaOut:
        return cls(
            id=a.id, project_id=a.project_id, kind=a.kind, status=a.status, error=a.error,
            original_filename=a.original_filename, source_mode=a.source_mode,
            source_path=a.source_path, source_status=a.source_status,
            duration_ms=a.duration_ms, width=a.width, height=a.height, fps=a.fps,
            cfr_fps=a.cfr_fps, is_vfr=a.is_vfr,
            proxy_url=f"/api/media/{a.id}/proxy" if a.proxy_path else None,
            contact_sheet_url=f"/api/media/{a.id}/contact-sheet" if a.contact_sheet_path else None,
            audio_streams=[AudioStreamOut.of(s) for s in streams],
            probe=a.probe if with_probe else None,
            meta=a.meta,
            created_at=as_utc(a.created_at),
        )


class LocalMediaIn(BaseModel):
    path: str
    copy_into_storage: bool = False
    kind: Literal["video", "music", "speaker"] = "video"


class ExtractIn(BaseModel):
    in_ms: int = Field(ge=0)
    out_ms: int = Field(gt=0)


class JobOut(BaseModel):
    id: str
    type: str
    status: str
    project_id: str | None
    payload: dict
    result: dict | None
    progress: float
    stage: str | None
    error: str | None
    attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    priority: int = 0
    cancel_requested: bool = False

    @classmethod
    def of(cls, j: Job) -> JobOut:
        return cls(
            id=j.id, type=j.type, status=j.status, project_id=j.project_id, payload=j.payload,
            result=j.result, progress=j.progress, stage=j.stage, error=j.error,
            attempts=j.attempts, created_at=as_utc(j.created_at), priority=j.priority or 0,
            cancel_requested=bool(j.cancel_requested),
            started_at=as_utc(j.started_at), finished_at=as_utc(j.finished_at),
        )


class RenderOut(BaseModel):
    id: str
    project_id: str
    job_id: str | None
    status: str
    variant_id: str | None = None
    variant_name: str | None = None
    batch_id: str | None = None
    output_url: str | None
    report: dict | None
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def of(cls, r: Render) -> RenderOut:
        return cls(
            id=r.id, project_id=r.project_id, job_id=r.job_id, status=r.status,
            variant_id=r.variant_id, variant_name=r.variant_name, batch_id=r.batch_id,
            output_url=f"/api/renders/{r.id}/file" if r.output_path else None,
            report=r.report, created_at=as_utc(r.created_at), finished_at=as_utc(r.finished_at),
        )


class FsEntry(BaseModel):
    name: str
    path: str
    is_dir: bool
    size_bytes: int | None = None


class FsListing(BaseModel):
    path: str | None  # None = list of roots
    parent: str | None
    entries: list[FsEntry]

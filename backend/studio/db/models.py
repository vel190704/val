"""SQLModel tables. Portable to Postgres: UUID-string PKs, JSON columns via SQLAlchemy JSON,
BigInteger for ns timestamps, no SQLite-only SQL outside db/session.py.

Path convention: files we own (proxy, sheet, extracts, renders, copied sources) are stored
RELATIVE to settings.storage_dir; referenced originals (D-008) are stored ABSOLUTE.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, BigInteger, Column, DateTime, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid.uuid4())


def _ts(**kw: Any) -> Any:
    return Field(default_factory=utcnow, sa_type=DateTime(timezone=True), **kw)


def _ts_opt(**kw: Any) -> Any:
    return Field(default=None, sa_type=DateTime(timezone=True), **kw)


class AssetStatus(StrEnum):
    pending = "pending"  # row created, upload/ingest not done
    ingesting = "ingesting"
    ready = "ready"
    error = "error"


class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


class JobType(StrEnum):
    ingest = "ingest"
    extract = "extract"
    transcribe = "transcribe"
    tts = "tts"
    render = "render"
    sync = "sync"
    chat_ocr = "chat_ocr"
    scoreboard_ocr = "scoreboard_ocr"
    highlights = "highlights"
    assist = "assist"
    cleanup_scan = "cleanup_scan"
    analyse = "analyse"
    export = "export"
    youtube_upload = "youtube_upload"


# game | my_mic | voice_chat | music | ignore | player:<id>
AUDIO_LABEL_RE = re.compile(r"^(game|my_mic|voice_chat|music|ignore|player:[A-Za-z0-9_-]{1,64})$")
_TITLE_TO_LABEL = {
    "game": "game", "game audio": "game", "desktop audio": "game",
    "mic": "my_mic", "my mic": "my_mic", "my_mic": "my_mic", "microphone": "my_mic",
    "mic/aux": "my_mic", "voice": "voice_chat", "voice chat": "voice_chat",
    "voice_chat": "voice_chat", "comms": "voice_chat", "discord": "voice_chat",
    # a music track in the recording stays out of the Short (copyright; music comes from the
    # library instead), so the label matters (E1)
    "music": "music", "bgm": "music", "spotify": "music",
}


def guess_audio_label(title: str | None) -> str | None:
    """Pre-fill a label from an OBS track title; the creator confirms/edits it in the UI."""
    return _TITLE_TO_LABEL.get((title or "").strip().lower())


class Project(SQLModel, table=True):
    __tablename__ = "projects"
    id: str = Field(default_factory=new_id, primary_key=True)
    title: str
    composition: dict | None = Field(default=None, sa_column=Column(JSON))  # project.json
    # J1/J2: None = made by hand | watch = a draft made from a watched folder | merged = a
    # watched draft whose recordings were moved into another project (kept, hidden from lists)
    origin: str | None = None
    created_at: datetime = _ts()
    updated_at: datetime = _ts()


class CompositionVersion(SQLModel, table=True):
    """A saved state of a project's project.json (phase D, studio/versions.py): automatic every
    few minutes while editing and before big changes (AI edit, preset, restore), or named."""

    __tablename__ = "composition_versions"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    label: str = ""
    auto: bool = False
    composition: dict = Field(sa_column=Column(JSON))
    created_at: datetime = _ts()


class AssistSession(SQLModel, table=True):
    """G4: one conversation with the assistant about a project (studio/conversation.py). The
    version taken before its first accepted change is what "undo this session" restores."""

    __tablename__ = "assist_sessions"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    version_id: str | None = None
    undone: bool = False
    created_at: datetime = _ts()


class AssistTurn(SQLModel, table=True):
    """One brief → proposal → decision in an assistant session. status: pending | proposed |
    failed | accepted | partial | rejected | superseded (a new brief came first) | undone."""

    __tablename__ = "assist_turns"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    session_id: str = Field(foreign_key="assist_sessions.id", index=True)
    n: int = 1
    brief: str = ""
    status: str = "pending"
    job_id: str | None = None
    summary: str = ""
    patch: list = Field(default_factory=list, sa_column=Column(JSON))
    changes: list = Field(default_factory=list, sa_column=Column(JSON))
    uncertain: list = Field(default_factory=list, sa_column=Column(JSON))
    kept: list | None = Field(default=None, sa_column=Column(JSON))
    base_hash: str = ""
    error: str = ""
    created_at: datetime = _ts()


class Preset(SQLModel, table=True):
    """A named editing style (phase D, studio/presets.py): parts of a project.json (layout,
    caption style, meme style, audio mix, …) to apply to other Shorts."""

    __tablename__ = "presets"
    id: str = Field(default_factory=new_id, primary_key=True)
    name: str
    data: dict = Field(sa_column=Column(JSON))  # part name -> captured value
    created_at: datetime = _ts()


class MediaAsset(SQLModel, table=True):
    __tablename__ = "media_assets"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    kind: str = "video"  # video | music | narration (M2: sfx, meme, logo; M3: speaker audio)
    status: AssetStatus = AssetStatus.pending
    error: str | None = None
    original_filename: str

    source_mode: str = "reference"  # reference | copy
    source_path: str | None = None  # absolute (reference) or storage-relative (copy)
    source_size_bytes: int | None = Field(default=None, sa_type=BigInteger)
    source_mtime_ns: int | None = Field(default=None, sa_type=BigInteger)
    source_partial_hash: str | None = None
    source_status: str = "ok"  # ok | missing | changed
    source_checked_at: datetime | None = _ts_opt()

    proxy_path: str | None = None  # storage-relative
    contact_sheet_path: str | None = None  # storage-relative

    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    cfr_fps: int | None = None
    is_vfr: bool | None = None
    probe: dict | None = Field(default=None, sa_column=Column(JSON))
    meta: dict | None = Field(default=None, sa_column=Column(JSON))  # e.g. TTS text/voice/rate

    created_at: datetime = _ts()
    updated_at: datetime = _ts()


class AudioStream(SQLModel, table=True):
    __tablename__ = "audio_streams"
    __table_args__ = (UniqueConstraint("asset_id", "stream_index"),)
    id: str = Field(default_factory=new_id, primary_key=True)
    asset_id: str = Field(foreign_key="media_assets.id", index=True)
    stream_index: int  # absolute index in the container (-map 0:<i>)
    audio_index: int  # n-th audio stream (-map 0:a:<n>)
    codec: str
    channels: int
    sample_rate: int
    title: str | None = None
    language: str | None = None
    label: str | None = None  # see AUDIO_LABEL_RE; None = not labelled yet


class Job(SQLModel, table=True):
    __tablename__ = "jobs"
    id: str = Field(default_factory=new_id, primary_key=True)
    type: JobType = Field(index=True)
    status: JobStatus = Field(default=JobStatus.queued, index=True)
    project_id: str | None = Field(default=None, foreign_key="projects.id", index=True)
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    result: dict | None = Field(default=None, sa_column=Column(JSON))
    progress: float = 0.0
    stage: str | None = None
    error: str | None = None
    attempts: int = 0
    max_attempts: int = 1
    # J4: higher runs first (None = 0); pipeline jobs are below what the creator starts by hand
    priority: int | None = None
    cancel_requested: bool | None = None  # J4: a running job stops at its next progress report
    worker_id: str | None = None
    created_at: datetime = _ts(index=True)
    started_at: datetime | None = _ts_opt()
    heartbeat_at: datetime | None = _ts_opt()
    finished_at: datetime | None = _ts_opt()


class Render(SQLModel, table=True):
    __tablename__ = "renders"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    job_id: str | None = Field(default=None, foreign_key="jobs.id")
    variant_id: str | None = None  # M6: hook variant rendered (None = as edited)
    variant_name: str | None = None
    batch_id: str | None = Field(default=None, index=True)
    status: JobStatus = JobStatus.queued
    output_path: str | None = None  # storage-relative
    report: dict | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = _ts()
    finished_at: datetime | None = _ts_opt()


class Export(SQLModel, table=True):
    """H1: a file made from a finished render (studio/export.py). `path` is absolute (the export
    folder may be outside storage); the file is the creator's and is never deleted silently."""

    __tablename__ = "exports"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    render_id: str = Field(foreign_key="renders.id", index=True)
    job_id: str | None = None
    preset: str = "custom"
    settings: dict = Field(default_factory=dict, sa_column=Column(JSON))
    cover_ms: int | None = None
    status: JobStatus = JobStatus.queued
    path: str | None = None
    size_bytes: int | None = None
    report: dict | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = _ts()
    finished_at: datetime | None = _ts_opt()


class YoutubeUpload(SQLModel, table=True):
    """H2: one upload the creator confirmed (studio/youtube.py). `session_uri` lets a failed or
    interrupted upload resume where YouTube says it stopped. Never created automatically."""

    __tablename__ = "youtube_uploads"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    render_id: str = Field(foreign_key="renders.id", index=True)
    export_id: str | None = None
    job_id: str | None = None
    path: str  # absolute: the master or the export uploaded
    title: str
    description: str = ""
    tags: list = Field(default_factory=list, sa_column=Column(JSON))
    privacy: str = "private"
    cover_ms: int | None = None
    status: str = "queued"  # queued | uploading | succeeded | failed | cancelled
    session_uri: str | None = None
    bytes_sent: int = 0
    size_bytes: int = 0
    video_id: str | None = None
    channel_title: str | None = None
    warnings: list = Field(default_factory=list, sa_column=Column(JSON))
    error: str = ""
    quota_day: str = ""
    quota_units: int = 0
    created_at: datetime = _ts()
    finished_at: datetime | None = _ts_opt()


class FeedbackEvent(SQLModel, table=True):
    """I1: one thing the creator did with a suggestion (studio/preferences.py). Local only."""

    __tablename__ = "feedback_events"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str | None = Field(default=None, index=True)
    kind: str = Field(index=True)
    action: str
    data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = _ts()


class WatchedFile(SQLModel, table=True):
    """J1: a video file seen in a watched folder (studio/watch.py). Only stat'ed and partially
    hashed, never written. status: settling (still being written) | ready | imported |
    duplicate (same fingerprint as media already in the studio) | existing (was there before
    the folder was watched: listed, imported only on request) | ignored | error."""

    __tablename__ = "watched_files"
    id: str = Field(default_factory=new_id, primary_key=True)
    folder: str = Field(index=True)
    path: str = Field(index=True, unique=True)
    size_bytes: int = Field(default=0, sa_type=BigInteger)
    mtime_ns: int = Field(default=0, sa_type=BigInteger)
    stable_scans: int = 0  # consecutive scans with the same size + mtime
    partial_hash: str | None = None
    status: str = Field(default="settling", index=True)
    project_id: str | None = None
    asset_id: str | None = None
    duplicate_of: str | None = None  # media asset id
    note: str = ""
    first_seen_at: datetime = _ts()
    updated_at: datetime = _ts()


class PipelineRun(SQLModel, table=True):
    """J3: one run of the production pipeline over a project (studio/pipeline.py). `steps` is the
    ordered list of {name, mode, status, job_ids, summary, error, ...}; `status` = running |
    waiting (a step needs the creator) | done | failed | cancelled."""

    __tablename__ = "pipeline_runs"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    status: str = Field(default="running", index=True)
    trigger: str = "manual"  # manual | watch
    steps: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    draft_hash: str | None = None  # hash of the edit the pipeline itself made (untouched check)
    rev: int = 0  # compare-and-set counter (studio/pipeline.py::_save)
    created_at: datetime = _ts()
    updated_at: datetime = _ts()


class VideoStats(SQLModel, table=True):
    """I2: a snapshot of an uploaded Short's numbers, fetched when the creator asks."""

    __tablename__ = "video_stats"
    id: str = Field(default_factory=new_id, primary_key=True)
    upload_id: str = Field(foreign_key="youtube_uploads.id", index=True)
    video_id: str
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    avg_view_pct: float | None = None
    avg_view_s: float | None = None
    curve: list = Field(default_factory=list, sa_column=Column(JSON))
    fetched_at: datetime = _ts()


class LibraryItem(SQLModel, table=True):
    """Reusable asset shared by all projects: meme (image/video), sfx, music, logo.
    Always copied into storage/library/ (small files, must not disappear). Licence is required
    so every render can list credits."""

    __tablename__ = "library_items"
    id: str = Field(default_factory=new_id, primary_key=True)
    kind: str = Field(index=True)  # meme_image | meme_video | sfx | music | logo | agent_portrait
    name: str
    original_filename: str
    path: str  # storage-relative
    size_bytes: int = Field(default=0, sa_type=BigInteger)
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    has_audio: bool = False
    tags: str = ""  # comma-separated, lower-case
    licence: str  # e.g. "CC0", "CC BY 4.0", "own work", "YouTube Audio Library", "unknown"
    source_url: str | None = None
    attribution: str | None = None  # credit line if the licence needs one
    notes: str | None = None
    agent_id: str | None = None  # agent_portrait: which agent (e.g. "jett")
    # F5 (D-049): what a meme / sfx is for. emotions = comma-separated words from
    # studio.memes.EMOTIONS; None = not set (then the tags are read through synonyms)
    description: str | None = None
    emotions: str | None = None
    transparent: bool | None = None  # has an alpha channel (None = not checked)
    # music (phase C, studio/beats.py): None = not analysed yet; bpm 0 = no steady beat found
    bpm: float | None = None
    beat_offset_ms: int | None = None
    energy: float | None = None
    mood_auto: str | None = None  # calm | medium | hype (from energy)
    beats_sure: bool | None = None
    created_at: datetime = _ts()


class AppSetting(SQLModel, table=True):
    """Small global JSON settings (brand kit)."""

    __tablename__ = "app_settings"
    key: str = Field(primary_key=True)
    value: dict | None = Field(default=None, sa_column=Column(JSON))
    updated_at: datetime = _ts()


class Player(SQLModel, table=True):
    """A person you play with (or against), reusable across matches. Which agent they played
    belongs to a match roster (project.json), not here (rule 1)."""

    __tablename__ = "players"
    id: str = Field(default_factory=new_id, primary_key=True)
    username: str = Field(index=True)  # in-game name, e.g. JettMain#123
    is_friend: bool = True
    main_agent_id: str | None = None  # just a default for new rosters
    notes: str | None = None
    created_at: datetime = _ts()


class AnalysisRun(SQLModel, table=True):
    """One analysis of one recording (F1). Reused while the recording, the analyzer version and
    the parameters are the same (`cache_key`), so re-running costs nothing."""

    __tablename__ = "analysis_runs"
    id: str = Field(default_factory=new_id, primary_key=True)
    media_id: str = Field(foreign_key="media_assets.id", index=True)
    analyzer: str  # hud_text
    version: int
    cache_key: str = Field(index=True)  # fingerprint + analyzer + version + params
    params: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    stats: dict | None = Field(default=None, sa_column=Column(JSON))  # frames, OCR reads, seconds
    created_at: datetime = _ts()


class Observation(SQLModel, table=True):
    """Something seen in a recording, with its evidence (F1, rule 6). `basis`: observed (read off
    the screen) or interpreted (derived from readings). `verdict` is the creator's: none |
    confirmed | rejected | corrected (then `corrected` holds their value)."""

    __tablename__ = "observations"
    id: str = Field(default_factory=new_id, primary_key=True)
    run_id: str = Field(foreign_key="analysis_runs.id", index=True)
    media_id: str = Field(foreign_key="media_assets.id", index=True)
    t_ms: int = Field(index=True)  # recording time
    end_ms: int
    kind: str = Field(index=True)
    value: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    confidence: float
    basis: str = "observed"
    evidence: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    verdict: str = "none"
    corrected: dict | None = Field(default=None, sa_column=Column(JSON))
    updated_at: datetime = _ts()


class IncidentRow(SQLModel, table=True):
    """A candidate "what happened here" built from the observations of every POV (F2). Times are
    on the main recording. The evidence (raw OCR text included) is copied in, so an incident still
    shows what it was built from after a re-scan. `status` and `override` are the creator's:
    candidate | confirmed | rejected, and their corrected title / summary / clip."""

    __tablename__ = "incidents"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    key: str
    start_ms: int
    end_ms: int
    kind: str
    title: str
    confidence: float
    basis: str  # observed | inferred | uncertain
    facts: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    evidence: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    contradictions: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    summary: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    clip: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    status: str = "candidate"
    override: dict | None = Field(default=None, sa_column=Column(JSON))
    signature: str = ""
    built_at: datetime = _ts()


class MomentRow(SQLModel, table=True):
    """A moment that could make a Short (F3), on the main recording's clock. Two numbers kept
    apart: `event_confidence` (F2's, None when no gameplay is claimed) and
    `entertainment.score` with its breakdown. `status` / `override` (title, in/out) are the
    creator's; nothing here changes project.json until they use it."""

    __tablename__ = "moment_candidates"
    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    key: str
    start_ms: int
    end_ms: int
    title: str
    why: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    event_confidence: float | None = None
    event_basis: str | None = None
    entertainment: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    evidence: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    uncertain: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    clip: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    incident_ids: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    anchor: str = "event"
    status: str = "candidate"
    override: dict | None = Field(default=None, sa_column=Column(JSON))
    signature: str = ""
    built_at: datetime = _ts()

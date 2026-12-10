"""Composition use-cases for the app: DB-backed resolver, default project.json from a clip,
validation against the project's media, preview payload for the web <Player>."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError
from sqlmodel import Session

from studio import services
from studio.db.models import AssetStatus, MediaAsset, Project, utcnow
from studio.media.probe import ProbeResult
from studio.render.pipeline import ResolvedSource
from studio.schema import Composition
from studio.schema.project import Source
from studio.storage import ProjectPaths

SOURCE_ID = "src_main"
DEFAULT_CLIP_MS = 20000
STANDARD_OUT_FPS = (24, 25, 30, 50, 60)


class CompositionInvalid(ValueError):
    def __init__(self, errors: list[dict]):
        self.errors = errors
        super().__init__("; ".join(f"{'.'.join(map(str, e.get('loc', ())))}: {e.get('msg')}"
                                   for e in errors))


class DbResolver:
    """Resolves media_id/asset_id through the DB (checks ownership and readiness)."""

    def __init__(self, s: Session, project_id: str):
        self.s = s
        self.project_id = project_id
        self.work_root = ProjectPaths.for_project(project_id).ensure().root

    def _asset(self, asset_id: str) -> MediaAsset:
        a = services.get_asset(self.s, asset_id)
        if a.project_id != self.project_id:
            raise ValueError(f"media {asset_id} belongs to another project")
        if a.status != AssetStatus.ready:
            raise ValueError(f"media {a.original_filename} is not ready ({a.status})")
        return a

    def source(self, src: Source) -> ResolvedSource:
        if not src.media_id:
            raise ValueError(f"source {src.id}: media_id required in the app")
        a = self._asset(src.media_id)
        return ResolvedSource(path=services.source_abs_path(a),
                              info=ProbeResult.model_validate(a.probe), asset_id=a.id,
                              ref=services.source_fingerprint(a))

    def asset(self, asset_id: str | None, path: str | None) -> Path:
        if not asset_id:
            raise ValueError("asset_id required in the app")
        a = self._asset(asset_id)
        ref = services.source_fingerprint(a)
        if ref is not None:
            from studio.media.source_ref import require_source

            require_source(ref, rehash=False)
        return services.source_abs_path(a)


def default_composition(project: Project, media: MediaAsset, s: Session,
                        in_ms: int | None = None, out_ms: int | None = None) -> Composition:
    if media.kind != "video" or media.status != AssetStatus.ready or not media.duration_ms:
        raise ValueError("pick an ingested video first")
    streams = services.audio_streams(s, media.id)
    tracks, labels = [], []
    for st in streams:
        if st.label:
            labels.append({"index": st.stream_index, "label": st.label})
        if st.label in ("ignore", "music"):
            continue
        tracks.append({
            "id": f"a_{st.stream_index}", "kind": "source", "source_id": SOURCE_ID,
            "stream_index": st.stream_index, "label": st.label,
            "gain_db": -6.0 if st.label == "game" else 0.0,
            "mute": st.label is None,  # unlabelled: present but muted until the creator decides
        })
    fps = media.cfr_fps if media.cfr_fps in STANDARD_OUT_FPS else 30
    i = in_ms if in_ms is not None else 0
    o = out_ms if out_ms is not None else min(media.duration_ms, i + DEFAULT_CLIP_MS)
    comms = [t["id"] for t in tracks if (t["label"] or "").startswith(("voice_chat", "player:"))]
    return Composition.model_validate({
        "project": {"id": project.id, "title": project.title},
        "output": {"fps": fps},
        "sources": [{"id": SOURCE_ID, "media_id": media.id, "role": "my_pov",
                     "audio_tracks": labels}],
        "clip": {"source_id": SOURCE_ID, "in_ms": i, "out_ms": o},
        "audio": {"tracks": tracks},
        "captions": {"transcript_track_ids": comms},
    })


def validate_for_project(s: Session, project_id: str, doc: dict) -> Composition:
    try:
        c = Composition.model_validate(doc)
    except ValidationError as e:
        raise CompositionInvalid(json.loads(e.json(include_url=False, include_context=False))
                                 ) from e
    errs = []
    ids = [src.media_id for src in c.sources] + [t.asset_id for t in c.audio.tracks]
    if c.audio.music:
        ids.append(c.audio.music.asset_id)
    for mid in filter(None, ids):
        a = s.get(MediaAsset, mid)
        if a is None or a.project_id != project_id:
            errs.append({"loc": ["media", mid], "msg": "media not found in this project"})
    src = c.source(c.clip.source_id)
    a = s.get(MediaAsset, src.media_id) if src.media_id else None
    if a and a.duration_ms and c.clip.out_ms > a.duration_ms:
        errs.append({"loc": ["clip", "out_ms"],
                     "msg": f"beyond the source duration ({a.duration_ms} ms)"})
    if errs:
        raise CompositionInvalid(errs)
    if c.project.id != project_id:
        c = c.model_copy(update={"project": c.project.model_copy(update={"id": project_id})})
    return c


def save_composition(s: Session, project: Project, c: Composition) -> Project:
    project.composition = c.model_dump(mode="json")
    project.updated_at = utcnow()
    s.add(project)
    s.commit()
    s.refresh(project)
    return project


def get_composition(project: Project) -> Composition | None:
    return Composition.model_validate(project.composition) if project.composition else None


def preview_payload(s: Session, c: Composition) -> dict:
    """PreviewMedia for the web <Player> (see packages/composition/src/props.ts)."""
    src = c.source(c.clip.source_id)
    a = services.get_asset(s, src.media_id) if src.media_id else None
    if a is None or not a.proxy_path:
        return {"preview": None}
    audio = []
    for t in c.audio.tracks:
        if t.mute:
            continue
        vol = round(10 ** (t.gain_db / 20), 4)
        if t.kind == "source" and t.source_id == c.clip.source_id:
            audio.append({"id": t.id, "src": f"/api/media/{a.id}/audio/{t.stream_index}",
                          "volume": vol, "seekMs": c.clip.in_ms, "startMs": 0})
        elif t.asset_id:
            audio.append({"id": t.id, "src": f"/api/media/{t.asset_id}/file", "volume": vol,
                          "seekMs": 0, "startMs": t.start_ms})
    if c.audio.music and c.audio.music.asset_id:
        m = c.audio.music
        vol = c.audio.ducking.music_gain_normal if c.audio.ducking.enabled else 1.0
        audio.append({"id": "music", "src": f"/api/media/{m.asset_id}/file", "volume": vol,
                      "seekMs": m.source_offset_ms, "startMs": m.start_ms})
    return {"preview": {"proxySrc": f"/api/media/{a.id}/proxy", "sourceWidth": a.width,
                        "sourceHeight": a.height, "audio": audio}}

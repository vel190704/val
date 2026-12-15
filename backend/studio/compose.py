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

    def portraits(self, agent_ids: list[str]) -> dict[str, Path]:
        from studio.library import portraits

        return portraits(self.s, agent_ids)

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
        from studio.db.models import LibraryItem
        from studio.library import item_path

        it = self.s.get(LibraryItem, asset_id)
        if it is not None:
            p = item_path(it)
            if not p.is_file():
                raise ValueError(f"library file for {it.name!r} is missing")
            return p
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
            # Unlabelled tracks of a multi-track (OBS) file start muted until the creator labels
            # them (track 1 is often a mix of the others). A file with a single audio track
            # (phone/screen recording, exported MP4) is the whole game sound: keep it audible.
            "mute": st.label is None and len(streams) > 1,
        })
    fps = media.cfr_fps if media.cfr_fps in STANDARD_OUT_FPS else 30
    i = in_ms if in_ms is not None else 0
    o = out_ms if out_ms is not None else min(media.duration_ms, i + DEFAULT_CLIP_MS)
    comms = [t["id"] for t in tracks if (t["label"] or "").startswith(("voice_chat", "player:"))]
    from studio.library import apply_brand_kit, get_brand_kit

    return Composition.model_validate(apply_brand_kit({
        "project": {"id": project.id, "title": project.title},
        "output": {"fps": fps},
        "sources": [{"id": SOURCE_ID, "media_id": media.id, "role": "my_pov",
                     "audio_tracks": labels}],
        "clip": {"source_id": SOURCE_ID, "in_ms": i, "out_ms": o},
        "audio": {"tracks": tracks},
        "captions": {"transcript_track_ids": comms},
    }, get_brand_kit(s)))


def referenced_asset_ids(c: Composition) -> list[str]:
    """Asset ids (project media or library items) referenced outside `sources`."""
    ids = [t.asset_id for t in c.audio.tracks]
    if c.audio.music:
        ids.append(c.audio.music.asset_id)
    ids += [getattr(o, "asset_id", None) for o in c.overlays]
    for v in c.variants:  # F7: a variant's own music / memes
        ids += [v.music.asset_id if v.music else None] + [o.asset_id for o in v.memes or []]
    ids.append(c.branding.logo_asset_id)
    ids.append(c.transition.sfx_asset_id)
    return [i for i in ids if i]


def validate_for_project(s: Session, project_id: str, doc: dict) -> Composition:
    try:
        c = Composition.model_validate(doc)
    except ValidationError as e:
        raise CompositionInvalid(json.loads(e.json(include_url=False, include_context=False))
                                 ) from e
    from studio.library import LibraryError, resolve_ref

    errs = []
    for src in c.sources:
        a = s.get(MediaAsset, src.media_id) if src.media_id else None
        if src.media_id and (a is None or a.project_id != project_id):
            errs.append({"loc": ["media", src.media_id], "msg": "media not found in this project"})
    for mid in filter(None, referenced_asset_ids(c)):
        try:
            resolve_ref(s, mid, project_id)
        except LibraryError as e:
            errs.append({"loc": ["media", mid], "msg": str(e)})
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


def save_composition(s: Session, project: Project, c: Composition,
                     snapshot: str | None = None) -> Project:
    """Save project.json. The state before is kept in the version history: always when
    `snapshot` (a label like "before AI edit") is given, else every few minutes."""
    from studio import versions

    versions.before_save(s, project, snapshot)
    project.composition = c.model_dump(mode="json")
    project.updated_at = utcnow()
    s.add(project)
    s.commit()
    s.refresh(project)
    return project


def get_composition(project: Project) -> Composition | None:
    return Composition.model_validate(project.composition) if project.composition else None


def composition_for(project: Project, variant_id: str | None) -> Composition | None:
    """D-068: the Short as edited, or as one of its variants renders (KeyError if unknown)."""
    c = get_composition(project)
    if c is None or variant_id is None:
        return c
    if variant_id not in {v.id for v in c.variants}:
        raise KeyError(variant_id)
    return c.with_variant(variant_id)


def preview_payload(s: Session, c: Composition) -> dict:  # noqa: C901
    """PreviewMedia for the web <Player> (see packages/composition/src/props.ts)."""
    from studio.db.models import LibraryItem
    from studio.library import asset_url, portrait_items

    src = c.source(c.clip.source_id)
    a = services.get_asset(s, src.media_id) if src.media_id else None
    if a is None or not a.proxy_path:
        return {"preview": None}
    audio = []
    for t in c.audio.tracks:
        if t.mute:
            continue
        vol = round(10 ** (t.gain_db / 20), 4)
        if t.kind == "source":
            other = c.source(t.source_id) if t.source_id else src
            off = 0 if other.id == src.id else other.sync_offset_ms
            if other.media_id:
                audio.append({"id": t.id, "src": f"/api/media/{other.media_id}/audio/"
                              f"{t.stream_index}", "volume": vol,
                              "seekMs": c.clip.in_ms + off, "startMs": 0, "source": True})
        elif t.kind == "speaker" and t.asset_id:
            audio.append({"id": t.id, "src": asset_url(s, t.asset_id), "volume": vol,
                          "seekMs": c.clip.in_ms + t.sync_offset_ms, "startMs": 0,
                          "source": True})
        elif t.asset_id:
            audio.append({"id": t.id, "src": asset_url(s, t.asset_id), "volume": vol,
                          "seekMs": 0, "startMs": t.start_ms, "source": False})
    if c.audio.music and c.audio.music.asset_id:
        m = c.audio.music
        vol = c.audio.ducking.music_gain_normal if c.audio.ducking.enabled else 1.0
        audio.append({"id": "music", "src": asset_url(s, m.asset_id), "volume": vol,
                      "seekMs": m.source_offset_ms, "startMs": m.start_ms, "source": False,
                      "loop": m.loop, "endMs": m.end_ms})  # D-068: clip time, like an sfx end
    assets: dict[str, dict] = {}
    for o in c.overlays:
        if o.type in ("meme", "sfx") and o.asset_id:
            if o.type == "sfx":
                audio.append({"id": o.id, "src": asset_url(s, o.asset_id),
                              "volume": round(10 ** (o.gain_db / 20), 4), "seekMs": 0,
                              "startMs": o.start_ms, "endMs": o.end_ms, "source": False})
                continue
            it = s.get(LibraryItem, o.asset_id)
            assets[o.asset_id] = {"src": asset_url(s, o.asset_id),
                                  "video": bool(it and it.kind == "meme_video")}
            if it and it.kind == "meme_video" and it.has_audio and not o.muted:
                audio.append({"id": o.id, "src": asset_url(s, o.asset_id), "volume": 1.0,
                              "seekMs": 0, "startMs": o.start_ms, "endMs": o.end_ms,
                              "source": False})
    second = None
    if c.layout.type == "dual_pov" and c.layout.dual.second_source_id:
        s2 = c.source(c.layout.dual.second_source_id)
        b = s.get(MediaAsset, s2.media_id) if s2.media_id else None
        if b is not None and b.proxy_path:
            second = {"proxySrc": f"/api/media/{b.id}/proxy", "sourceWidth": b.width,
                      "sourceHeight": b.height, "offsetMs": s2.sync_offset_ms,
                      "durationMs": b.duration_ms}
    others = {}  # F4b: POV cuts can show any other recording (+ its sync certainty, for QA)
    from studio.analysis.pov import sync_status
    from studio.analysis.store import sync_jobs

    jobs = sync_jobs(s, c.project.id) if len(c.sources) > 1 else {}
    for x in c.sources:
        if x.id == c.clip.source_id or not x.media_id:
            continue
        m = s.get(MediaAsset, x.media_id)
        if m is not None and m.proxy_path and m.kind == "video":
            others[x.id] = {"proxySrc": f"/api/media/{m.id}/proxy", "sourceWidth": m.width,
                            "sourceHeight": m.height, "offsetMs": x.sync_offset_ms,
                            "durationMs": m.duration_ms,
                            "sync": sync_status(x.id, x.sync_offset_ms, False,
                                                jobs.get(x.id, []))[0]}
    agents = sorted({p.agent_id for p in c.roster.players})
    found = portrait_items(s, agents) if agents else {}
    logo = c.branding.logo_asset_id
    return {"preview": {"proxySrc": f"/api/media/{a.id}/proxy", "sourceWidth": a.width,
                        "sourceHeight": a.height, "audio": audio, "second": second,
                        "others": others},
            "assets": assets, "logoSrc": asset_url(s, logo) if logo else None,
            "portraits": {ag: f"/api/library/{it.id}/file" for ag, it in found.items()},
            "transitionSfxSrc": asset_url(s, c.transition.sfx_asset_id)
            if c.transition.sfx_asset_id else None}

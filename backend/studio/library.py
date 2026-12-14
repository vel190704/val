"""Asset library (memes, SFX, music, logos with licence notes) and the brand kit.

Library files are copied into storage/library/<id><ext>. GIFs are converted to MP4 on import so
renders are frame-accurate (Chrome's GIF playback isn't deterministic in Remotion)."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from sqlmodel import Session, select

from studio import services
from studio.config import get_settings
from studio.db.models import AppSetting, LibraryItem, MediaAsset, utcnow
from studio.media.ffmpeg import run_ffmpeg
from studio.media.probe import probe
from studio.schema.brand import BrandKit
from studio.storage import ensure_free_space

log = logging.getLogger(__name__)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
GIF_EXTS = {".gif"}
VIDEO_EXTS = {".mp4", ".webm", ".mov"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"}
KINDS = ("meme_image", "meme_video", "sfx", "music", "logo", "agent_portrait")
MAX_LIBRARY_BYTES = 200 * 1024**2
BRAND_KEY = "brand_kit"


class LibraryError(ValueError):
    pass


def library_dir() -> Path:
    d = get_settings().storage_dir / "library"
    d.mkdir(parents=True, exist_ok=True)
    return d


def guess_kind(path: Path, duration_ms: int | None = None) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "meme_image"
    if ext in GIF_EXTS or ext in VIDEO_EXTS:
        return "meme_video"
    if ext in AUDIO_EXTS:
        return "music" if (duration_ms or 0) > 15000 else "sfx"
    raise LibraryError(f"unsupported file type {ext or '(none)'}")


def _check_kind(kind: str, ext: str) -> None:
    ok = {
        "meme_image": IMAGE_EXTS, "logo": IMAGE_EXTS, "agent_portrait": IMAGE_EXTS,
        "meme_video": VIDEO_EXTS | GIF_EXTS,
        "sfx": AUDIO_EXTS, "music": AUDIO_EXTS,
    }.get(kind)
    if ok is None:
        raise LibraryError(f"unknown kind {kind!r}")
    if ext not in ok:
        raise LibraryError(f"a {kind} can't be a {ext} file")


def import_file(s: Session, src: Path, *, licence: str, kind: str | None = None,
                name: str | None = None, source_url: str | None = None,
                attribution: str | None = None, notes: str | None = None,
                tags: str = "", original_filename: str | None = None,
                agent_id: str | None = None) -> LibraryItem:
    """Copy (or convert) `src` into the library. `src` is never modified."""
    if not licence.strip():
        raise LibraryError("licence is required (e.g. CC0, own work, unknown)")
    ext = src.suffix.lower()
    size = src.stat().st_size
    if size > MAX_LIBRARY_BYTES:
        raise LibraryError("library files are limited to 200 MB")
    info = probe(src) if ext not in IMAGE_EXTS else None
    kind = kind or guess_kind(src, info.duration_ms if info else None)
    _check_kind(kind, ext)
    if kind == "agent_portrait" and not agent_id:
        raise LibraryError("agent portraits need the agent (e.g. jett)")
    ensure_free_space(library_dir(), needed_bytes=size * 2)
    item = LibraryItem(kind=kind, name=(name or Path(original_filename or src.name).stem)[:120],
                       original_filename=original_filename or src.name, path="",
                       licence=licence.strip(), source_url=source_url, attribution=attribution,
                       notes=notes, agent_id=agent_id,
                       tags=",".join(t.strip().lower() for t in tags.split(",") if t.strip()))
    if ext in GIF_EXTS:
        dst = library_dir() / f"{item.id}.mp4"
        run_ffmpeg(["-i", src, "-movflags", "+faststart", "-pix_fmt", "yuv420p",
                    "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "20", "-an", dst])
    else:
        dst = library_dir() / f"{item.id}{ext}"
        shutil.copyfile(src, dst)
    if ext not in IMAGE_EXTS:
        info = probe(dst)
        item.duration_ms = info.duration_ms
        item.has_audio = bool(info.audio)
        if info.video:
            item.width, item.height = info.video.width, info.video.height
    else:
        item.width, item.height = _image_size(dst)
    if kind in ("meme_image", "meme_video"):
        item.transparent = has_alpha(dst)
    item.path = services.storage_rel(dst)
    item.size_bytes = dst.stat().st_size
    if kind == "music":
        _set_analysis(item, dst)
    s.add(item)
    s.commit()
    s.refresh(item)
    return item


def has_alpha(path: Path) -> bool | None:
    """Whether the first video/image stream carries an alpha channel (pixel format with "a",
    or a VP8/VP9 `alpha_mode` tag). None when ffprobe can't tell."""
    import json
    import subprocess

    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=pix_fmt:stream_tags=alpha_mode", "-of", "json", str(path)],
                           capture_output=True, text=True, timeout=30, check=True)
        st = (json.loads(r.stdout).get("streams") or [{}])[0]
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    pix = st.get("pix_fmt") or ""
    alpha_tag = str((st.get("tags") or {}).get("alpha_mode", "")) == "1"
    if pix == "pal8":  # a palette PNG may or may not have a transparent entry
        return None
    return alpha_tag or any(x in pix for x in ("rgba", "argb", "bgra", "abgr", "ya", "yuva"))


def _set_analysis(item: LibraryItem, path: Path) -> None:
    from studio.beats import analyse_file
    from studio.media.ffmpeg import FFmpegError

    try:
        a = analyse_file(path)
    except (FFmpegError, ValueError) as e:
        log.warning("beat analysis failed for %s: %s", item.id, e)
        a = None
    item.bpm = a.bpm if a else 0.0
    item.beat_offset_ms = a.beat_offset_ms if a else 0
    item.energy = a.energy if a else None
    item.mood_auto = a.mood if a else None
    item.beats_sure = a.sure if a else False


def analyse_music(s: Session, item: LibraryItem) -> LibraryItem:
    """(Re)analyse tempo, beats and energy of a music item (older items, or after a change)."""
    if item.kind != "music":
        raise LibraryError("only music has beats to find")
    _set_analysis(item, services.storage_abs(item.path))
    s.add(item)
    s.commit()
    s.refresh(item)
    return item


def _image_size(p: Path) -> tuple[int | None, int | None]:
    import json

    from studio.media.ffmpeg import FFmpegError, ffprobe_json

    try:
        st = json.loads(ffprobe_json(["-print_format", "json", "-show_streams", p]))["streams"][0]
        return int(st["width"]), int(st["height"])
    except (FFmpegError, KeyError, IndexError, ValueError):
        return None, None


def list_items(s: Session, kind: str | None = None, q: str | None = None) -> list[LibraryItem]:
    stmt = select(LibraryItem).order_by(LibraryItem.created_at.desc())
    if kind:
        stmt = stmt.where(LibraryItem.kind == kind)
    items = list(s.exec(stmt))
    if q:
        ql = q.lower()
        items = [i for i in items if ql in i.name.lower() or ql in i.tags]
    return items


def get_item(s: Session, item_id: str) -> LibraryItem:
    it = s.get(LibraryItem, item_id)
    if it is None:
        raise services.NotFound(f"library item {item_id}")
    return it


def item_path(it: LibraryItem) -> Path:
    p = services.storage_abs(it.path)
    assert p is not None
    return p


def delete_item(s: Session, it: LibraryItem) -> None:
    item_path(it).unlink(missing_ok=True)
    s.delete(it)
    s.commit()


# --- asset ids in project.json: project media or library items ---------------------------

def resolve_ref(s: Session, asset_id: str, project_id: str) -> tuple[str, MediaAsset | LibraryItem]:
    """('media'|'library', row) for an asset id referenced by a composition."""
    a = s.get(MediaAsset, asset_id)
    if a is not None:
        if a.project_id != project_id:
            raise LibraryError(f"media {asset_id} belongs to another project")
        return "media", a
    it = s.get(LibraryItem, asset_id)
    if it is not None:
        return "library", it
    raise LibraryError(f"asset {asset_id} not found")


def asset_url(s: Session, asset_id: str) -> str:
    if s.get(LibraryItem, asset_id) is not None:
        return f"/api/library/{asset_id}/file"
    return f"/api/media/{asset_id}/file"


def credits(s: Session, asset_ids: list[str]) -> list[dict]:
    out = []
    for aid in dict.fromkeys(asset_ids):
        it = s.get(LibraryItem, aid)
        if it is not None:
            out.append({"id": it.id, "name": it.name, "kind": it.kind, "licence": it.licence,
                        "attribution": it.attribution, "source_url": it.source_url})
    return out


# --- brand kit -----------------------------------------------------------------------------

# H4: brand profiles. The "brand_kit" row holds {"active": id, "profiles": {id: kit}}; a row
# written before H4 (a bare kit) is read as one profile "default".


def _profiles_raw(s: Session) -> dict:
    row = s.get(AppSetting, BRAND_KEY)
    v = row.value if row and row.value else None
    if not v:
        return {"active": "default", "profiles": {"default": BrandKit().model_dump(mode="json")}}
    if "profiles" not in v:  # pre-H4: a single kit
        return {"active": "default", "profiles": {"default": v}}
    return v


def _save_profiles(s: Session, raw: dict) -> None:
    row = s.get(AppSetting, BRAND_KEY) or AppSetting(key=BRAND_KEY)
    row.value = raw
    row.updated_at = utcnow()
    s.add(row)
    s.commit()


def brand_profiles(s: Session) -> tuple[str, dict[str, BrandKit]]:
    raw = _profiles_raw(s)
    return raw["active"], {k: BrandKit.model_validate(v) for k, v in raw["profiles"].items()}


def get_brand_kit(s: Session, profile_id: str | None = None) -> BrandKit:
    active, kits = brand_profiles(s)
    pid = profile_id or active
    if pid not in kits:
        raise LibraryError(f"no brand profile {pid!r}")
    return kits[pid]


def save_brand_kit(s: Session, kit: BrandKit, profile_id: str | None = None) -> BrandKit:
    refs = [kit.branding.logo_asset_id, kit.music_asset_id,
            kit.transition.sfx_asset_id if kit.transition else None]
    for ref in refs:
        if ref and s.get(LibraryItem, ref) is None:
            raise LibraryError(f"brand kit: library item {ref} not found")
    raw = _profiles_raw(s)
    pid = profile_id or raw["active"]
    if pid not in raw["profiles"]:
        raise LibraryError(f"no brand profile {pid!r}")
    others = [BrandKit.model_validate(v).name.lower() for k, v in raw["profiles"].items()
              if k != pid]
    if kit.name.lower() in others:
        raise LibraryError(f"there is already a brand profile called “{kit.name}”")
    raw["profiles"][pid] = kit.model_dump(mode="json")
    _save_profiles(s, raw)
    return kit


def create_brand_profile(s: Session, name: str, copy_from: str | None = None) -> str:
    raw = _profiles_raw(s)
    if name.strip().lower() in [BrandKit.model_validate(v).name.lower()
                                for v in raw["profiles"].values()]:
        raise LibraryError(f"there is already a brand profile called “{name}”")
    if len(raw["profiles"]) >= 20:
        raise LibraryError("at most 20 brand profiles")
    base = raw["profiles"].get(copy_from) if copy_from else None
    if copy_from and base is None:
        raise LibraryError(f"no brand profile {copy_from!r}")
    kit = BrandKit.model_validate({**(base or {}), "name": name.strip()})
    from studio.db.models import new_id

    pid = new_id()[:8]
    raw["profiles"][pid] = kit.model_dump(mode="json")
    _save_profiles(s, raw)
    return pid


def delete_brand_profile(s: Session, profile_id: str) -> None:
    raw = _profiles_raw(s)
    if profile_id not in raw["profiles"]:
        raise LibraryError(f"no brand profile {profile_id!r}")
    if len(raw["profiles"]) == 1:
        raise LibraryError("the last brand profile can't be deleted")
    del raw["profiles"][profile_id]
    if raw["active"] == profile_id:
        raw["active"] = next(iter(raw["profiles"]))
    _save_profiles(s, raw)


def activate_brand_profile(s: Session, profile_id: str) -> None:
    raw = _profiles_raw(s)
    if profile_id not in raw["profiles"]:
        raise LibraryError(f"no brand profile {profile_id!r}")
    raw["active"] = profile_id
    _save_profiles(s, raw)


def apply_brand_kit(doc: dict, kit: BrandKit) -> dict:
    """Return project.json (dict) with the brand kit's branding, caption style, title-bar style,
    loop ending and (if none set) music applied. Content (captions text, clip…) is untouched."""
    d = dict(doc)
    d["branding"] = kit.branding.model_dump(mode="json")
    cap = dict(d.get("captions") or {})
    cap["style_preset"] = kit.caption_preset
    cap["style_overrides"] = kit.caption_overrides.model_dump(mode="json")
    d["captions"] = cap
    tb = dict(d.get("title_bar") or {})
    tb["style"] = kit.title_bar_style.style
    d["title_bar"] = tb
    hooks = dict(d.get("hooks") or {})
    hooks["loop_ending"] = {**(hooks.get("loop_ending") or {}), "enabled": kit.loop_ending}
    d["hooks"] = hooks
    audio = dict(d.get("audio") or {})
    if kit.music_asset_id and not audio.get("music"):
        audio["music"] = {"asset_id": kit.music_asset_id}
    d["audio"] = audio
    # H4: the channel's intro / outro / transition when the profile sets them
    if kit.intro is not None:
        d["intro"] = kit.intro.model_dump(mode="json")
    if kit.outro is not None:
        d["outro"] = kit.outro.model_dump(mode="json")
    if kit.transition is not None:
        d["transition"] = kit.transition.model_dump(mode="json")
    return d


def portrait_items(s: Session, agent_ids: list[str]) -> dict[str, LibraryItem]:
    """Newest library portrait per agent (agent art is the user's own: nothing ships with us)."""
    out: dict[str, LibraryItem] = {}
    for it in list_items(s, "agent_portrait"):
        if it.agent_id in agent_ids and it.agent_id not in out and item_path(it).is_file():
            out[it.agent_id] = it
    return out


def portraits(s: Session, agent_ids: list[str]) -> dict[str, Path]:
    return {a: item_path(it) for a, it in portrait_items(s, agent_ids).items()}

"""Asset library (memes, SFX, music, logos + licence notes) and the brand kit."""

from __future__ import annotations

import mimetypes
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from studio import compose, library, references, services
from studio.api.fs import ensure_under_roots
from studio.db.models import LibraryItem
from studio.db.session import get_session
from studio.schema.brand import BrandKit

router = APIRouter(tags=["library"])


class LibraryOut(BaseModel):
    id: str
    kind: str
    name: str
    original_filename: str
    size_bytes: int
    duration_ms: int | None
    width: int | None
    height: int | None
    has_audio: bool
    tags: list[str]
    licence: str
    source_url: str | None
    attribution: str | None
    notes: str | None
    agent_id: str | None = None
    bpm: float | None = None
    beat_offset_ms: int | None = None
    energy: float | None = None
    mood_auto: str | None = None
    beats_sure: bool | None = None
    description: str | None = None
    emotions: list[str] = []  # set by the creator
    emotions_auto: list[str] = []  # read from the tags (synonyms), when none are set
    transparent: bool | None = None
    url: str

    @classmethod
    def of(cls, it: LibraryItem) -> LibraryOut:
        from studio import memes

        d = it.model_dump()
        d["tags"] = [t for t in it.tags.split(",") if t]
        d["emotions"] = memes.split(it.emotions)
        d["emotions_auto"] = [] if d["emotions"] else memes.emotions_from_tags(d["tags"])
        return cls(**d, url=f"/api/library/{it.id}/file")


class LibraryMeta(BaseModel):
    name: str | None = Field(None, max_length=120)
    kind: str | None = None
    licence: str | None = Field(None, max_length=200)
    source_url: str | None = Field(None, max_length=500)
    attribution: str | None = Field(None, max_length=300)
    notes: str | None = Field(None, max_length=2000)
    tags: str | None = Field(None, max_length=300)
    agent_id: str | None = Field(None, pattern=r"^[a-z0-9_]+$")
    description: str | None = Field(None, max_length=500)
    emotions: list[str] | None = None


class LibraryLocalIn(LibraryMeta):
    path: str
    licence: str = Field(min_length=1, max_length=200)


def _err(e: Exception) -> HTTPException:
    return HTTPException(400, str(e))


@router.get("/library", response_model=list[LibraryOut])
def list_library(kind: str | None = None, q: str | None = None,
                 s: Session = Depends(get_session)):
    return [LibraryOut.of(i) for i in library.list_items(s, kind, q)]


@router.post("/library/local", response_model=LibraryOut, status_code=201)
def add_local(body: LibraryLocalIn, s: Session = Depends(get_session)):
    """Copy a file from an allowed source root (CLIPS_DIR / source roots) into the library."""
    p = ensure_under_roots(body.path)
    if not p.is_file():
        raise HTTPException(400, f"not a file: {p}")
    try:
        it = library.import_file(s, p, licence=body.licence, kind=body.kind, name=body.name,
                                 source_url=body.source_url, attribution=body.attribution,
                                 notes=body.notes, tags=body.tags or "", agent_id=body.agent_id)
    except (library.LibraryError, OSError) as e:
        raise _err(e) from e
    if body.description is not None or body.emotions is not None:
        return update(it.id, LibraryMeta(description=body.description, emotions=body.emotions), s)
    return LibraryOut.of(it)


@router.post("/library/upload", response_model=LibraryOut, status_code=201)
async def upload(request: Request, filename: str = Query(..., min_length=1),
                 licence: str = Query(..., min_length=1), kind: str | None = None,
                 name: str | None = None, source_url: str | None = None,
                 attribution: str | None = None, tags: str = "",
                 agent_id: str | None = Query(None, pattern=r"^[a-z0-9_]+$"),
                 s: Session = Depends(get_session)):
    """Raw-body upload (application/octet-stream), streamed to a temp file in storage."""
    suffix = Path(filename).suffix.lower()
    tmp_dir = library.library_dir()
    with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=suffix, delete=False) as f:
        tmp = Path(f.name)
        written = 0
        try:
            async for chunk in request.stream():
                written += len(chunk)
                if written > library.MAX_LIBRARY_BYTES:
                    raise HTTPException(413, "library files are limited to 200 MB")
                f.write(chunk)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        if written == 0:
            raise HTTPException(400, "empty upload")
        it = library.import_file(s, tmp, licence=licence, kind=kind, name=name,
                                 source_url=source_url, attribution=attribution, tags=tags,
                                 original_filename=Path(filename).name, agent_id=agent_id)
    except (library.LibraryError, OSError) as e:
        raise _err(e) from e
    finally:
        tmp.unlink(missing_ok=True)
    return LibraryOut.of(it)


@router.patch("/library/{item_id}", response_model=LibraryOut)
def update(item_id: str, body: LibraryMeta, s: Session = Depends(get_session)):
    it = library.get_item(s, item_id)
    data = body.model_dump(exclude_unset=True)
    if "kind" in data and data["kind"] != it.kind:
        try:
            library._check_kind(data["kind"], Path(it.path).suffix.lower())
        except library.LibraryError as e:
            raise _err(e) from e
    if "licence" in data and not (data["licence"] or "").strip():
        raise HTTPException(400, "licence can't be empty")
    if "emotions" in data:
        from studio import memes

        bad = [e for e in data["emotions"] or [] if e not in memes.EMOTIONS]
        if bad:
            raise HTTPException(422, f"unknown emotions {bad}; use {sorted(memes.EMOTIONS)}")
        data["emotions"] = ",".join(dict.fromkeys(data["emotions"] or [])) or None
    if "tags" in data:
        data["tags"] = ",".join(t.strip().lower() for t in (data["tags"] or "").split(",")
                                if t.strip())
    for k, v in data.items():
        setattr(it, k, v)
    s.add(it)
    s.commit()
    s.refresh(it)
    return LibraryOut.of(it)


@router.post("/library/{item_id}/analyse", response_model=LibraryOut)
def analyse(item_id: str, s: Session = Depends(get_session)):
    """Find tempo, beats and energy of a music item (done on import; this is for older items)."""
    try:
        return LibraryOut.of(library.analyse_music(s, library.get_item(s, item_id)))
    except library.LibraryError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/library/{item_id}/dependents")
def dependents(item_id: str, s: Session = Depends(get_session)) -> dict:
    """Projects, presets, saved versions and the brand kit that still use the item (E4)."""
    library.get_item(s, item_id)
    return references.dependents(s, item_id)


@router.delete("/library/{item_id}", status_code=204)
def delete(item_id: str, s: Session = Depends(get_session)):
    """Refused (409, with the list) while anything still uses the item (E4)."""
    it = library.get_item(s, item_id)
    deps = references.dependents(s, item_id)
    if references.in_use(deps):
        raise HTTPException(409, {"message": f"{it.name} is {references.describe(deps)}",
                                  "dependents": deps})
    library.delete_item(s, it)


@router.get("/library/{item_id}/file")
def file(item_id: str, s: Session = Depends(get_session)):
    it = library.get_item(s, item_id)
    p = library.item_path(it)
    if not p.is_file():
        raise HTTPException(404, "file missing")
    return FileResponse(p, media_type=mimetypes.guess_type(p.name)[0] or "application/octet-stream")


@router.get("/brand-kit", response_model=BrandKit)
def get_brand_kit(s: Session = Depends(get_session)):
    """The active brand profile (H4)."""
    return library.get_brand_kit(s)


@router.put("/brand-kit", response_model=BrandKit)
def put_brand_kit(kit: BrandKit, s: Session = Depends(get_session)):
    try:
        return library.save_brand_kit(s, kit)
    except library.LibraryError as e:
        raise _err(e) from e


# ---------- H4: brand profiles (one per channel) ----------


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    copy_from: str | None = None


def _profiles_out(s: Session) -> dict:
    active, kits = library.brand_profiles(s)
    return {"active": active, "profiles": [{"id": k, **v.model_dump(mode="json")}
                                           for k, v in kits.items()]}


@router.get("/brand-profiles")
def list_profiles(s: Session = Depends(get_session)) -> dict:
    return _profiles_out(s)


@router.post("/brand-profiles", status_code=201)
def create_profile(body: ProfileIn, s: Session = Depends(get_session)) -> dict:
    try:
        pid = library.create_brand_profile(s, body.name, body.copy_from)
    except library.LibraryError as e:
        raise _err(e) from e
    return {**_profiles_out(s), "created": pid}


@router.put("/brand-profiles/{profile_id}", response_model=BrandKit)
def put_profile(profile_id: str, kit: BrandKit, s: Session = Depends(get_session)):
    try:
        return library.save_brand_kit(s, kit, profile_id)
    except library.LibraryError as e:
        raise _err(e) from e


@router.post("/brand-profiles/{profile_id}/activate")
def activate_profile(profile_id: str, s: Session = Depends(get_session)) -> dict:
    """The profile new projects start from."""
    try:
        library.activate_brand_profile(s, profile_id)
    except library.LibraryError as e:
        raise _err(e) from e
    return _profiles_out(s)


@router.delete("/brand-profiles/{profile_id}")
def delete_profile(profile_id: str, s: Session = Depends(get_session)) -> dict:
    try:
        library.delete_brand_profile(s, profile_id)
    except library.LibraryError as e:
        raise _err(e) from e
    return _profiles_out(s)


@router.post("/projects/{project_id}/composition/apply-brand-kit")
def apply_brand_kit(project_id: str, profile_id: str | None = None,
                    s: Session = Depends(get_session)) -> dict:
    """Apply a brand profile (default: the active one) to the project, as one saved step."""
    p = services.get_project(s, project_id)
    if not p.composition:
        raise HTTPException(409, "set up the project's clip first")
    try:
        kit = library.get_brand_kit(s, profile_id)
    except library.LibraryError as e:
        raise _err(e) from e
    doc = library.apply_brand_kit(p.composition, kit)
    try:
        c = compose.validate_for_project(s, project_id, doc)
    except compose.CompositionInvalid as e:
        raise HTTPException(422, e.errors) from e
    compose.save_composition(s, p, c, snapshot="before brand kit")
    return c.model_dump(mode="json")

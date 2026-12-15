"""Composition (project.json) + AI-draft jobs (transcribe, TTS) + renders."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session

from studio import compose, services
from studio.api.schemas import JobOut, RenderOut
from studio.db.models import JobType
from studio.db.session import get_session
from studio.worker import queue

router = APIRouter(tags=["composition"])


class InitIn(BaseModel):
    media_id: str
    in_ms: int | None = Field(None, ge=0)
    out_ms: int | None = Field(None, gt=0)


class TranscribeIn(BaseModel):
    track_ids: list[str] = Field(default_factory=list)
    model: str | None = None  # tiny|base|small|medium|large-v3 (or *.en); default from settings
    language: str | None = None  # None = auto-detect


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    provider: Literal["edge", "espeak"] | None = None
    voice: str | None = None
    rate: str | None = Field(None, pattern=r"^[+-]\d{1,3}%$")


def _invalid(e: compose.CompositionInvalid) -> HTTPException:
    return HTTPException(422, detail=e.errors)


def _for(p, variant_id: str | None):  # noqa: ANN001, ANN202 - D-068: the Short or a variant
    try:
        return compose.composition_for(p, variant_id)
    except KeyError as e:
        raise HTTPException(404, f"no variant {variant_id!r}") from e


@router.get("/projects/{project_id}/composition")
def get_composition(project_id: str, s: Session = Depends(get_session)) -> dict:
    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(404, "no composition yet")
    return c.model_dump(mode="json")


@router.get("/projects/{project_id}/publish-draft")
def publish_draft(project_id: str, s: Session = Depends(get_session)) -> dict:
    """Generated title / description / tags for the current edit (the Render step's upload
    details start from these; the saved ones live in composition.publish)."""
    from studio.library import credits
    from studio.publish import draft

    p = services.get_project(s, project_id)
    c = compose.get_composition(p)
    if c is None:
        raise HTTPException(404, "no composition yet")
    return draft(p.title, c, credits(s, compose.referenced_asset_ids(c)))


def _packaging_inputs(s: Session, project_id: str):  # noqa: ANN202
    from sqlmodel import select

    from studio.api.analysis import moment_contexts
    from studio.db.models import Project, YoutubeUpload
    from studio.library import credits

    p = services.get_project(s, project_id)
    c = compose.get_composition(p)
    if c is None:
        raise HTTPException(404, "no composition yet")
    ctxs, _notes = moment_contexts(s, project_id, c)
    others: list[tuple[str, str]] = []
    for o in s.exec(select(Project).where(Project.id != project_id)).all():
        oc = o.composition or {}
        t = (oc.get("publish") or {}).get("title") or (oc.get("title_bar") or {}).get("text")
        if t:
            others.append((f"project “{o.title}”", t))
    for u in s.exec(select(YoutubeUpload).where(YoutubeUpload.status == "succeeded")).all():
        others.append(("uploaded to YouTube" if u.project_id != project_id
                       else "already uploaded from this project", u.title))
    return p, c, ctxs, credits(s, compose.referenced_asset_ids(c)), others


@router.get("/projects/{project_id}/publish/suggestions")
def publish_suggestions(project_id: str, s: Session = Depends(get_session)) -> dict:
    """H3: title ideas, description, hashtags, agent tags from the evidence; licence and
    duplicate-title checks. Read-only."""
    from studio import packaging

    p, c, ctxs, creds, others = _packaging_inputs(s, project_id)
    return packaging.suggestions(p.title, c, ctxs, creds, others)


@router.post("/projects/{project_id}/publish/ai-titles")
def publish_ai_titles(project_id: str, s: Session = Depends(get_session)) -> dict:
    """H3: title ideas from Claude, on request. Sends the facts as text (never video or
    frames): observed HUD facts, captioned lines, agents, title texts."""
    from studio import assistant, packaging

    p, c, ctxs, _creds, others = _packaging_inputs(s, project_id)
    facts = packaging.ai_facts(p.title, c, ctxs)
    try:
        ideas = packaging.ai_titles(facts, assistant.get_provider())
    except assistant.AssistantUnavailable as e:
        raise HTTPException(503, str(e)) from e
    except ValueError as e:
        raise HTTPException(502, str(e)) from e
    mask = packaging._masker(c)
    out = []
    for t in ideas:
        t.text = mask(t.text)
        d = packaging.duplicates(t.text, others)
        out.append({**packaging.asdict(t), "duplicates": d})
    return {"titles": out, "sent": facts}


@router.post("/projects/{project_id}/music/analyse")
def analyse_music(project_id: str, variant_id: str | None = None,
                  s: Session = Depends(get_session)) -> dict:
    """Tempo, first beat and energy of the project's music (library item or project file).
    Returns the analysis; the editor stores bpm + beat_offset_ms in audio.music (its own
    state wins, so nothing is saved here). Library items keep a copy for the picker."""
    from studio.beats import analyse_file
    from studio.db.models import LibraryItem
    from studio.media.ffmpeg import FFmpegError

    c = _for(services.get_project(s, project_id), variant_id)
    m = c.audio.music if c else None
    if m is None or not m.asset_id:
        raise HTTPException(404, "no music in this project")
    try:
        a = analyse_file(compose.DbResolver(s, project_id).asset(m.asset_id, None))
    except (FFmpegError, ValueError) as e:
        raise HTTPException(422, f"couldn't analyse the music: {e}") from e
    it = s.get(LibraryItem, m.asset_id)
    if it is not None:
        it.bpm, it.beat_offset_ms, it.energy = a.bpm, a.beat_offset_ms, a.energy
        it.mood_auto, it.beats_sure = a.mood, a.sure
        s.add(it)
        s.commit()
    return a.to_json()


@router.put("/projects/{project_id}/composition")
def put_composition(project_id: str, body: dict, s: Session = Depends(get_session)) -> dict:
    p = services.get_project(s, project_id)
    try:
        c = compose.validate_for_project(s, project_id, body)
    except compose.CompositionInvalid as e:
        raise _invalid(e) from e
    compose.save_composition(s, p, c)
    return c.model_dump(mode="json")


@router.post("/projects/{project_id}/composition/init")
def init_composition(project_id: str, body: InitIn, s: Session = Depends(get_session)) -> dict:
    p = services.get_project(s, project_id)
    m = services.get_asset(s, body.media_id)
    if m.project_id != project_id:
        raise HTTPException(404, "media not in this project")
    try:
        c = compose.default_composition(p, m, s, body.in_ms, body.out_ms)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    compose.save_composition(s, p, c)
    return c.model_dump(mode="json")


@router.get("/projects/{project_id}/preview")
def preview(project_id: str, variant_id: str | None = None,
            s: Session = Depends(get_session)) -> dict:
    """The preview payload; with `variant_id` for that variant (its music, memes, POV)."""
    c = _for(services.get_project(s, project_id), variant_id)
    if c is None:
        raise HTTPException(404, "no composition yet")
    return compose.preview_payload(s, c)


def _require_composition(s: Session, project_id: str) -> None:
    if compose.get_composition(services.get_project(s, project_id)) is None:
        raise HTTPException(409, "pick a clip first (no composition yet)")


@router.post("/projects/{project_id}/transcribe", response_model=JobOut, status_code=201)
def transcribe(project_id: str, body: TranscribeIn, s: Session = Depends(get_session)):
    _require_composition(s, project_id)
    job = queue.enqueue(s, JobType.transcribe, {"project_id": project_id, **body.model_dump()},
                        project_id)
    return JobOut.of(job)


@router.post("/projects/{project_id}/tts", response_model=JobOut, status_code=201)
def tts(project_id: str, body: TtsIn, s: Session = Depends(get_session)):
    services.get_project(s, project_id)
    job = queue.enqueue(s, JobType.tts, {"project_id": project_id, **body.model_dump()},
                        project_id)
    return JobOut.of(job)


@router.get("/tts/voices")
def voices(provider: Literal["edge", "espeak"] = "edge") -> list[dict]:
    from studio.speech.tts import get_provider

    return [v.model_dump() for v in get_provider(provider).voices()]


class RenderCreated(RenderOut):
    job: JobOut


class RenderIn(BaseModel):
    variant_id: str | None = None


@router.post("/projects/{project_id}/renders", response_model=RenderCreated, status_code=201)
def create_render(project_id: str, body: RenderIn | None = None,
                  s: Session = Depends(get_session)):
    try:
        r, job = services.queue_render(s, project_id, body.variant_id if body else None)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return RenderCreated(**RenderOut.of(r).model_dump(), job=JobOut.of(job))


@router.post("/projects/{project_id}/variants/suggest")
def suggest_variants(project_id: str, s: Session = Depends(get_session)) -> dict:
    """2–3 hook variants around the clip's payoff (deterministic presets, not saved)."""
    from sqlmodel import col, select

    from studio.db.models import Job, JobStatus
    from studio.variants import suggest_variants as suggest

    c = compose.get_composition(services.get_project(s, project_id))
    if c is None:
        raise HTTPException(409, "pick a clip first (no composition yet)")
    last = s.exec(select(Job).where(Job.type == JobType.highlights,
                                    Job.status == JobStatus.succeeded,
                                    Job.project_id == project_id)
                  .order_by(col(Job.created_at).desc())).first()
    media_id = c.source(c.clip.source_id).media_id
    moments = (last.result.get("moments", [])
               if last and last.result and last.result.get("media_id") == media_id else [])
    ev = _evidence_variants(s, project_id, c)
    if ev is not None:
        return ev
    vs, why = suggest(c, moments)
    return {"variants": [v.model_dump(mode="json") for v in vs], "payoff": why,
            "basis": "presets", "why": {}, "notes": [
                "no moment candidate overlaps the clip: these are fixed presets around "
                + why]}


class PromoteIn(BaseModel):
    keep_previous: bool = Field(True, description="keep the edit it replaces as a variant")
    base_hash: str | None = Field(None, description="409 if the edit changed since")


@router.post("/projects/{project_id}/variants/{variant_id}/promote")
def promote_variant(project_id: str, variant_id: str, body: PromoteIn | None = None,
                    s: Session = Depends(get_session)) -> dict:
    """F7: make a variant the main edit (its hooks, title, POV, music, memes). The edit before is
    saved as a version first and, by default, kept as the variant "Previous main"."""
    from studio import assistant

    body = body or PromoteIn()
    p = services.get_project(s, project_id)
    c = compose.get_composition(p)
    if c is None:
        raise HTTPException(409, "no composition yet")
    v = next((x for x in c.variants if x.id == variant_id), None)
    if v is None:
        raise HTTPException(404, f"no variant {variant_id!r}")
    if body.base_hash and body.base_hash != assistant.doc_hash(p.composition):
        raise HTTPException(409, "the edit changed since you looked: reload and try again")
    try:
        out = c.promote(variant_id, keep_previous=body.keep_previous)
        out = compose.validate_for_project(s, project_id, out.model_dump(mode="json"))
    except compose.CompositionInvalid as e:
        raise _invalid(e) from e
    except ValueError as e:
        raise HTTPException(422, f"can't promote {v.name!r}: {str(e).splitlines()[0]}") from e
    compose.save_composition(s, p, out, snapshot=f"before promoting variant “{v.name}”")
    return {"composition": out.model_dump(mode="json"), "promoted": v.name,
            "changes": ["hooks", *(["title"] if v.title_text is not None else []),
                        *v.changes()],
            "previous_variant_id": next((x.id for x in out.variants if x.name == "Previous main"
                                         and x.id.startswith("v_prev")), None)
            if body.keep_previous else None}


def _evidence_variants(s: Session, project_id: str, c) -> dict | None:  # noqa: ANN001
    """G5: variants from the strongest moment candidate inside the clip (None if there's none)."""
    from studio.analysis import context as cx
    from studio.analysis import pov, store
    from studio.api.analysis import moment_candidates
    from studio.proposal import alt_angle
    from studio.variants import from_evidence

    m = moment_candidates(s, project_id, c)
    inside = [x for x in m["cands"]
              if x["end_ms"] > c.clip.in_ms and x["start_ms"] < c.clip.out_ms]
    if not inside:
        return None

    def score(x: dict) -> float:
        ent = ((x.get("entertainment") or {}).get("score") or 0) / 100
        return 0.5 * (x.get("event_confidence") or 0) + 0.5 * ent
    cand = max(inside, key=score)
    fam = m["families"]
    ctx = cx.describe(cand, m["incs"], fam)
    srcs = store.pov_sources(s, project_id, c, m["g"])
    alt, alt_why, rec = None, "", None
    if len(srcs) > 1:  # G2: replay from the other angle only when it adds evidence + is synced
        rec = pov.recommend(srcs, m["g"]["obs"], c.clip.in_ms, c.clip.out_ms, []).to_dict()
        alt, alt_why = alt_angle(rec, ctx.payoff_ms)
    from studio import audio_suggest as au
    from studio import memes, preferences
    from studio.api.analysis import recent_usage

    recent, music_recent = recent_usage(s, project_id)
    vs, why, notes = from_evidence(c, cand, ctx, comms_scanned=fam["comms"] == "scanned",
                                   transcript=bool(fam["transcript"]), alt=alt, alt_why=alt_why,
                                   prefer=preferences.current(s).get("variant_approach"),
                                   pov_rec=rec, music_lib=au.music_infos(s),
                                   meme_lib=memes.library_infos(s), used_recently=recent,
                                   music_recent=music_recent)
    return {"variants": [v.model_dump(mode="json") for v in vs],
            "payoff": f"“{cand.get('title') or 'the moment'}”"
                      + (f" ({ctx.payoff})" if ctx.payoff else ""),
            "basis": "evidence", "why": why, "notes": [*m["notes"], *notes]}


# ---------- M5: edit-by-chat ----------


class AssistIn(BaseModel):
    brief: str = Field(min_length=3, max_length=4000)
    new_session: bool = Field(False, description="G4: start a new conversation")
    conversation: bool = Field(True, description="False = one-off proposal, no turn kept")


class PatchIn(BaseModel):
    patch: list[dict]
    base_hash: str | None = Field(None, description="the proposal's base; 409 if it changed")
    keep: list[int] | None = Field(None, description="0-based operations to apply; None = all")
    turn_id: str | None = Field(None, description="G4: the assistant turn being accepted")


class TurnPatch(BaseModel):
    status: Literal["rejected"]


@router.post("/projects/{project_id}/assist", response_model=JobOut, status_code=201)
def assist(project_id: str, body: AssistIn, s: Session = Depends(get_session)):
    """Ask the assistant for an edit proposal (a JSON Patch to review, never applied here).
    G4: the brief becomes the next turn of the project's conversation; the worker sends the
    earlier turns and an index of the edit's items with it."""
    from studio import conversation

    if compose.get_composition(services.get_project(s, project_id)) is None:
        raise HTTPException(409, "pick a clip first (no composition yet)")
    payload: dict = {"project_id": project_id, "brief": body.brief}
    turn = None
    if body.conversation:
        sess = None if body.new_session else conversation.current_session(s, project_id)
        if sess is None or sess.undone:
            sess = conversation.new_session(s, project_id)
        for t in conversation.turns(s, sess.id):
            if t.status == "pending":
                raise HTTPException(409, "the assistant is still answering the last brief")
            if t.status == "proposed":  # a new brief without deciding: the old one lapses
                t.status = "superseded"
                s.add(t)
        turn = conversation.add_turn(s, sess, body.brief)
        payload["turn_id"] = turn.id
    job = queue.enqueue(s, JobType.assist, payload, project_id)
    if turn is not None:
        turn.job_id = job.id
        s.add(turn)
        s.commit()
    return JobOut.of(job)


@router.get("/projects/{project_id}/assist/session")
def assist_session(project_id: str, s: Session = Depends(get_session)) -> dict:
    """The current conversation (the latest session) with its turns."""
    from studio import conversation

    services.get_project(s, project_id)
    return conversation.session_out(s, conversation.current_session(s, project_id))


@router.post("/projects/{project_id}/assist/sessions", status_code=201)
def new_assist_session(project_id: str, s: Session = Depends(get_session)) -> dict:
    from studio import conversation

    services.get_project(s, project_id)
    sess = conversation.new_session(s, project_id)
    s.commit()
    return conversation.session_out(s, sess)


@router.patch("/assist/turns/{turn_id}")
def update_turn(turn_id: str, body: TurnPatch, s: Session = Depends(get_session)) -> dict:
    """Reject a proposal (kept in the conversation so it isn't proposed again)."""
    from studio import conversation
    from studio.db.models import AssistTurn

    t = s.get(AssistTurn, turn_id)
    if t is None:
        raise HTTPException(404, "no such turn")
    if t.status != "proposed":
        raise HTTPException(409, f"this turn is {t.status}")
    t.status = body.status
    s.add(t)
    from studio import preferences

    preferences.record(s, "assist", "rejected", {"turn": t.n, "changes": len(t.changes)},
                       t.project_id, commit=False)
    s.commit()
    return conversation.turn_out(t)


@router.post("/assist/sessions/{session_id}/undo")
def undo_assist_session(session_id: str, s: Session = Depends(get_session)) -> dict:
    """Put the edit back as it was before the session's first accepted change. Edits made by
    hand since then are undone too; the current state is kept as a version first."""
    from studio import conversation
    from studio.db.models import AssistSession, CompositionVersion

    sess = s.get(AssistSession, session_id)
    if sess is None:
        raise HTTPException(404, "no such session")
    if sess.undone or sess.version_id is None:
        raise HTTPException(409, "nothing to undo in this session")
    v = s.get(CompositionVersion, sess.version_id)
    if v is None:
        raise HTTPException(409, "the version before this session was deleted")
    p = services.get_project(s, sess.project_id)
    try:
        c = compose.validate_for_project(s, p.id, v.composition)
    except compose.CompositionInvalid as e:
        raise HTTPException(409, f"the edit before this session can't be restored: {e}") from e
    for t in conversation.turns(s, sess.id):
        if t.status in ("accepted", "partial", "proposed"):
            t.status = "undone" if t.status != "proposed" else "superseded"
            s.add(t)
    sess.undone = True
    s.add(sess)
    compose.save_composition(s, p, c, snapshot="before undoing an AI session")
    return c.model_dump(mode="json")


@router.post("/projects/{project_id}/composition/patch")
def patch_composition(project_id: str, body: PatchIn, s: Session = Depends(get_session)) -> dict:
    """Accept a proposal: apply the JSON Patch with the same validation as a manual edit."""
    from studio import assistant

    p = services.get_project(s, project_id)
    c = compose.get_composition(p)
    if c is None:
        raise HTTPException(404, "no composition yet")
    doc = c.model_dump(mode="json")
    turn = _open_turn(s, p.id, body.turn_id) if body.turn_id else None
    if body.base_hash and body.base_hash != assistant.doc_hash(doc):
        raise HTTPException(409, "the project changed since this proposal: ask again")
    try:
        ops = body.patch if body.keep is None else assistant.select_ops(doc, body.patch, body.keep)
        after = assistant.apply_patch(doc, ops)
    except assistant.PatchError as e:
        raise HTTPException(422, str(e)) from e
    bad = assistant.protected_changes(doc, after)
    if bad:
        raise HTTPException(422, f"the patch changes protected fields: {bad}")
    try:
        new = compose.validate_for_project(s, project_id, after)
    except compose.CompositionInvalid as e:
        raise _invalid(e) from e
    label: str | None = "before AI edit"
    if turn is not None:
        label = _accept_turn(s, p, turn, body, doc)
    compose.save_composition(s, p, new, snapshot=label)
    return new.model_dump(mode="json")


def _open_turn(s: Session, project_id: str, turn_id: str):  # noqa: ANN202
    from studio.db.models import AssistTurn

    t = s.get(AssistTurn, turn_id)
    if t is None or t.project_id != project_id:
        raise HTTPException(404, "no such assistant turn")
    if t.status != "proposed":
        raise HTTPException(409, f"this proposal is {t.status}")
    return t


def _accept_turn(s: Session, p, t, body: PatchIn, doc: dict) -> str | None:  # noqa: ANN001
    """Mark the turn accepted / partial. The first accept of a session keeps the edit as it
    was ("before AI session"), which is what undoing the session restores."""
    from studio import versions
    from studio.db.models import AssistSession

    n = len(t.changes) or len(body.patch)
    t.kept = sorted(set(body.keep)) if body.keep is not None else None
    t.status = "partial" if t.kept is not None and len(t.kept) < n else "accepted"
    s.add(t)
    from studio import preferences

    preferences.record(s, "assist", "accepted" if t.status == "accepted" else "adjusted",
                       {"turn": t.n, "kept": len(t.kept) if t.kept is not None else n,
                        "of": n}, p.id, commit=False)
    sess = s.get(AssistSession, t.session_id)
    if sess is not None and sess.version_id is None:
        v = versions.snapshot(s, p, "before AI session", doc=doc)
        sess.version_id = v.id if v else None
        s.add(sess)
        return None
    return "before AI edit"

"""Composition schema v1 — the single source of truth (`project.json`).

The UI edits it, the LLM (M5) proposes JSON Patches to it, the renderer executes it.
Timeline: integer ms, 0 == clip.in_ms on the clip's source. Captions, narration, overlays and
asset audio tracks are all positioned on this timeline.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationError, model_validator

from studio.schema.audio import AudioMix, Ducking, Music
from studio.schema.base import AudioLabel, Id, Ms, Strict
from studio.schema.captions import Captions
from studio.schema.hooks import Hooks, Transition
from studio.schema.layout import Layout, SourceCleanup
from studio.schema.overlays import Meme, Overlay
from studio.schema.roster import Privacy, Roster

SCHEMA_VERSION = 1


class ProjectMeta(Strict):
    id: Id
    title: str = ""


class Output(Strict):
    width: Literal[1080] = 1080
    height: Literal[1920] = 1920
    fps: int = Field(30, ge=1, le=120, description="= source fps (30 or 60)")
    codec: Literal["h264"] = "h264"
    crf_or_cq: int = Field(20, ge=0, le=51)
    audio_bitrate_kbps: int = Field(256, ge=64, le=512)


class SourceAudioTrackLabel(Strict):
    index: int = Field(ge=0, description="absolute container stream index")
    label: AudioLabel


class Source(Strict):
    id: Id
    media_id: Id | None = None
    path: str | None = Field(None, description="headless: video path relative to project.json")
    role: Literal["my_pov", "teammate_pov"] = "my_pov"
    sync_offset_ms: int = Field(
        0, description="this source's time - the main (clip) source's time at the same moment")
    audio_tracks: list[SourceAudioTrackLabel] = Field(default_factory=list)
    cleanup: SourceCleanup = SourceCleanup()

    @model_validator(mode="after")
    def _ref(self) -> Source:
        if self.media_id is None and self.path is None:
            raise ValueError(f"source {self.id}: needs media_id or path")
        return self


class Clip(Strict):
    source_id: Id
    in_ms: Ms
    out_ms: Ms

    @property
    def duration_ms(self) -> int:
        return self.out_ms - self.in_ms

    @model_validator(mode="after")
    def _order(self) -> Clip:
        if self.out_ms <= self.in_ms:
            raise ValueError("clip.out_ms must be > clip.in_ms")
        return self


class Narration(Strict):
    """The TTS narration that produced audio track `track_id` (rule: store voice/rate/text)."""

    text: str
    provider: str = "edge"
    voice: str = "en-IN-PrabhatNeural"
    rate: str = Field("+0%", pattern=r"^[+-]\d{1,3}%$")
    track_id: Id | None = None
    duration_ms: Ms | None = None


class TitleBar(Strict):
    text: str | None = None
    style: Literal["default"] = "default"


class HookVariant(Strict):
    """An alternative version of the same Short (M6, F7): rendering it swaps in these hooks (and
    title text) and, when set, its own POV layout, music and memes. Same clip and captions; every
    other overlay is the Short's. Unset = the Short's own (`with_variant`)."""

    id: Id
    name: str = Field(min_length=1, max_length=40)
    hooks: Hooks
    title_text: str | None = Field(None, description="None = keep the Short's title bar text")
    layout: Layout | None = Field(None, description="F7: None = the Short's layout (POV, cuts)")
    music_mode: Literal["keep", "set", "off"] = Field(
        "keep", description="F7: keep = the Short's music, set = `music`, off = no music")
    music: Music | None = Field(None, description="F7: the music when music_mode is set")
    memes: list[Meme] | None = Field(
        None, description="F7: None = the Short's memes; a list replaces them ([] = no memes)")
    ducking: Ducking | None = Field(
        None, description="D-068: None = the Short's music levels / ducking; set = these instead")

    @model_validator(mode="after")
    def _music(self) -> HookVariant:
        if (self.music_mode == "set") != (self.music is not None):
            raise ValueError(f"variant {self.name!r}: music_mode 'set' goes with music (and "
                             "only it)")
        return self

    def changes(self) -> list[str]:
        """What it changes besides the hooks, in words."""
        out = []
        if self.layout is not None:
            out.append("POV")
        if self.music_mode != "keep":
            out.append("music" if self.music_mode == "set" else "no music")
        if self.memes is not None:
            out.append(f"{len(self.memes)} meme(s)" if self.memes else "no memes")
        if self.ducking is not None:
            out.append("music levels")
        return out


class Branding(Strict):
    logo_asset_id: Id | None = None
    logo_path: str | None = None
    position: Literal["top_left", "top_right", "bottom_left", "bottom_right"] = "top_right"
    opacity: float = Field(0.8, ge=0, le=1)
    size_px: int = Field(140, ge=40, le=400, description="logo width on the 1080 canvas")
    handle: str | None = Field(None, max_length=40, description="@channel shown under the logo")


class ProfanityFilter(Strict):
    """Strong swear words (built-in list + extra_words): masked in on-screen text (f***) and/or
    silenced in the transcribed voice tracks, using the captions' word times."""

    mask_text: bool = False
    bleep: Literal["off", "mute", "tone"] = "off"
    extra_words: list[str] = Field(default_factory=list, max_length=200)


class MemeStyle(Strict):
    """How new memes start (presets set it; the Memes step uses it)."""

    enter: Literal["none", "pop", "fade", "slide_up", "bounce"] = "pop"
    motion: Literal["none", "bob", "shake", "pulse"] = "none"
    scale: float = Field(0.6, gt=0, le=2)


class Intro(Strict):
    """Drawn over the first moments of the gameplay (no extra time before the action: Shorts
    lose viewers in the first second). player_cards: the roster slides in; title_slam: the
    title (or `text`) slams in."""

    style: Literal["none", "player_cards", "title_slam"] = "none"
    duration_ms: int = Field(1800, ge=800, le=4000)
    text: str | None = Field(None, max_length=40)


class Outro(Strict):
    """Drawn over the last moments: logo + @handle + a line (e.g. "follow for more")."""

    style: Literal["none", "follow_card"] = "none"
    duration_ms: int = Field(2000, ge=800, le=4000)
    text: str = Field("Follow for more", max_length=40)


class PublishInfo(Strict):
    """Saved upload details (the app never uploads). None = use the generated draft."""

    title: str | None = Field(None, max_length=100)
    description: str | None = Field(None, max_length=5000)
    tags: list[str] | None = None
    cover_ms: Ms | None = Field(None, description="output time of the frame to pick as cover")


class Composition(Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    project: ProjectMeta
    output: Output = Output()
    sources: list[Source] = Field(min_length=1)
    clip: Clip
    layout: Layout = Layout()
    audio: AudioMix = AudioMix()
    captions: Captions = Captions()
    narration: Narration | None = None
    roster: Roster = Roster()
    privacy: Privacy = Privacy()
    overlays: list[Overlay] = Field(default_factory=list)
    hooks: Hooks = Hooks()
    variants: list[HookVariant] = Field(default_factory=list, description="at most 6")
    title_bar: TitleBar = TitleBar()
    branding: Branding = Branding()
    profanity: ProfanityFilter = ProfanityFilter()
    publish: PublishInfo = PublishInfo()
    transition: Transition = Transition()
    meme_defaults: MemeStyle = MemeStyle()
    intro: Intro = Intro()
    outro: Outro = Outro()

    def _check_pov_cuts(self, src_ids: list[str], dur: int) -> None:
        """Sorted, inside the clip, known sources, each piece ≥ 2.5 s, no cut to the POV
        already showing (validated for every layout; only single-POV layouts use them)."""
        from studio.schema.layout import POV_CUT_MIN_SEGMENT_MS as MIN

        cuts = self.layout.pov_cuts
        ids = [x.id for x in cuts]
        if len(set(ids)) != len(ids):
            raise ValueError("layout.pov_cuts: duplicate ids")
        prev_t, showing = 0, self.clip.source_id
        for i, x in enumerate(cuts):
            if x.source_id not in src_ids:
                raise ValueError(f"POV cut {x.id}: unknown source {x.source_id!r}")
            if x.at_ms >= dur:
                raise ValueError(f"POV cut {x.id} at {x.at_ms} ms is not inside the clip "
                                 f"({dur} ms)")
            if i and x.at_ms <= cuts[i - 1].at_ms:
                raise ValueError("layout.pov_cuts must be in time order, one per moment")
            if x.source_id == showing:
                raise ValueError(f"POV cut {x.id}: that POV is already showing")
            if (i or x.at_ms > 0) and x.at_ms - prev_t < MIN:
                raise ValueError(f"POV cut {x.id}: pieces must be at least {MIN / 1000:g} s "
                                 f"({x.at_ms - prev_t} ms after the previous switch)")
            prev_t, showing = x.at_ms, x.source_id
        if cuts and dur - prev_t < MIN:
            raise ValueError(f"POV cut {cuts[-1].id}: the last piece must be at least "
                             f"{MIN / 1000:g} s ({dur - prev_t} ms before the clip ends)")

    @model_validator(mode="after")
    def _cross_refs(self) -> Composition:
        src_ids = [s.id for s in self.sources]
        if len(set(src_ids)) != len(src_ids):
            raise ValueError("duplicate source ids")
        if self.clip.source_id not in src_ids:
            raise ValueError(f"clip.source_id {self.clip.source_id!r} is not a source")
        track_ids = [t.id for t in self.audio.tracks]
        if len(set(track_ids)) != len(track_ids):
            raise ValueError("duplicate audio track ids")
        for t in self.audio.tracks:
            if t.source_id is not None and t.source_id not in src_ids:
                raise ValueError(f"audio track {t.id}: unknown source {t.source_id!r}")
        players = {p.player_id for p in self.roster.players}
        dur = self.clip.duration_ms
        for seg in self.captions.segments:
            if seg.speaker_player_id and seg.speaker_player_id not in players:
                raise ValueError(f"caption {seg.id}: speaker not in roster")
            if seg.start_ms >= dur:
                raise ValueError(f"caption {seg.id} starts after the clip ends ({dur} ms)")
        for tid in self.captions.transcript_track_ids:
            if tid not in track_ids:
                raise ValueError(f"captions.transcript_track_ids: unknown track {tid!r}")
        if self.narration and self.narration.track_id and self.narration.track_id not in track_ids:
            raise ValueError("narration.track_id is not an audio track")
        if self.layout.type == "dual_pov":
            sid = self.layout.dual.second_source_id
            if sid is None or sid not in src_ids:
                raise ValueError("dual_pov: choose the second POV (layout.dual.second_source_id)")
            if sid == self.clip.source_id:
                raise ValueError("dual_pov: the second POV must be a different source")
        self._check_pov_cuts(src_ids, dur)
        for h in [self.hooks, *(v.hooks for v in self.variants)]:
            for rp in h.replays:
                if rp.source_id is not None and rp.source_id not in src_ids:
                    raise ValueError(f"replay {rp.id}: unknown source {rp.source_id!r}")
        lb = self.layout.dual.labels
        for pid in (lb.main_player_id, lb.second_player_id):
            if pid and pid not in players:
                raise ValueError("layout.dual.labels: player not in roster")
        for o in self.overlays:
            if getattr(o, "player_id", None) and o.player_id not in players:
                raise ValueError(f"overlay {o.id}: player not in roster")
            if getattr(o, "sender_player_id", None) and o.sender_player_id not in players:
                raise ValueError(f"chat card {o.id}: sender not in roster")
            if o.start_ms >= dur:
                raise ValueError(f"overlay {o.id} starts after the clip ends ({dur} ms)")
        ov_ids = [o.id for o in self.overlays]
        if len(set(ov_ids)) != len(ov_ids):
            raise ValueError("duplicate overlay ids")
        self.hooks.check_within(dur)
        if len(self.variants) > 6:
            raise ValueError("at most 6 hook variants")
        v_ids = [v.id for v in self.variants]
        if len(set(v_ids)) != len(v_ids):
            raise ValueError("duplicate variant ids")
        for v in self.variants:
            try:
                v.hooks.check_within(dur)
                if v.changes():  # F7: its POV / music / memes, checked as rendered
                    try:
                        Composition.model_validate(
                            self.with_variant(v.id).model_dump(mode="json"))
                    except ValidationError as e:
                        raise ValueError("; ".join(x["msg"].removeprefix("Value error, ")
                                                   for x in e.errors())) from None
            except ValueError as e:
                raise ValueError(f"variant {v.name!r}: {e}") from e
        return self

    def with_variant(self, variant_id: str | None) -> Composition:
        """This Short as rendered for one hook variant (None = as edited)."""
        if variant_id is None:
            return self
        v = next((x for x in self.variants if x.id == variant_id), None)
        if v is None:
            raise ValueError(f"no variant {variant_id!r}")
        tb = self.title_bar if v.title_text is None else self.title_bar.model_copy(
            update={"text": v.title_text or None})
        upd: dict = {"hooks": v.hooks, "title_bar": tb, "variants": []}
        if v.layout is not None:
            upd["layout"] = v.layout
        aud: dict = {}
        if v.music_mode != "keep":
            aud["music"] = v.music
        if v.ducking is not None:
            aud["ducking"] = v.ducking
        if aud:
            upd["audio"] = self.audio.model_copy(update=aud)
        if v.memes is not None:  # the Short's memes are replaced (where the first one was);
            # other overlays stay as they are
            at = next((i for i, o in enumerate(self.overlays) if o.type == "meme"),
                      len(self.overlays))
            rest = [o for o in self.overlays if o.type != "meme"]
            k = sum(1 for o in self.overlays[:at] if o.type != "meme")
            upd["overlays"] = rest[:k] + list(v.memes) + rest[k:]
        return self.model_copy(update=upd)

    def promote(self, variant_id: str, *, keep_previous: bool = True) -> Composition:
        """F7: the variant becomes the main edit. The other variants stay; with `keep_previous`
        the edit it replaces is kept as a variant ("Previous main"), so promoting is reversible
        (the API also snapshots a version first). Validated."""
        v = next((x for x in self.variants if x.id == variant_id), None)
        if v is None:
            raise ValueError(f"no variant {variant_id!r}")
        doc = self.with_variant(variant_id).model_dump(mode="json")
        rest = [x for x in self.variants if x.id != variant_id]
        if keep_previous:
            ids = {x.id for x in rest}
            pid = next(f"v_prev{i or ''}" for i in range(100) if f"v_prev{i or ''}" not in ids)
            prev = HookVariant(
                id=pid, name="Previous main", hooks=self.hooks,
                title_text=self.title_bar.text or "", layout=self.layout,
                music_mode="set" if self.audio.music else "off", music=self.audio.music,
                memes=[o for o in self.overlays if o.type == "meme"],
                ducking=self.audio.ducking)
            rest = [prev, *rest][:6]
        doc["variants"] = [x.model_dump(mode="json") for x in rest]
        return Composition.model_validate(doc)

    def source(self, source_id: str) -> Source:
        return next(s for s in self.sources if s.id == source_id)

    @property
    def duration_ms(self) -> int:
        """Output duration (after cold open, freezes, replays, speed ramps)."""
        from studio.timeline import build_edit_list

        return build_edit_list(self).duration_ms

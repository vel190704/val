"""Audio mix description (rendered by FFmpeg: gain, fades, ducking, loudness normalisation)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from studio.schema.base import AudioLabel, Id, Ms, Strict

TrackKind = Literal["source", "narration", "sfx", "speaker"]


class AudioTrack(Strict):
    """`source`: an audio stream of a video source (needs source_id + stream_index).
    `speaker`: one person's comms file (e.g. a Discord recorder bot), label `player:<id>`;
    synced like a POV: file time = main source time + sync_offset_ms. It follows the edit list
    (teasers/replays) like source audio.
    Other kinds (narration, sfx) reference an audio asset placed at `start_ms` (clip time)."""

    id: Id
    kind: TrackKind = "source"
    source_id: Id | None = None
    stream_index: int | None = Field(None, ge=0, description="absolute container stream index")
    asset_id: Id | None = None
    path: str | None = Field(None, description="headless: file path relative to project.json")
    label: AudioLabel | None = Field(None, description="what this track is; drives ducking")
    start_ms: Ms = Field(0, description="timeline position (narration/sfx tracks)")
    sync_offset_ms: int = Field(0, description="speaker tracks: file time - main source time")
    gain_db: float = Field(0.0, ge=-60, le=24)
    mute: bool = False
    fade_in_ms: Ms = 0
    fade_out_ms: Ms = 0

    @model_validator(mode="after")
    def _refs(self) -> AudioTrack:
        if self.kind == "source":
            if self.source_id is None or self.stream_index is None:
                raise ValueError(f"track {self.id}: source tracks need source_id + stream_index")
        elif self.asset_id is None and self.path is None:
            raise ValueError(f"track {self.id}: {self.kind} tracks need asset_id or path")
        return self


class MusicDrop(Strict):
    """F6: the music cuts out (comedic drop / silence before a punchline). Clip time like the
    overlays, so it follows the edit list; the render mutes the music track there (mix
    `mute_ranges`), the preview the same (`musicDropRanges`)."""

    start_ms: Ms
    end_ms: Ms

    @model_validator(mode="after")
    def _span(self) -> MusicDrop:
        if not 100 <= self.end_ms - self.start_ms <= 4000:
            raise ValueError("a music drop lasts 0.1–4 s")
        return self


class Music(Strict):
    asset_id: Id | None = None
    path: str | None = None
    start_ms: Ms = 0
    source_offset_ms: Ms = Field(0, description="skip this much of the music file")
    loop: bool = True
    fade_in_ms: Ms = 500
    fade_out_ms: Ms = 1500
    licence_note: str | None = None
    bpm: float | None = Field(None, ge=0, le=400, description="from the beat analysis (C)")
    beat_offset_ms: Ms | None = Field(None, description="file time of the first beat")
    drops: list[MusicDrop] = Field(default_factory=list, description="F6: music silent here")
    end_ms: Ms | None = Field(
        None, description="D-068: clip time where the music stops (its fade-out ends here); "
        "None = it plays to the end of the Short")

    @model_validator(mode="after")
    def _ref(self) -> Music:
        if self.asset_id is None and self.path is None:
            raise ValueError("music needs asset_id or path")
        if self.end_ms is not None and self.end_ms <= self.start_ms:
            raise ValueError(f"music end ({self.end_ms} ms) must be after its start "
                             f"({self.start_ms} ms)")
        return self


class Ducking(Strict):
    enabled: bool = True
    duck_under: list[str] = Field(
        default_factory=lambda: ["narration", "voice_chat"],
        description="track kinds or labels whose signal ducks the music",
    )
    music_gain_ducked: float = Field(0.15, ge=0, le=1)
    music_gain_normal: float = Field(0.45, ge=0, le=1)
    attack_ms: int = Field(20, ge=1, le=2000)
    release_ms: int = Field(400, ge=1, le=5000)


class Loudness(Strict):
    enabled: bool = True
    target_lufs: float = Field(-14.0, ge=-40, le=-5)
    true_peak_db: float = Field(-1.0, ge=-9, le=0)


class AudioMix(Strict):
    tracks: list[AudioTrack] = Field(default_factory=list)
    music: Music | None = None
    ducking: Ducking = Ducking()
    loudness: Loudness = Loudness()
    master_fade_in_ms: Ms = 0
    master_fade_out_ms: Ms = 250

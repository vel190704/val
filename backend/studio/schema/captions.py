"""Captions: timed segments with optional word timings + a style preset with overrides."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from studio.schema.base import Color, Id, Ms, Strict

PresetName = Literal["gold_omen_clean", "purple_outline_bold"]


class Word(Strict):
    w: str
    s: Ms
    e: Ms
    emph: bool = False
    p: float | None = Field(None, ge=0, le=1, description="ASR confidence, if known")


class CaptionSegment(Strict):
    id: Id
    start_ms: Ms
    end_ms: Ms
    text: str
    words: list[Word] = Field(default_factory=list)
    speaker_player_id: Id | None = None
    uncertain: bool = Field(False, description="low ASR confidence: creator should check")

    @model_validator(mode="after")
    def _order(self) -> CaptionSegment:
        if self.end_ms <= self.start_ms:
            raise ValueError(f"caption {self.id}: end_ms must be > start_ms")
        return self


class StyleOverrides(Strict):
    """Every field is optional: None means "use the preset's value"."""

    size: Literal["S", "M", "L"] | None = None
    font_px: int | None = Field(None, ge=20, le=200)
    fill: Color | None = None
    outline: Color | None = None
    outline_px: int | None = Field(None, ge=0, le=30)
    shadow: bool | None = None
    position: Literal["lower_third", "center", "upper_third"] | None = None
    y_offset_px: int | None = Field(None, ge=-800, le=800)
    animation: Literal["none", "pop", "bounce", "fade"] | None = None
    highlight_color: Color | None = None
    uppercase: bool | None = None


class Captions(Strict):
    enabled: bool = True
    source: Literal["transcript", "tts_script", "manual"] = "transcript"
    style_preset: PresetName = "gold_omen_clean"
    style_overrides: StyleOverrides = StyleOverrides()
    segments: list[CaptionSegment] = Field(default_factory=list)
    transcript_track_ids: list[Id] = Field(
        default_factory=list, description="audio track ids the transcript was made from")
    language: str | None = None
    speaker_labels: bool = Field(
        True, description="show agent portrait + username above lines that have a speaker")

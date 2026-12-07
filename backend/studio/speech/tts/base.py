"""TTS provider interface. Every generated file gets a sidecar JSON with text/voice/rate
(product rule: store the voice, rate and text with every generated file)."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path

from pydantic import BaseModel, Field


class TtsWord(BaseModel):
    w: str
    s: int  # ms from the start of the generated audio
    e: int


class TtsVoice(BaseModel):
    id: str
    name: str
    locale: str
    gender: str | None = None


class TtsResult(BaseModel):
    path: str
    provider: str
    voice: str
    rate: str
    text: str
    duration_ms: int
    words: list[TtsWord] = Field(default_factory=list, description="empty if unknown")

    def write_sidecar(self) -> Path:
        p = Path(self.path).with_suffix(".json")
        p.write_text(json.dumps(self.model_dump(), indent=2, ensure_ascii=False))
        return p


class TtsError(RuntimeError):
    pass


class TTSProvider(ABC):
    name: str

    @abstractmethod
    def voices(self) -> list[TtsVoice]: ...

    @abstractmethod
    def synthesize(self, text: str, voice: str, rate: str, out_path: Path) -> TtsResult:
        """Write a WAV (48 kHz mono PCM) to out_path and return its metadata."""


def rate_to_percent(rate: str) -> int:
    """'+10%' -> 10, '-25%' -> -25."""
    return int(rate.strip().rstrip("%"))

"""Timeline overlays, a discriminated union on `type`, positioned on the clip timeline and
mapped to output time through the edit list. M2 renders meme, sfx and zoom_punch; player_dialogue
and chat_card arrive in M3/M4. Time-changing hooks (freeze, replay) live in `hooks.py`."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from studio.schema.base import Id, Ms, Strict, Unit


class _Timed(Strict):
    id: Id
    start_ms: Ms
    end_ms: Ms

    @model_validator(mode="after")
    def _order(self):  # noqa: ANN202
        if self.end_ms <= self.start_ms:
            raise ValueError(f"overlay {self.id}: end_ms must be > start_ms")
        return self


class PlayerDialogue(_Timed):
    """Agent portrait + in-game username + the line (never a real photo, rule 2)."""

    type: Literal["player_dialogue"] = "player_dialogue"
    player_id: Id
    text: str
    caption_segment_id: Id | None = None
    position: Literal["top", "middle", "bottom"] = "top"


class ChatCard(_Timed):
    type: Literal["chat_card"] = "chat_card"
    sender_username: str
    message: str
    channel: Literal["team", "all", "party"] = "team"
    highlight: bool = True


class _AssetRef(Strict):
    asset_id: Id | None = None
    path: str | None = Field(None, description="headless: file path relative to project.json")

    @model_validator(mode="after")
    def _ref(self):  # noqa: ANN202
        if self.asset_id is None and self.path is None:
            raise ValueError("needs asset_id or path")
        return self


class Meme(_AssetRef, _Timed):
    """An image/GIF/short video on top of the gameplay (x/y = centre, scale = width / canvas)."""

    type: Literal["meme"] = "meme"
    x: Unit = 0.5
    y: Unit = 0.35
    scale: float = Field(0.6, gt=0, le=2)
    rotation_deg: float = Field(0, ge=-45, le=45)
    enter: Literal["none", "pop", "fade", "slide_up"] = "pop"
    muted: bool = Field(True, description="video memes: play their own audio? (mixed by FFmpeg)")


class Sfx(_AssetRef, _Timed):
    """A sound effect starting at start_ms (end_ms bounds it; shorter files just end)."""

    type: Literal["sfx"] = "sfx"
    gain_db: float = Field(0.0, ge=-60, le=24)


class ZoomPunch(_Timed):
    type: Literal["zoom_punch"] = "zoom_punch"
    center_x: Unit = 0.5
    center_y: Unit = 0.5
    zoom: float = Field(1.4, ge=1, le=4)
    ease_ms: int = Field(120, ge=0, le=2000)


Overlay = Annotated[
    PlayerDialogue | ChatCard | Meme | Sfx | ZoomPunch,
    Field(discriminator="type"),
]

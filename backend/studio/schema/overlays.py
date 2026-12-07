"""Timeline overlays, a discriminated union on `type`. M1 renders none of these; the types are
defined now so M2–M4 extend behaviour without changing the schema shape."""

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


class Meme(_Timed):
    type: Literal["meme"] = "meme"
    asset_id: Id
    x: Unit = 0.5
    y: Unit = 0.35
    scale: float = Field(0.6, gt=0, le=2)


class Sfx(_Timed):
    type: Literal["sfx"] = "sfx"
    asset_id: Id
    gain_db: float = Field(0.0, ge=-60, le=24)


class FreezeFrame(_Timed):
    type: Literal["freeze_frame"] = "freeze_frame"
    label: str | None = Field(None, description='e.g. "wait for it…"')


class ZoomPunch(_Timed):
    type: Literal["zoom_punch"] = "zoom_punch"
    center_x: Unit = 0.5
    center_y: Unit = 0.5
    zoom: float = Field(1.4, ge=1, le=4)
    ease_ms: int = Field(120, ge=0, le=2000)


class Replay(_Timed):
    type: Literal["replay"] = "replay"
    from_ms: Ms
    to_ms: Ms
    speed: float = Field(0.5, gt=0, le=4)


Overlay = Annotated[
    PlayerDialogue | ChatCard | Meme | Sfx | FreezeFrame | ZoomPunch | Replay,
    Field(discriminator="type"),
]

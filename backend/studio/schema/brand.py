"""Brand kit: channel-wide defaults applied to new projects (and on demand to existing ones).
H4: several named kits = brand profiles (one per channel); the active one is the default."""

from __future__ import annotations

from pydantic import Field

from studio.schema.base import Color, Id, Strict
from studio.schema.captions import PresetName, StyleOverrides
from studio.schema.hooks import Transition
from studio.schema.project import Branding, Intro, Outro, TitleBar


class BrandKit(Strict):
    name: str = Field("Default", min_length=1, max_length=40)
    branding: Branding = Branding()  # logo_asset_id = a library item of kind "logo"
    caption_preset: PresetName = "gold_omen_clean"
    caption_overrides: StyleOverrides = StyleOverrides()
    title_bar_style: TitleBar = TitleBar()
    music_asset_id: Id | None = Field(None, description="default music (library item)")
    loop_ending: bool = False
    # H4: the channel's colours (quick picks in colour fields), its intro / outro templates and
    # transition; None = leave the project's own
    palette: list[Color] = Field(default_factory=list, max_length=6)
    intro: Intro | None = None
    outro: Outro | None = None
    transition: Transition | None = None

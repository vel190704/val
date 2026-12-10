"""Brand kit: channel-wide defaults applied to new projects (and on demand to existing ones)."""

from __future__ import annotations

from pydantic import Field

from studio.schema.base import Id, Strict
from studio.schema.captions import PresetName, StyleOverrides
from studio.schema.project import Branding, TitleBar


class BrandKit(Strict):
    branding: Branding = Branding()  # logo_asset_id = a library item of kind "logo"
    caption_preset: PresetName = "gold_omen_clean"
    caption_overrides: StyleOverrides = StyleOverrides()
    title_bar_style: TitleBar = TitleBar()
    music_asset_id: Id | None = Field(None, description="default music (library item)")
    loop_ending: bool = False

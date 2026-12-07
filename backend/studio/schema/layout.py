"""Base-layer layout (rendered by FFmpeg, previewed with CSS in the browser)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from studio.schema.base import Strict, Unit


class CropParams(Strict):
    center_x: Unit = 0.5  # crosshair is at the frame centre in VALORANT
    center_y: Unit = 0.5
    zoom: float = Field(1.0, ge=1.0, le=4.0, description="1.0 = full source height")


class BlurFillParams(Strict):
    blur: float = Field(30, ge=0, le=100, description="background blur sigma at 1080 wide")
    panel_scale: float = Field(1.0, ge=0.5, le=2.5, description="1.0 = source fits 1080 wide")
    panel_y: Unit = Field(0.5, description="vertical centre of the gameplay panel")
    dim: Unit = Field(0.25, description="darken the blurred background (0 = none)")


class Layout(Strict):
    # M2 adds "hud_remix", M3 adds "dual_stack" / "pip"
    type: Literal["center_crop", "blurred_fill"] = "center_crop"
    crop: CropParams = CropParams()
    blur_fill: BlurFillParams = BlurFillParams()

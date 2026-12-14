"""Base-layer layout (rendered by FFmpeg, previewed with CSS in the browser)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from studio.schema.base import Color, Id, Ms, Strict, Unit


class Insets(Strict):
    """Edges cut off a recording (fractions of its width/height): black borders, a player's
    control bar at the very bottom, a stats overlay at the top."""

    left: float = Field(0, ge=0, le=0.4)
    top: float = Field(0, ge=0, le=0.4)
    right: float = Field(0, ge=0, le=0.4)
    bottom: float = Field(0, ge=0, le=0.4)


class Band(Strict):
    """A horizontal band removed from inside the frame; the rows above and below are joined.
    Used for an overlay that sits between the gameplay and the HUD (VALORANT's replay bar),
    so the HUD below it survives."""

    y0: Unit
    y1: Unit

    @model_validator(mode="after")
    def _order(self) -> Band:
        if not 0.01 <= self.y1 - self.y0 <= 0.3:
            raise ValueError("cut band: y1 must be 1–30 % of the height below y0")
        return self


class SourceCleanup(Strict):
    """Applied to a recording before any layout: the layouts see the cleaned frame."""

    trim: Insets = Insets()
    cut_band: Band | None = None


class CropParams(Strict):
    center_x: Unit = 0.5  # crosshair is at the frame centre in VALORANT
    center_y: Unit = 0.5
    zoom: float = Field(1.0, ge=1.0, le=4.0, description="1.0 = full source height")


class BlurFillParams(Strict):
    blur: float = Field(30, ge=0, le=100, description="background blur sigma at 1080 wide")
    panel_scale: float = Field(1.0, ge=0.5, le=2.5, description="1.0 = source fits 1080 wide")
    panel_y: Unit = Field(0.5, description="vertical centre of the gameplay panel")
    dim: Unit = Field(0.25, description="darken the blurred background (0 = none)")


class HudPanel(Strict):
    """A rectangle of the source frame (e.g. the killfeed) floated onto the 9:16 canvas.
    src_*: fraction of the source frame. dst_x/dst_y: panel centre as a fraction of the canvas;
    dst_w: panel width as a fraction of the canvas width (height follows the source aspect)."""

    id: Id
    name: str = ""
    src_x: Unit
    src_y: Unit
    src_w: float = Field(gt=0.01, le=1)
    src_h: float = Field(gt=0.01, le=1)
    dst_x: Unit = 0.5
    dst_y: Unit = 0.2
    dst_w: float = Field(0.8, ge=0.1, le=1)
    border_px: int = Field(4, ge=0, le=20)
    border_color: Color = "#FFFFFF"
    enabled: bool = True


def _default_panels() -> list[HudPanel]:
    # VALORANT 16:9 HUD at default settings: killfeed top-right, minimap top-left
    return [HudPanel(id="killfeed", name="Killfeed", src_x=0.70, src_y=0.08, src_w=0.29,
                     src_h=0.22, dst_x=0.5, dst_y=0.17, dst_w=0.86)]


class HudRemix(Strict):
    background: Literal["center_crop", "blurred_fill"] = "center_crop"
    panels: list[HudPanel] = Field(default_factory=_default_panels)


class PipBox(Strict):
    """The inset POV in picture-in-picture: centre (fractions of the canvas) + width."""

    x: Unit = 0.72
    y: Unit = 0.24
    w: float = Field(0.42, ge=0.15, le=0.9, description="inset width / canvas width")
    border_px: int = Field(6, ge=0, le=20)
    border_color: Color = "#FFFFFF"
    radius_px: int = Field(0, ge=0, le=120, description="rounded corners of the inset")


class PovLabels(Strict):
    """A name tag on each POV: a roster player (agent portrait + in-game name, privacy rules
    apply) and/or a short text, e.g. "Me" (rule 2: never a real photo)."""

    enabled: bool = False
    main_player_id: Id | None = None
    second_player_id: Id | None = None
    main_text: str | None = Field(None, max_length=40, description="shown instead of the name")
    second_text: str | None = Field(None, max_length=40)


class DualPov(Strict):
    """Two POVs on one canvas. `second_source_id` must be another source (role teammate_pov);
    its picture is synced through that source's `sync_offset_ms`."""

    arrangement: Literal["top_bottom", "pip"] = "top_bottom"
    second_source_id: Id | None = None
    swap: bool = Field(False, description="top_bottom: teammate on top; pip: teammate full")
    split: float = Field(0.5, ge=0.25, le=0.75, description="top_bottom: height share of the top")
    main_crop: CropParams = CropParams()
    second_crop: CropParams = CropParams()
    pip: PipBox = PipBox()
    separator_px: int = Field(0, ge=0, le=24, description="top_bottom: line between the POVs")
    separator_color: Color = "#FFFFFF"
    labels: PovLabels = PovLabels()


POV_CUT_MIN_SEGMENT_MS = 2500


class PovCut(Strict):
    """From `at_ms` (clip time) the single-POV layout shows `source_id`, until the next cut. Before
    the first cut it shows the clip's own source. Ignored by `dual_pov` (F4b, D-048)."""

    id: Id
    at_ms: Ms
    source_id: Id


class Layout(Strict):
    # M2 adds "hud_remix", M3 adds "dual_stack" / "pip"
    type: Literal["center_crop", "blurred_fill", "hud_remix", "dual_pov"] = "center_crop"
    crop: CropParams = CropParams()
    blur_fill: BlurFillParams = BlurFillParams()
    hud: HudRemix = HudRemix()
    dual: DualPov = DualPov()
    pov_cuts: list[PovCut] = Field(
        default_factory=list, description="mid-clip POV switches for single-POV layouts")

"""Hook tools that change *time*: cold-open teaser, freeze frames, instant replays, speed ramps,
loop-friendly ending.

Everything is authored on the clip timeline (0 = clip.in_ms), like captions and overlays.
`studio.timeline.build_edit_list` turns these into the output timeline: an ordered list of
pieces, each showing a clip range at some speed (0 = frozen frame). Captions, overlays and asset
audio are mapped from clip time to output time through the main pass; teasers and replays
re-show the picture/source audio only.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from studio.schema.base import Id, Ms, Strict


class ColdOpen(Strict):
    """Show the payoff first (a short teaser), flash, then play the clip from the start."""

    from_ms: Ms
    to_ms: Ms
    speed: float = Field(1.0, ge=0.25, le=2)
    label: str | None = Field(None, max_length=40, description='e.g. "wait for it…"')

    @model_validator(mode="after")
    def _len(self) -> ColdOpen:
        if not 300 <= self.to_ms - self.from_ms <= 6000:
            raise ValueError("cold_open: teaser must be 0.3–6 s long")
        return self


class FreezeFrame(Strict):
    """Hold the frame at `at_ms` for `hold_ms` (source audio silent while frozen)."""

    id: Id
    at_ms: Ms
    hold_ms: int = Field(1200, ge=200, le=5000)
    label: str | None = Field("wait for it…", max_length=40)


class Replay(Strict):
    """Right after `to_ms`, play [from_ms, to_ms] again (slowed by default)."""

    id: Id
    from_ms: Ms
    to_ms: Ms
    speed: float = Field(0.5, ge=0.25, le=1)
    label: str | None = Field("REPLAY", max_length=40)
    source_id: Id | None = Field(None, description="G2: replay from this POV (another angle); "
                                 "None = the picture as it was")

    @model_validator(mode="after")
    def _len(self) -> Replay:
        if not 200 <= self.to_ms - self.from_ms <= 8000:
            raise ValueError(f"replay {self.id}: range must be 0.2–8 s long")
        return self


class SpeedRamp(Strict):
    """Play [from_ms, to_ms] at `speed` (0.25 = slow motion, 2 = fast forward)."""

    id: Id
    from_ms: Ms
    to_ms: Ms
    speed: float = Field(0.5, ge=0.25, le=4)

    @model_validator(mode="after")
    def _len(self) -> SpeedRamp:
        if self.to_ms - self.from_ms < 100:
            raise ValueError(f"speed ramp {self.id}: range must be ≥ 0.1 s")
        return self


class LoopEnding(Strict):
    """Cross-fade the last moment into the first frame so the Short loops seamlessly."""

    enabled: bool = False
    crossfade_ms: int = Field(400, ge=100, le=1500)


class Transition(Strict):
    """At every switch between teaser, main, freeze and replay pieces (phase D). Drawn by the
    Remotion overlay, so preview = render. `cut` = none (the cold-open flash_ms still applies).
    Lives on the Composition (not in Hooks) so hook variants keep it."""

    style: Literal["cut", "flash", "dip", "zoom", "whip"] = "cut"
    duration_ms: int = Field(260, ge=80, le=800)
    sfx_asset_id: Id | None = Field(None, description="a library sfx (whoosh) at each switch")
    sfx_gain_db: float = Field(-6.0, ge=-30, le=12)


class Hooks(Strict):
    cold_open: ColdOpen | None = None
    freeze_frames: list[FreezeFrame] = Field(default_factory=list)
    replays: list[Replay] = Field(default_factory=list)
    speed_ramps: list[SpeedRamp] = Field(default_factory=list)
    loop_ending: LoopEnding = LoopEnding()
    flash_ms: int = Field(120, ge=0, le=500, description="white flash after the cold open")

    @model_validator(mode="after")
    def _no_overlap(self) -> Hooks:
        ramps = sorted(self.speed_ramps, key=lambda r: r.from_ms)
        for a, b in zip(ramps, ramps[1:], strict=False):
            if b.from_ms < a.to_ms:
                raise ValueError(f"speed ramps {a.id} and {b.id} overlap")
        ids = [x.id for x in [*self.freeze_frames, *self.replays, *self.speed_ramps]]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate hook ids")
        return self

    def check_within(self, clip_ms: int) -> None:
        """Every clip-time reference must lie inside the clip."""
        def chk(what: str, t: int) -> None:
            if t > clip_ms:
                raise ValueError(f"{what} ({t} ms) is after the clip end ({clip_ms} ms)")
        if self.cold_open:
            chk("cold_open.to_ms", self.cold_open.to_ms)
        for f in self.freeze_frames:
            if f.at_ms >= clip_ms:
                raise ValueError(f"freeze {f.id} is at/after the clip end ({clip_ms} ms)")
        for r in self.replays:
            chk(f"replay {r.id}", r.to_ms)
        for s in self.speed_ramps:
            chk(f"speed ramp {s.id}", s.to_ms)

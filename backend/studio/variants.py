"""Hook variants (M6): 2–3 alternative openings for the same Short, to A/B on the channel.

Deterministic presets around one "payoff" moment, not AI. The payoff is the strongest highlight
signal inside the clip if a highlights scan exists, else the last caption with an emphasised word,
else 70 % into the clip. The creator edits every variant like normal hooks.
"""

from __future__ import annotations

from studio.schema import Composition
from studio.schema.hooks import ColdOpen, FreezeFrame, Hooks, LoopEnding, Replay
from studio.schema.project import HookVariant


def payoff_ms(c: Composition, moments: list[dict] | None = None) -> tuple[int, str]:
    """(clip time, why) of the moment the variants build around."""
    dur = c.clip.duration_ms
    inside = [m for m in moments or [] if 0 <= m["t_ms"] - c.clip.in_ms < dur]
    if inside:
        best = max(inside, key=lambda m: m["score"])
        return best["t_ms"] - c.clip.in_ms, "strongest highlight signal in the clip"
    for seg in reversed(c.captions.segments):
        emph = [w for w in seg.words if w.emph]
        if emph:
            return emph[0].s, f"emphasised caption word “{emph[0].w}”"
    return int(dur * 0.7), "70 % into the clip (no highlight scan or emphasised caption yet)"


def suggest_variants(c: Composition, moments: list[dict] | None = None
                     ) -> tuple[list[HookVariant], str]:
    dur = c.clip.duration_ms
    t, why = payoff_ms(c, moments)
    t = max(0, min(t, dur - 1))
    loop = LoopEnding(enabled=True)
    out: list[HookVariant] = []

    # 1. teaser of the payoff first
    a, b = max(0, t - 1500), min(dur, t + 1000)
    if b - a >= 300:
        out.append(HookVariant(id="v_cold_open", name="Cold open", hooks=Hooks(
            cold_open=ColdOpen(from_ms=a, to_ms=b, label="wait for it…"), loop_ending=loop)))

    # 2. freeze on the payoff, then a slowed replay of the lead-up
    freezes = [FreezeFrame(id="v_freeze", at_ms=t, hold_ms=1000)] if t >= 200 else []
    ra, rb = max(0, t - 2000), min(dur, t + 500)
    replays = [Replay(id="v_replay", from_ms=ra, to_ms=rb, speed=0.5)] if rb - ra >= 200 else []
    out.append(HookVariant(id="v_freeze_replay", name="Freeze + replay", hooks=Hooks(
        freeze_frames=freezes, replays=replays, loop_ending=loop)))

    # 3. no tricks: the moment as it happened (often best when the comms carry it)
    out.append(HookVariant(id="v_straight", name="Straight", hooks=Hooks(loop_ending=loop)))
    for v in out:
        v.hooks.check_within(dur)
    return out, why

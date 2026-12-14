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


# ---------- G5: variants from the evidence ----------
# Each approach changes how the story is told (what opens, what is seen twice, what is slowed or
# skipped), never only text or a transition. An approach is offered only when the evidence it
# needs is there: no reaction, no reaction-focused cut; nothing funny held strongly, no comedy cut.

ALT_MAX = 4  # suggestions per call, "minimal" included


def _hooks_key(h: dict) -> str:
    import json

    def strip(x):  # noqa: ANN001, ANN202 - ids and labels don't make two hook sets different
        if isinstance(x, dict):
            return {k: strip(v) for k, v in x.items() if k not in ("id", "label")}
        if isinstance(x, list):
            return [strip(v) for v in x]
        return x
    return json.dumps(strip(h), sort_keys=True)


def complexity(h: Hooks) -> int:
    """How many editing effects a hook set has (a loop counts as none)."""
    return (bool(h.cold_open) + len(h.freeze_frames) + len(h.replays) + len(h.speed_ramps))


def from_evidence(c: Composition, cand: dict, ctx, *, comms_scanned: bool,  # noqa: ANN001, C901
                  transcript: bool, alt: dict | None = None, alt_why: str = "",
                  prefer: str | None = None
                  ) -> tuple[list[HookVariant], dict[str, dict], list[str]]:
    """Variants of the current clip with distinct editing approaches, each tied to what the
    evidence says. `alt` = the teammate POV report G2 would replay from (proposal.alt_angle).
    Returns (variants, why per id: reasons / evidence / output length / effects, notes).
    Variants equal to the current hooks, a saved variant or each other are dropped."""
    from studio import story
    from studio.proposal import _title
    from studio.rebase import _hooks as shift_hooks
    from studio.timeline import build_edit_list_from_hooks

    dur = c.clip.duration_ms
    mine = {**cand, "clip": {"in_ms": c.clip.in_ms, "out_ms": c.clip.out_ms, "edges": [
        {"edge": "in", "basis": "evidence", "reason": "your clip"},
        {"edge": "out", "basis": "evidence", "reason": "your clip"}]}}
    plan = story.plan(mine, ctx, main_duration_ms=c.clip.out_ms, comms_scanned=comms_scanned,
                      transcript=transcript)
    notes: list[str] = []
    h = plan.hooks
    if plan.in_ms != c.clip.in_ms:  # the story cut a long clip down: back on this clip's time
        h = shift_hooks(h, plan.in_ms - c.clip.in_ms, dur, [])
        notes.append("the story would cut this clip down; its effects are placed on your clip")
    P = None if ctx.payoff_ms is None else ctx.payoff_ms - c.clip.in_ms
    if P is not None and not 0 <= P < dur:
        P = None
    rel = (lambda t: max(0, min(dur, t - c.clip.in_ms)))  # noqa: E731
    cats = story._cats(ctx)
    funny = story._strong(cats, story.FUNNY | story.FAIL)
    title, title_why, title_ev = _title(ctx)
    loop = h["loop_ending"]
    loop_d = next((d for d in plan.decisions if d.what == "loop"), None)
    loop_why = f"loop {loop_d.decision}: {loop_d.reason}" if loop_d else ""
    out: list[tuple[HookVariant, dict]] = []

    def add(vid: str, name: str, hooks: dict, reasons: list[str], ev: list[str],
            title_text: str | None = None) -> None:
        hk = Hooks.model_validate(hooks)
        hk.check_within(dur)
        v = HookVariant(id=vid, name=name, hooks=hk, title_text=title_text)
        length = build_edit_list_from_hooks(hk, dur).duration_ms
        out.append((v, {"reasons": [r for r in reasons if r], "evidence_ids": sorted(set(ev)),
                        "duration_ms": length, "effects": complexity(hk)}))

    # story: G1's plan on this clip
    used = [d for d in plan.decisions if d.what in ("cold_open", "freeze", "replay",
                                                    "slow_motion", "fast_forward")
            and d.decision != "none"]
    kind = next((d.what for d in used if d.what != "fast_forward"), None)
    label = {"cold_open": "teaser", "freeze": "freeze", "replay": "slow replay",
             "slow_motion": "slow-mo"}.get(kind or "", "as it happened")
    add("v_story", f"Story · {label}", h,
        ([f"{d.decision}: {d.reason}" for d in used] or
         ["no effect is justified by the evidence: the moment plays as it happened"])
        + ([title_why] if title else []) + [loop_why],
        [e for d in used for e in d.evidence_ids] + title_ev, title)

    react = ctx.reaction
    if P is not None:
        pay = f"the payoff at {P / 1000:.1f} s ({ctx.payoff or 'the last salient event'})"
        pay_ev = [e for cat in ctx.categories for e in cat.evidence_ids][:6]
        # reaction-focused: open on the reaction, end on it
        if react and rel(react["end_ms"]) - rel(react["start_ms"]) >= 300:
            a = max(0, rel(react["start_ms"]) - 300)
            b = min(dur, max(a + 1200, rel(react["end_ms"])), a + 4000)
            add("v_reaction", "Reaction first",
                {"cold_open": {"from_ms": a, "to_ms": b}, "loop_ending": {"enabled": False}},
                [f"opens on the reaction ({react.get('kind', 'reaction')}: "
                 f"\"{(react.get('text') or '')[:40]}\"), then the play that caused it",
                 "no loop, so the reaction isn't cut off"],
                list(react.get("evidence_ids") or []))
        # replay-focused: see it twice, from the other angle when that adds something
        a, b = max(0, P - 1800), min(dur, P + 400)
        if b - a >= 200:
            rep = {"id": "v_replay", "from_ms": a, "to_ms": b, "speed": 0.5,
                   "source_id": alt["source_id"] if alt else None}
            if alt:
                add("v_alt_replay", "Other angle replay",
                    {"replays": [rep], "loop_ending": loop},
                    [f"replays {a / 1000:.1f}–{b / 1000:.1f} s at 0.5× from {alt['label']}: "
                     f"{alt_why}", pay], pay_ev)
            elif not h.get("replays"):
                add("v_replay", "Slow replay", {"replays": [rep], "loop_ending": loop},
                    [f"replays {a / 1000:.1f}–{b / 1000:.1f} s at 0.5× after the moment: {pay}"]
                    + ([alt_why] if alt_why else []), pay_ev)
        # comedy: a beat of suspense, then what happened; only for a moment held funny / a fail
        if funny and P >= 400:
            ca, cb = max(0, P - 1200), min(dur, P + 800)
            add("v_comedy", "Comedy",
                {"cold_open": {"from_ms": ca, "to_ms": cb, "label": "wait for it…"}
                 if P >= 2500 and cb - ca >= 300 else None,
                 "freeze_frames": [{"id": "v_freeze", "at_ms": P - 200, "hold_ms": 900}],
                 "loop_ending": loop},
                [f"{funny.label}: {funny.reason}", "freezes just before it goes wrong"
                 + (", after a “wait for it…” teaser" if P >= 2500 else "")],
                funny.evidence_ids)
        # cinematic: slow the payoff itself down
        a, b = max(0, P - 400), min(dur, P + 600)
        if b - a >= 300:
            add("v_cinematic", "Cinematic",
                {"speed_ramps": [{"id": "v_slow", "from_ms": a, "to_ms": b, "speed": 0.4}],
                 "loop_ending": {"enabled": False}},
                [f"{a / 1000:.1f}–{b / 1000:.1f} s at 0.4×: {pay}", "no loop: it ends on its "
                 "own"], pay_ev)
        # hook-first teaser
        a, b = max(0, P - 1200), min(dur, P + 800)
        if P >= 2500 and not h.get("cold_open") and b - a >= 300:
            add("v_teaser", "Teaser first",
                {"cold_open": {"from_ms": a, "to_ms": b, "label": "wait for it…"},
                 "loop_ending": loop},
                [f"plays {a / 1000:.1f}–{b / 1000:.1f} s first: {pay}"], pay_ev)
    else:
        notes.append("no payoff was detected inside the clip, so only the story and minimal "
                     "variants")
    # fast-paced: the story's fast-forwards and the quiet stretches between evidence, nothing else
    ff = [r for r in h.get("speed_ramps") or [] if r["speed"] > 1]
    if ff:
        add("v_fast", "Fast-paced", {"speed_ramps": ff, "loop_ending": {"enabled": True}},
            [d.reason + " → fast-forwarded" for d in plan.decisions if d.what == "fast_forward"]
            + ["no slow-downs; loops back to the start"], [])
    # minimal: as it happened
    add("v_minimal", "Minimal", {"loop_ending": loop},
        ["no effects: the moment as it happened (often best when the comms carry it)", loop_why],
        [])
    minimal = out.pop()

    seen = {_hooks_key(c.hooks.model_dump(mode="json"))} | {
        _hooks_key(v.hooks.model_dump(mode="json")) for v in c.variants}
    keep: list[tuple[HookVariant, dict]] = []
    for v, why in [*out, minimal]:
        k = _hooks_key(v.hooks.model_dump(mode="json"))
        if k in seen:
            notes.append(f"“{v.name}” left out: same hooks as your edit or a saved variant")
            continue
        seen.add(k)
        keep.append((v, why))
    rest = [x for x in keep if x[0].id != "v_minimal"]
    # I3: the approach the creator usually picks goes right after the story (a nudge only)
    i = next((k for k, x in enumerate(rest) if x[0].id == prefer and x[0].id != "v_story"), None)
    if i is not None and i > 1:
        x = rest.pop(i)
        x[1]["reasons"].append("you've usually picked this approach: shown earlier")
        rest.insert(1, x)
    mins = [x for x in keep if x[0].id == "v_minimal"]
    if len(rest) > ALT_MAX - len(mins):
        notes.append("also possible: " + ", ".join(v.name for v, _ in rest[ALT_MAX - len(mins):]))
    keep = rest[:ALT_MAX - len(mins)] + mins
    return [v for v, _ in keep], {v.id: why for v, why in keep}, notes

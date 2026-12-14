"""G1: story construction. A moment candidate (F3) and its context (F5) -> a story plan:
clip boundaries, the sections the footage supports (hook, context, buildup, payoff, reaction,
punchline, ending) and the hook tools that serve them (cold open, freeze, replay, speed ramps,
loop), each decision with its reason. Pure; nothing here changes project.json.

Rules:
- chronology is kept: the only thing shown out of order is a cold-open teaser of the payoff;
- nothing is invented: sections without evidence are left out and listed;
- effects are selective: at most one emphasis (teaser, freeze, replay or slow motion) besides
  fast-forwarding quiet stretches, and each needs a category held at >= 0.4;
- "quiet" = no evidence of any kind (HUD, comms, transcript); when comms weren't scanned that
  is said, since someone may be talking there.
Times: main recording unless named `clip`/relative.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from studio.analysis.context import MomentContext
from studio.schema.hooks import ColdOpen, FreezeFrame, Hooks, LoopEnding, Replay, SpeedRamp
from studio.timeline import build_edit_list_from_hooks

STRONG = 0.4
HYPE = {"clutch", "impressive_gameplay", "unexpected_success", "celebration"}
FAIL = {"embarrassing_failure", "unexpected_outcome"}
TENSE = {"panic", "surprise"}
FUNNY = {"funny_communication", "awkward_silence"}
TARGET_S = {"hype": (12, 35), "comedic": (8, 25), "tense": (10, 30), None: (10, 30)}
MAX_MS = 45000  # longer than this and the clip is cut down to what the story needs
CONTEXT_MS = 20000  # at most this much before the payoff when cutting down
TEASER_AFTER_MS = 6000  # the payoff comes later than this -> a teaser opens the Short
QUIET_MS = 5000  # a stretch this long with no evidence is fast-forwarded
QUIET_SPEED = 2.0
ENDING_PAD_MS = 800


@dataclass
class Section:
    section: str  # hook | context | buildup | payoff | reaction | punchline | ending
    start_ms: int  # clip time (of the plan's clip)
    end_ms: int
    basis: str  # evidence | heuristic
    reason: str
    evidence_ids: list[str] = field(default_factory=list)


@dataclass
class Decision:
    what: str  # clip | cold_open | freeze | replay | slow_motion | fast_forward | loop | duration
    decision: str
    reason: str
    basis: str = "evidence"  # evidence | heuristic
    evidence_ids: list[str] = field(default_factory=list)


@dataclass
class StoryPlan:
    moment_key: str
    title: str
    in_ms: int  # main recording
    out_ms: int
    payoff_ms: int | None  # clip time
    mood: str | None
    sections: list[Section]
    hooks: dict  # schema Hooks, clip time of the plan's clip
    decisions: list[Decision]
    missing: list[str]  # sections the footage doesn't support
    duration_ms: int  # output length with the hooks
    target_s: tuple[int, int]
    score: float  # for ordering plans: event confidence and entertainment

    def to_dict(self) -> dict:
        return asdict(self)


def _cats(ctx: MomentContext) -> dict:
    return {c.category: c for c in ctx.categories}


def _strong(cats: dict, keys: set[str]):  # noqa: ANN202
    hits = [cats[k] for k in keys if k in cats and cats[k].confidence >= STRONG]
    return max(hits, key=lambda c: c.confidence) if hits else None


def mood_of(ctx: MomentContext) -> str | None:
    cats = _cats(ctx)
    best = None
    for mood, keys in (("hype", HYPE), ("comedic", FAIL | FUNNY), ("tense", TENSE)):
        hit = _strong(cats, keys)
        if hit and (best is None or hit.confidence > best[1]):
            best = (mood, hit.confidence)
    return best[0] if best else None


def _quiet(times: list[tuple[int, int]], a: int, b: int) -> list[tuple[int, int]]:
    """Stretches in [a, b] of at least QUIET_MS with no evidence span."""
    out, t = [], a
    for s, e in sorted(times):
        if e <= t:
            continue
        if min(s, b) - t >= QUIET_MS:
            out.append((t, min(s, b)))
        t = max(t, e)
        if t >= b:
            break
    if b - t >= QUIET_MS:
        out.append((t, b))
    return out


def plan(cand: dict, ctx: MomentContext, *, main_duration_ms: int, comms_scanned: bool,
         transcript: bool) -> StoryPlan:
    clip = cand.get("clip") or {}
    in_ms = int(clip.get("in_ms", cand["start_ms"]))
    out_ms = int(clip.get("out_ms", cand["end_ms"]))
    decisions: list[Decision] = []
    missing: list[str] = []
    edges = {e["edge"]: e for e in clip.get("edges", [])}
    decisions.append(Decision("clip", f"{in_ms / 1000:.1f}–{out_ms / 1000:.1f} s",
                              "; ".join(e["reason"] for e in clip.get("edges", [])) or
                              "the moment's own span",
                              "evidence" if all(e.get("basis") == "evidence"
                                                for e in edges.values()) and edges
                              else "heuristic"))
    pay = ctx.payoff_ms
    react = ctx.reaction
    cats = _cats(ctx)
    mood = mood_of(ctx)

    # cut down a long clip to what the story needs
    if out_ms - in_ms > MAX_MS and pay is not None:
        new_in = max(in_ms, pay - CONTEXT_MS)
        new_out = min(out_ms, (react["end_ms"] if react else pay) + 2500)
        decisions.append(Decision(
            "clip", f"cut down to {new_in / 1000:.1f}–{new_out / 1000:.1f} s",
            f"{(out_ms - in_ms) / 1000:.0f} s is long for a Short: kept "
            f"{CONTEXT_MS // 1000} s of context before the payoff and the reaction after it",
            "heuristic"))
        in_ms, out_ms = new_in, new_out
    in_ms, out_ms = max(0, in_ms), min(main_duration_ms, out_ms)
    dur = out_ms - in_ms
    rel = (lambda t: max(0, min(dur, t - in_ms)))  # noqa: E731
    P = None if pay is None or not in_ms <= pay < out_ms else rel(pay)
    refs = [r for r in cand.get("evidence") or [] if r.get("main_ms") is not None]
    spans = [(rel(r["main_ms"]), rel(r.get("main_end_ms") or r["main_ms"] + 500))
             for r in refs if in_ms <= r["main_ms"] < out_ms]

    sections: list[Section] = []
    hooks = Hooks()
    if P is None:
        missing.append("payoff: no salient event inside the clip, so no effects are placed")
    first_ev = min((s for s, _ in spans), default=None)

    # context / buildup
    if P is not None:
        ctx_end = max(0, min(P - 1000, (first_ev if first_ev is not None else 0) + 1500))
        if first_ev is not None and first_ev < P - 1000:
            sections.append(Section("context", 0, ctx_end, "evidence",
                                    "from the clip start to the first thing seen",
                                    [r["id"] for r in refs if rel(r["main_ms"]) == first_ev][:3]))
        else:
            missing.append("context: nothing was detected before the payoff (the lead-in is "
                           "a fixed length)")
        if P - ctx_end >= 1000:
            sections.append(Section("buildup", ctx_end, max(ctx_end, P - 500), "evidence"
                                    if any(ctx_end <= s < P for s, _ in spans) else "heuristic",
                                    "what leads to the payoff"))
        sections.append(Section("payoff", max(0, P - 500), min(dur, P + 700), "evidence",
                                ctx.payoff or "the last salient event"))

    if react:
        r0, r1 = rel(react["start_ms"]), rel(react["end_ms"])
        if r1 > r0:
            sections.append(Section("reaction", r0, r1, "evidence",
                                    f"{react.get('kind', 'reaction')}: "
                                    f"\"{(react.get('text') or '')[:40]}\"",
                                    list(react.get("evidence_ids") or [])))
    else:
        missing.append("reaction: no comms spike or transcript reaction after the payoff"
                       + ("" if comms_scanned or transcript else
                          " (comms not scanned, no transcript)"))

    # one emphasis at most
    hype, fail = _strong(cats, HYPE), _strong(cats, FAIL)
    funny, tense = _strong(cats, FUNNY), _strong(cats, TENSE)
    emphasis = None
    strong_any = funny or hype or fail or tense
    if P is not None and P > TEASER_AFTER_MS and not strong_any:
        decisions.append(Decision("cold_open", "none",
                                  f"the payoff comes {P / 1000:.1f} s in, but nothing about it is "
                                  "held strongly enough (≥ 40 %) to tease", "heuristic"))
    elif P is not None and P > TEASER_AFTER_MS:
        if funny and react:
            a = rel(react["start_ms"]) - 300
            b = min(dur, a + 1800)
            why = f"{funny.label}: {funny.reason}"
        else:
            a, b = P - 1200, min(dur, P + 800)
            pick = hype or fail or tense
            why = f"{pick.label}: {pick.reason}" if pick else (ctx.payoff or "the payoff")
        a = max(0, a)
        if 300 <= b - a <= 6000:
            hooks.cold_open = ColdOpen(from_ms=a, to_ms=b, label="wait for it…" if (fail or funny)
                                       else None)
            emphasis = "cold_open"
            decisions.append(Decision(
                "cold_open", f"tease {a / 1000:.1f}–{b / 1000:.1f} s first",
                f"the payoff comes {P / 1000:.1f} s in, too late to hook a scroller; {why}",
                "evidence", (funny or hype or fail or tense).evidence_ids
                if (funny or hype or fail or tense) else []))
            sections.insert(0, Section("hook", a, b, "evidence",
                                       "teaser: this part plays first, then the clip from 0"))
    elif P is not None:
        decisions.append(Decision("cold_open", "none",
                                  f"the payoff comes {P / 1000:.1f} s in: the start already hooks",
                                  "heuristic"))
        sections.insert(0, Section("hook", 0, min(dur, 2000), "heuristic",
                                   "the opening seconds lead straight into the payoff"))
    if P is not None and emphasis is None and fail and P >= 400:
        hooks.freeze_frames = [FreezeFrame(id="story_freeze", at_ms=P - 200, hold_ms=900)]
        emphasis = "freeze"
        decisions.append(Decision("freeze", f"hold {(P - 200) / 1000:.1f} s for 0.9 s",
                                  f"{fail.label}: {fail.reason}; a beat of suspense before it "
                                  "goes wrong", "evidence", fail.evidence_ids))
        sections.append(Section("punchline", P - 200, min(dur, P + 900), "evidence",
                                "the freeze, then what happened"))
    if P is not None and hype and emphasis in (None, "cold_open") and P >= 200:
        a, b = max(0, P - 1800), min(dur, P + 400)
        if b - a >= 200:
            hooks.replays = [Replay(id="story_replay", from_ms=a, to_ms=b, speed=0.5)]
            decisions.append(Decision("replay", f"replay {a / 1000:.1f}–{b / 1000:.1f} s at 0.5×",
                                      f"{hype.label}: {hype.reason}; worth seeing twice",
                                      "evidence", hype.evidence_ids))
            emphasis = emphasis or "replay"
    if P is not None and emphasis is None and tense:
        a, b = max(0, P - 300), min(dur, P + 300)
        hooks.speed_ramps = [SpeedRamp(id="story_slow", from_ms=a, to_ms=b, speed=0.5)]
        emphasis = "slow_motion"
        decisions.append(Decision("slow_motion", f"{a / 1000:.1f}–{b / 1000:.1f} s at 0.5×",
                                  f"{tense.label}: {tense.reason}", "evidence",
                                  tense.evidence_ids))
    if P is not None and emphasis is None:
        decisions.append(Decision("emphasis", "none",
                                  "no category is held strongly enough (≥ 40 %) to justify an "
                                  "effect: the moment plays as it happened", "heuristic"))

    # fast-forward quiet stretches between the context and the payoff
    if P is not None:
        lo = next((s.end_ms for s in sections if s.section == "context"), 0)
        for a, b in _quiet(spans, lo, P - 1500):
            ra, rb = a + 500, b - 500
            if rb - ra < 1000:
                continue
            hooks.speed_ramps.append(SpeedRamp(id=f"story_ff{len(hooks.speed_ramps)}",
                                               from_ms=ra, to_ms=rb, speed=QUIET_SPEED))
            note = "" if comms_scanned or transcript else (
                "; comms weren't scanned, so check nobody talks there")
            decisions.append(Decision("fast_forward",
                                      f"{ra / 1000:.1f}–{rb / 1000:.1f} s at {QUIET_SPEED:g}×",
                                      f"{(b - a) / 1000:.1f} s with nothing detected{note}",
                                      "heuristic"))

    # ending
    ends_on_reaction = bool(react) and abs(rel(react["end_ms"]) - dur) <= 3000
    hooks.loop_ending = LoopEnding(enabled=not ends_on_reaction)
    decisions.append(Decision(
        "loop", "on" if not ends_on_reaction else "off",
        "ends on the action: a loop makes it rewatch" if not ends_on_reaction else
        "ends on a reaction: looping would cut it off mid-line", "heuristic"))
    sections.append(Section("ending", max(0, dur - 1500), dur,
                            edges.get("out", {}).get("basis", "heuristic"),
                            edges.get("out", {}).get("reason", "the clip's end")))
    hooks.check_within(dur)

    # duration of the result
    out_len = build_edit_list_from_hooks(hooks, dur).duration_ms
    lo_s, hi_s = TARGET_S[mood]
    fit = ("fits" if lo_s * 1000 <= out_len <= hi_s * 1000 else
           "short" if out_len < lo_s * 1000 else "long")
    decisions.append(Decision("duration", f"{out_len / 1000:.1f} s ({fit})",
                              f"a {mood or 'general'} Short works best at {lo_s}–{hi_s} s",
                              "heuristic"))
    ent = ((cand.get("entertainment") or {}).get("score") or 0) / 100  # F3 scores 0–100
    score = round(0.5 * (cand.get("event_confidence") or 0) + 0.5 * ent, 3)
    order = ["hook", "context", "buildup", "payoff", "punchline", "reaction", "ending"]
    sections.sort(key=lambda s: order.index(s.section))
    return StoryPlan(cand.get("key", ""), cand.get("title", ""), in_ms, out_ms, P, mood,
                     sections, hooks.model_dump(mode="json"), decisions, missing, out_len,
                     (lo_s, hi_s), score)

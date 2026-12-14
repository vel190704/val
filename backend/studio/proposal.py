"""F7: one editable proposal per strong moment, built from what exists (no new guesses):
story plan (G1) -> clip, hooks, ending; POV recommendation (F4) for that window; memes (F5);
music / SFX / drops / level (F6); a transition style for the switches; an on-screen title only
from what was observed; captions as they stand; confidence and uncertainty in one place.

Everything is computed on the *proposal's* clip (the composition rebased to it), so every
item's clip time is right once the clip is taken. Each item is accepted on its own (web
`proposalChoice.ts`); the ones timed on the proposal's clip need the clip item too.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from studio import audio_suggest as au
from studio import memes, story
from studio.analysis.context import MomentContext
from studio.rebase import rebase_clip
from studio.schema import Composition

# observed callout -> title text (the banner said it; nothing else becomes a claim)
TITLE_FROM_BANNER = {"clutch": "CLUTCH", "ace": "ACE", "team ace": "TEAM ACE",
                     "flawless": "FLAWLESS", "thrifty": "THRIFTY"}
BANNER = re.compile(r"\ban? ([A-Z][A-Z ]+?) banner was on screen")
TRANSITION_FOR = {"hype": ("zoom", "a punchy zoom suits a hype moment"),
                  "comedic": ("flash", "a quick flash keeps the comic timing"),
                  "tense": ("dip", "a dip to black holds the tension")}


@dataclass
class Item:
    id: str  # unique in the proposal
    kind: str  # clip | hooks | pov | meme | music | align | drop | sfx | level | transition | title
    title: str
    reasons: list[str]
    data: dict = field(default_factory=dict)
    evidence_ids: list[str] = field(default_factory=list)
    needs_clip: bool = False  # timed on the proposal's clip
    confidence: float | None = None
    warnings: list[str] = field(default_factory=list)
    default_on: bool = True  # ticked when the proposal opens (extra accents start unticked)


@dataclass
class Proposal:
    moment_key: str
    title: str
    summary: list[dict]  # [{text, evidence_ids}] from the incidents
    evidence: list[dict]  # the candidate's evidence refs (strongest first, capped)
    in_ms: int
    out_ms: int
    mood: str | None
    event_confidence: float | None
    entertainment: float | None  # 0–1
    uncertainty: list[str]
    story: dict  # the full G1 plan
    items: list[Item]
    captions: dict  # {state, lines, note}

    def to_dict(self) -> dict:
        return asdict(self)


def _title(ctx: MomentContext) -> tuple[str | None, str, list[str]]:
    """A title only from a banner that was on screen (context.py words it "a(n) X banner")."""
    for c in sorted(ctx.categories, key=lambda c: -c.confidence):
        m = BANNER.search(c.reason) if c.basis == "observed" else None
        if m and m.group(1).lower() in TITLE_FROM_BANNER:
            text = TITLE_FROM_BANNER[m.group(1).lower()]
            return text, f"the {text} banner was on screen", c.evidence_ids
    return None, "no banner or callout was observed, so no title claims what happened", []


ALT_NEAR_MS = 2500  # the other POV's own evidence must be this close to the payoff


def alt_angle(pov_rec: dict | None, payoff_main_ms: int | None) -> tuple[dict | None, str]:
    """G2: (the teammate POV report to replay from, why / why not). Only a POV that covers the
    key moment, is synced for sure and shows something of its own (its HUD, or a line only it
    saw) near the payoff: otherwise the switch would be redundant or off by frames."""
    if not pov_rec:
        return None, "only one recording: the replay stays on your POV"
    if payoff_main_ms is None:
        return None, "no payoff: the replay stays on your POV"
    best, why = None, "no other POV adds its own evidence at the payoff: replaying your POV"
    for r in pov_rec.get("povs") or []:
        if r.get("role") == "my_pov":
            continue
        cov = (r.get("coverage") or {}).get("key")
        own = [f for k in ("personal", "unique") for f in (r.get("evidence") or {}).get(k, [])
               if abs(f["main_ms"] - payoff_main_ms) <= ALT_NEAR_MS]
        if not own:
            continue
        if r.get("sync") != "sure":
            why = f"{r['label']} saw it too, but its sync isn't verified: replaying your POV"
            continue
        if cov is None or cov < 0.99:
            why = f"{r['label']} doesn't cover the whole moment: replaying your POV"
            continue
        score = (r.get("usefulness") or {}).get("score", 0)
        if best is None or score > best[0]:
            best = (score, r, own)
    if best is None:
        return None, why
    _, r, own = best
    return r, (f"replayed from {r['label']}'s angle: " + "; ".join(f["text"] for f in own[:2])
               + " (sync verified)")


def build(cand: dict, ctx: MomentContext, incs: list[dict], c: Composition, *,
          main_duration_ms: int, families: dict, pov_for,  # noqa: ANN001
          
          meme_lib: list, music_lib: list, sfx_lib: list, used_recently: dict[str, int],
          music_recent: dict[str, int]) -> Proposal:
    fam = families
    plan = story.plan(cand, ctx, main_duration_ms=main_duration_ms,
                      comms_scanned=fam.get("comms") == "scanned",
                      transcript=bool(fam.get("transcript")))
    a, b = plan.in_ms, plan.out_ms
    pov_rec = pov_for(a, b) if pov_for else None  # (in, out) -> F4 recommendation dict
    same_clip = (a, b) == (c.clip.in_ms, c.clip.out_ms)
    doc, _ = rebase_clip(c.model_dump(mode="json"), a, b) if not same_clip else (
        c.model_dump(mode="json"), [])
    alt_note = None
    if plan.hooks.get("replays"):
        pay_main = None if plan.payoff_ms is None else plan.payoff_ms + a
        r, alt_note = alt_angle(pov_rec, pay_main)
        if r is not None:
            plan.hooks["replays"] = [{**x, "source_id": r["source_id"]}
                                     for x in plan.hooks["replays"]]
    doc["hooks"] = {**plan.hooks, "flash_ms": doc["hooks"].get("flash_ms", 120)}
    cp = Composition.model_validate(doc)
    items: list[Item] = []
    if not same_clip:
        items.append(Item("clip", "clip", f"Clip {a / 1000:.1f}–{b / 1000:.1f} s",
                          [d.reason for d in plan.decisions if d.what == "clip"],
                          {"in_ms": a, "out_ms": b}))
    hook_bits = [f"{d.what.replace('_', ' ')}: {d.decision}" for d in plan.decisions
                 if d.what in ("cold_open", "freeze", "replay", "slow_motion", "fast_forward",
                               "loop") and d.decision not in ("none",)]
    items.append(Item("hooks", "hooks", "Hooks: " + ("; ".join(hook_bits) or "none"),
                      [f"{d.what.replace('_', ' ')}: {d.reason}" for d in plan.decisions
                       if d.what in ("cold_open", "freeze", "replay", "slow_motion",
                                     "fast_forward", "loop", "emphasis")]
                      + ([f"replay: {alt_note}"] if alt_note else []),
                      {"hooks": plan.hooks}, needs_clip=not same_clip))

    if pov_rec:
        items.append(Item("pov", "pov", f"Layout: {pov_rec['layout']}"
                          + (f" ({pov_rec['arrangement']})" if pov_rec.get("arrangement")
                             else ""), pov_rec.get("reasons") or [],
                          {"recommendation": pov_rec}, needs_clip=not same_clip,
                          warnings=list(pov_rec.get("conflicts") or [])))

    here: dict[str, int] = {}
    for o in doc["overlays"]:
        if o.get("asset_id"):
            here[o["asset_id"]] = here.get(o["asset_id"], 0) + 1
    spans = [(o["start_ms"], o["end_ms"]) for o in doc["overlays"] if o["type"] == "meme"]
    ms, mnotes = memes.suggest([ctx], meme_lib, clip_in_ms=a, clip_ms=b - a, used_here=here,
                               used_recently=used_recently, existing_memes=spans)
    for mm in ms:
        for i, sg in enumerate(mm.suggestions[:1]):
            items.append(Item(f"meme{i}", "meme", f"Meme: {sg.name}", sg.reasons,
                              {"suggestion": asdict(sg)}, sg.evidence_ids, needs_clip=True,
                              confidence=sg.fit, warnings=sg.warnings))
        for sk in mm.skipped:
            mnotes.append(sk)

    aus, summary, anotes = au.suggest([ctx], cp, music_lib, sfx_lib,
                                      used_recently=music_recent)
    n = 0
    for x in aus:
        if x.kind == "beat_note":
            continue
        if x.kind == "music" and any(i.kind == "music" for i in items):
            continue  # the best one; alternatives are in the Audio step
        items.append(Item(f"{x.kind}{n}", x.kind, f"{x.kind.capitalize()}: {x.title}",
                          x.reasons, {"suggestion": x.to_dict()}, x.evidence_ids,
                          needs_clip=x.kind in ("drop", "sfx", "align"),
                          warnings=x.warnings + ([f"licence: {x.licence}"] if x.licence else [])))
        n += 1

    hooks_switch = bool(plan.hooks.get("cold_open") or plan.hooks.get("replays")
                        or plan.hooks.get("freeze_frames"))
    if hooks_switch and plan.mood in TRANSITION_FOR and c.transition.style == "cut":
        style, why = TRANSITION_FOR[plan.mood]
        items.append(Item("transition", "transition", f"Transition: {style}",
                          [why, "the proposal's hooks switch between pieces"],
                          {"style": style}))

    # G3: a callout at the moment the banner was on screen; a punch-in on the crosshair as an
    # optional accent for an observed hype moment
    for cat in sorted(ctx.categories, key=lambda x: -x.confidence):
        m = BANNER.search(cat.reason) if cat.basis == "observed" else None
        word = TITLE_FROM_BANNER.get(m.group(1).lower()) if m else None
        if not word:
            continue
        refs = [r for r in cand.get("evidence") or [] if r.get("id") in cat.evidence_ids
                and r.get("main_ms") is not None]
        t = min((r["main_ms"] for r in refs), default=None)
        if t is None or not a <= t < b:
            break
        st = t - a
        items.append(Item("callout", "callout", f"Callout: {word}",
                          [f"the {word} banner was on screen at {st / 1000:.1f} s"],
                          {"overlay": {"type": "callout", "text": word, "start_ms": st,
                                       "end_ms": min(b - a, st + 1500),
                                       "evidence_ids": cat.evidence_ids}},
                          cat.evidence_ids, needs_clip=True))
        break
    if plan.mood == "hype" and plan.payoff_ms is not None and any(
            c_.basis == "observed" for c_ in ctx.categories):
        p0 = plan.payoff_ms
        items.append(Item("punch", "zoom", "Punch-in on the crosshair",
                          ["an extra accent on the payoff of an observed hype moment (off by "
                           "default: the proposal already has one emphasis)"],
                          {"overlay": {"type": "zoom_punch", "start_ms": max(0, p0 - 150),
                                       "end_ms": min(b - a, p0 + 600), "zoom": 1.35,
                                       "ease_ms": 120, "center": "crosshair"}},
                          needs_clip=True, default_on=False))

    text, why, ids = _title(ctx)
    if text and c.intro.style == "none":
        items.append(Item("title", "title", f"Title: {text}", [why],
                          {"style": "title_slam", "text": text}, ids))

    segs = [s for s in cp.captions.segments]
    if cp.captions.source == "transcript" and segs:
        cap = {"state": "transcript", "lines": [s.text for s in segs[:6]],
               "note": f"{len(segs)} transcript line(s) fall in this clip: they stay as heard"}
    elif segs:
        cap = {"state": cp.captions.source, "lines": [s.text for s in segs[:6]],
               "note": "captions were typed / scripted, not transcribed"}
    else:
        cap = {"state": "none", "lines": [],
               "note": "no captions in this clip: transcribe the comms (Captions step) for "
                       "lines people actually said; none are written for you"}

    unc = list(cand.get("uncertain") or []) + list(ctx.notes) + plan.missing
    unc += [f"memes: {x}" for x in mnotes] + [f"audio: {x}" for x in anotes]
    if pov_rec:
        unc += [f"POV: {x}" for x in pov_rec.get("notes") or []]
    ent = (cand.get("entertainment") or {}).get("score")
    ent = None if ent is None else round(ent / 100, 3)  # F3 scores 0–100
    summ = []
    for i in incs:
        if i.get("id") in (cand.get("incident_ids") or []) and i.get("status") != "rejected":
            summ += i.get("summary") or []
    ev = sorted(cand.get("evidence") or [], key=lambda r: -(r.get("confidence") or 0))[:8]
    return Proposal(cand.get("key", ""), cand.get("title", ""), summ, ev, a, b, plan.mood,
                    cand.get("event_confidence"), ent, list(dict.fromkeys(unc)),
                    plan.to_dict(), items, cap)

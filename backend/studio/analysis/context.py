"""Moment context (F5, D-049): what kind of moment an F3 candidate is, for picking a meme.

Pure. Every category comes from a written rule over evidence the app already has (F2 incident
facts, F3 reaction / comms / hook evidence, transcript text). A category carries the evidence ids
it stands on, a confidence and a basis:
- observed: read straight off the screen or the transcript (a CLUTCH banner, laughter in a
  transcribed line);
- inferred: a combination of observations (round lost + laughter after it).
Categories nothing in the evidence can support (betrayal, missed opportunity, confusion) are
listed as not detectable, never guessed. The system has no vision: "embarrassing" or "panic"
only ever mean the rule below held, not that the picture shows it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

CATEGORIES = {
    "unexpected_success": "unexpected success",
    "embarrassing_failure": "embarrassing failure",
    "missed_opportunity": "missed opportunity",
    "clutch": "clutch situation",
    "teammate_betrayal": "teammate betrayal",
    "confusion": "confusion",
    "panic": "panic",
    "surprise": "surprise",
    "frustration": "frustration",
    "celebration": "celebration",
    "awkward_silence": "awkward silence",
    "unexpected_outcome": "unexpected outcome",
    "funny_communication": "funny communication",
    "impressive_gameplay": "impressive gameplay",
}
NOT_DETECTABLE = {
    "teammate_betrayal": "needs knowing who shot whom; the killfeed rows only say which names "
                         "were on screen",
    "missed_opportunity": "needs seeing the shot or the play (no vision)",
    "confusion": "needs understanding what was said or seen (no vision, no language model here)",
}
REACTION_MS = 4000  # a reaction belongs to an event when it starts this soon after it
SURPRISE_MS = 1500  # an exclamation this soon after an event reads as surprise
LOW_HEALTH = 10


@dataclass
class Category:
    category: str
    label: str
    confidence: float
    basis: str  # observed | inferred
    reason: str
    evidence_ids: list[str] = field(default_factory=list)


@dataclass
class MomentContext:
    key: str
    title: str
    start_ms: int  # main recording
    end_ms: int
    payoff_ms: int | None  # the last salient event
    payoff: str
    outcome: str  # win | loss | unknown (from this recording's own "ROUND WON / LOST")
    reaction: dict | None  # {start_ms, end_ms, kind, text, evidence_ids}: the first after payoff
    categories: list[Category]
    not_detectable: dict[str, str]
    signals: list[str]  # which evidence families were there
    notes: list[str]

    def to_dict(self) -> dict:
        return asdict(self)

    def top(self) -> list[Category]:
        return sorted(self.categories, key=lambda c: -c.confidence)


def _facts(incidents: list[dict], ids: list[str]) -> list[dict]:
    out = []
    for i in incidents:
        if i.get("id") in ids and i.get("status") != "rejected":
            out += i.get("facts") or []
    return out


def _cat(cats: list[Category], key: str, conf: float, basis: str, reason: str,
         ids: list[str]) -> None:
    conf = round(max(0.0, min(1.0, conf)), 2)
    old = next((c for c in cats if c.category == key), None)
    if old and old.confidence >= conf:
        return
    if old:
        cats.remove(old)
    cats.append(Category(key, CATEGORIES[key], conf, basis, reason, list(dict.fromkeys(ids))))


def describe(cand: dict, incidents: list[dict], families: dict | None = None) -> MomentContext:
    """`cand` = an F3 candidate (moments.Candidate.to_dict() or a moment row as a dict);
    `incidents` = the project's incident dicts (with facts); `families` = what was looked at
    ({"comms": scanned | no_tracks | unscanned, "transcript": bool}). Silence only counts when
    comms were scanned *and* transcribed: no signal is not the same as nobody talking."""
    refs = cand.get("evidence") or []
    facts = _facts(incidents, cand.get("incident_ids") or [])
    br = {b["factor"]: b for b in (cand.get("entertainment") or {}).get("breakdown", [])}
    notes: list[str] = []
    cats: list[Category] = []

    salient = [f for f in facts if f.get("kind") in ("round_end", "spike", "callout_banner",
                                                      "player_action", "killfeed_entry")]
    pay = max(salient, key=lambda f: f["main_ms"]) if salient else None
    payoff_ms = pay["main_ms"] if pay else None
    payoff = _say(pay) if pay else ""

    # outcome: only "ROUND WON / LOST" is from the recording owner's side. "DEFENDERS WON"
    # says nothing about which team they're on (no team detection).
    results = [f for f in facts if f.get("kind") == "round_end"]
    own = [f for f in results if (f.get("value") or {}).get("result") in ("win", "loss")]
    outcome = "unknown"
    if own:
        vals = {f["value"]["result"] for f in own}
        outcome = vals.pop() if len(vals) == 1 else "unknown"
        if outcome == "unknown":
            notes.append("the round result was read both as won and lost")
    elif results:
        notes.append("the round banner names a side, not whether you won: outcome unknown")

    reactions = sorted((r for r in refs if r.get("type") == "caption"
                        or (r.get("type") == "highlight" and r.get("kind") == "comms_spike")),
                       key=lambda r: r["main_ms"])
    after = [r for r in reactions if payoff_ms is None or
             payoff_ms - 500 <= r["main_ms"] <= payoff_ms + REACTION_MS]
    first = after[0] if after else None
    reaction = ({"start_ms": first["main_ms"], "end_ms": first["main_end_ms"],
                 "kind": first["kind"], "text": " ".join(first.get("raw") or []),
                 "evidence_ids": [first["id"]]} if first else None)
    laughs = [r for r in reactions if r.get("type") == "caption" and r.get("kind") == "laughter"]
    exclaims = [r for r in reactions if r.get("type") == "caption" and r.get("kind") == "exclaim"]
    spikes = [r for r in reactions if r.get("type") == "highlight"]
    ids = lambda xs: [x["id"] for x in xs]  # noqa: E731
    conf = lambda xs: max((x.get("confidence", 0.5) for x in xs), default=0.0)  # noqa: E731

    # --- straight off the screen / transcript
    for f in facts:
        if f.get("kind") != "callout_banner":
            continue
        t = str((f.get("value") or {}).get("text", ""))
        ev = f.get("evidence_ids") or []
        if t == "clutch":
            _cat(cats, "clutch", f["confidence"], "observed", "a CLUTCH banner was on screen", ev)
            _cat(cats, "impressive_gameplay", f["confidence"] * 0.9, "observed",
                 "a CLUTCH banner was on screen", ev)
        elif t in ("ace", "team ace", "flawless"):
            _cat(cats, "impressive_gameplay", f["confidence"], "observed",
                 f"an {t.upper()} banner was on screen", ev)
            _cat(cats, "celebration", f["confidence"] * 0.6, "inferred",
                 f"{t.upper()} is a round worth celebrating", ev)
    if laughs:
        _cat(cats, "funny_communication", conf(laughs), "observed",
             "laughter in the transcript: " + _quote(laughs[0]), ids(laughs))
    if "busy_fight" in br:
        b = br["busy_fight"]
        _cat(cats, "impressive_gameplay", 0.45 * b["points"] / b["max"], "inferred",
             "3+ killfeed rows within 10 s (a busy fight on screen; who got them isn't known)",
             b.get("evidence_ids") or [])

    # --- combinations
    if outcome == "win" and (laughs or exclaims or spikes):
        r = (laughs or exclaims or spikes)
        _cat(cats, "celebration", 0.7 * conf(r) / 0.8, "inferred",
             "you won the round and the team reacted", ids(r) + _fids(own))
    if outcome == "loss" and exclaims:
        _cat(cats, "frustration", 0.65 * conf(exclaims) / 0.8, "inferred",
             "round lost, then swearing / exclamation: " + _quote(exclaims[0]),
             ids(exclaims) + _fids(own))
    if outcome == "loss" and laughs:
        _cat(cats, "embarrassing_failure", 0.55 * conf(laughs) / 0.8, "inferred",
             "round lost and the team laughed", ids(laughs) + _fids(own))
    if payoff_ms is not None:
        quick = [r for r in exclaims + spikes if 0 <= r["main_ms"] - payoff_ms <= SURPRISE_MS]
        if quick:
            _cat(cats, "surprise", 0.6 * conf(quick) / 0.8, "inferred",
                 f"a reaction within {SURPRISE_MS / 1000:g} s of {payoff}",
                 ids(quick) + (pay.get("evidence_ids") or []))
    low = [f for f in facts if f.get("kind") == "health_drop"
           and _num((f.get("value") or {}).get("to")) is not None
           and _num(f["value"]["to"]) <= LOW_HEALTH]
    ended = [f for f in facts if f.get("kind") in ("round_end",)
             or (f.get("kind") == "spike" and (f.get("value") or {}).get("state") == "defused")]
    if low and ended:
        h = low[-1]
        _cat(cats, "unexpected_outcome", 0.45 * min(1.0, h["confidence"] / 0.6), "inferred",
             f"this POV's health read {h['value']['to']} while the round ended "
             f"({_say(ended[-1])}): a close call, if the reading is right",
             (h.get("evidence_ids") or []) + (ended[-1].get("evidence_ids") or []))
        if outcome == "win":
            _cat(cats, "unexpected_success", 0.5, "inferred",
                 f"won the round with {h['value']['to']} health showing",
                 (h.get("evidence_ids") or []) + _fids(own))
    if "talk_burst" in br and spikes and payoff_ms is not None and any(
            r["main_ms"] < payoff_ms for r in spikes):
        _cat(cats, "panic", 0.35, "inferred",
             "fast talking and loud comms before the payoff (could be excitement as well)",
             ids(spikes) + (br["talk_burst"].get("evidence_ids") or []))
    fam = families or {}
    comms_scanned = fam.get("comms") == "scanned"
    transcribed = bool(fam.get("transcript"))
    if payoff_ms is not None and comms_scanned and transcribed and not after:
        _cat(cats, "awkward_silence", 0.3, "inferred",
             f"comms were recorded and transcribed, and nobody reacted within "
             f"{REACTION_MS / 1000:g} s of {payoff}", pay.get("evidence_ids") or [])

    signals = sorted({r.get("type", "") for r in refs} | ({"incident"} if facts else set()))
    if not cats:
        notes.append("no category is supported by the evidence for this moment")
    return MomentContext(cand.get("key") or cand.get("id") or "", cand.get("title", ""),
                         int(cand["start_ms"]), int(cand["end_ms"]), payoff_ms, payoff, outcome,
                         reaction, cats, dict(NOT_DETECTABLE), signals, notes)


def _fids(fs: list[dict]) -> list[str]:
    return [i for f in fs for i in (f.get("evidence_ids") or [])]


def _num(x: object) -> float | None:
    try:
        return float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _quote(r: dict) -> str:
    t = " ".join(r.get("raw") or [])
    return f"“{t[:60]}”" if t else "(no text)"


def _say(f: dict) -> str:
    v = f.get("value") or {}
    k = f.get("kind")
    if k == "round_end":
        return f"the round banner ({v.get('result') or v.get('winner')})"
    if k == "spike":
        return f"spike {v.get('state')}"
    if k == "callout_banner":
        return f"the {str(v.get('text', '')).upper()} banner"
    if k == "player_action":
        return f"“{v.get('name_text')} {str(v.get('action', '')).upper()}”"
    if k == "killfeed_entry":
        return "a killfeed row"
    return str(k)

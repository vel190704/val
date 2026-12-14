"""Moment candidates (F3): which parts of the recordings could make a good Short, and why.

Pure: F2 incidents + reaction signals (comms spikes, caption lines) + the creator's hooks →
ranked, reviewable candidates. Two numbers, kept apart:
- `event_confidence`: how well the evidence supports what happened. F2's incident confidence,
  never recomputed or summed (correlated POVs were handled there); None when no gameplay is
  claimed.
- `entertainment.score`: how promising it is as a Short, 0–100, a sum of capped factor points.
  Each factor lists its evidence; reactions weigh most; a factor whose signal family is missing
  adds nothing and takes nothing (listed under `missing`). Weights are starting values.
Words: titles and reasons are templates over evidence. "Clutch", "ace" etc. only appear when the
HUD banner was read; nothing says who killed whom or what was funny.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field

from studio.highlights import _LAUGH
from studio.profanity import is_profane

MERGE_GAP_MS = 3000  # reaction / hook seeds this close join a candidate
REACTION_AFTER_MS = 4000  # a reaction this soon after an event belongs to it
WEAK_EVENT = 0.5  # an incident below this only joins candidates, never makes one alone
SETUP_PAD_MS, LEAD_MS = 1500, 4000
REACTION_TAIL_MS, END_PAD_MS, TAIL_MS = 6000, 500, 2000
MIN_MS, MAX_MS = 5000, 45000

EXCLAIM = re.compile(r"\b(no way|what+|bro+|oh my god|omg|let'?s go+|wtf|how+|nooo+|yes+s|"
                     r"oh no|are you serious|clutch)\b", re.I)
PAYOFF_KINDS = {"round_end", "spike", "callout_banner"}
SETUP_KINDS = {"killfeed_entry", "health_drop", "player_action"}

# factor -> (max points, words). The one table to tune (D-046).
FACTORS = {
    "comms": (25, "loud comms"),
    "laughter": (25, "laughter in the captions"),
    "exclaim": (10, "swearing / exclamation in the captions"),
    "talk_burst": (10, "people talk fast"),
    "stakes": (12, "round decided on screen"),
    "tension": (10, "defuse / plant or a hit before the round ends"),
    "busy_fight": (10, "3+ killfeed rows within 10 s"),
    "banner": (15, "a callout banner on screen"),
    "hook": (15, "you marked it"),
}


def scale(conf: float) -> float:
    """Weak evidence earns less: full points from 0.6 confidence up."""
    return max(0.0, min(1.0, conf / 0.6))


@dataclass
class Ref:
    type: str  # incident | observation | highlight | caption | hook
    id: str
    pov: str
    recording_ms: int
    main_ms: int
    main_end_ms: int
    kind: str
    raw: list[str]
    confidence: float
    note: str = ""


@dataclass
class Seed:
    kind: str  # event | reaction | hook
    start_ms: int
    end_ms: int
    refs: list[Ref]
    incident: dict | None = None
    reaction: str = ""  # comms | laughter | exclaim


@dataclass
class Candidate:
    key: str
    start_ms: int
    end_ms: int
    title: str
    why: list[dict]
    event_confidence: float | None
    event_basis: str | None
    entertainment: dict  # {score, breakdown, missing, coverage}
    evidence: list[Ref]
    uncertain: list[str]
    clip: dict  # {in_ms, out_ms, edges: [{edge, ms, basis: evidence|heuristic, reason}]}
    incident_ids: list[str] = field(default_factory=list)
    anchor: str = ""  # event | reaction | hook: what the candidate stands on

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Context:
    """What else the builder needs to know. Times on the main recording."""

    main_duration_ms: int
    clip_in_ms: int
    clip_out_ms: int
    sources: list = field(default_factory=list)  # incidents.Source
    comms: str = "unscanned"  # scanned | no_tracks | unscanned
    transcript: bool = False  # captions come from a transcript (not typed)
    words_per_s: float | None = None  # the clip's average


# ---------- seeds ----------


def incident_seeds(incidents: list[dict]) -> list[Seed]:
    out = []
    for i in incidents:
        if i.get("status") == "rejected":
            continue
        refs = [Ref("incident", i["id"], "", i["start_ms"], i["start_ms"], i["end_ms"],
                    i["kind"], [], i["confidence"], i["title"])]
        for e in i["evidence"]:
            if e["source"] != "hud_ocr":
                continue  # comms / captions are re-read below with their own rules
            refs.append(Ref("observation", e["id"], e["pov"], e["recording_ms"], e["main_ms"],
                            e["main_end_ms"], e["kind"], e["raw"], e["confidence"],
                            e.get("verdict", "none")))
        out.append(Seed("event", i["start_ms"], i["end_ms"], refs, incident=i))
    return out


def comms_seeds(moments: list[dict], src) -> list[Seed]:  # noqa: ANN001
    """Comms spikes from the highlights scan of one recording (`src`: incidents.Source)."""
    out = []
    for m in moments:
        for sg in m.get("signals", []):
            if sg["kind"] != "comms_spike":
                continue
            t = int(sg["t_ms"])
            conf = round(min(0.9, 0.4 + 0.1 * float(sg.get("score", 1.0))), 3)
            main = t - src.offset_ms
            out.append(Seed("reaction", main, main + 1000, [Ref(
                "highlight", f"hl:{src.media_id[:8]}:{t}", src.label, t, main, main + 1000,
                "comms_spike", [sg.get("evidence", "")], conf)], reaction="comms"))
    return out


def caption_seeds(segments: list[dict], clip_in_ms: int, pov: str) -> list[Seed]:
    """Caption lines that read like a reaction: laughter, swearing, exclamations."""
    out = []
    for s in segments:
        text = s["text"]
        if _LAUGH.search(text):
            what = "laughter"
        elif EXCLAIM.search(text) or any(is_profane(w) for w in re.findall(r"[\w'’]+", text)):
            what = "exclaim"
        else:
            continue
        a, b = clip_in_ms + int(s["start_ms"]), clip_in_ms + int(s["end_ms"])
        conf = 0.45 if s.get("uncertain") else 0.8
        out.append(Seed("reaction", a, b, [Ref("caption", s["id"], pov, a, a, b, what, [text],
                                               conf, "unsure transcription"
                                               if s.get("uncertain") else "")],
                        reaction=what))
    return out


def hook_seeds(hooks: dict, clip_in_ms: int) -> list[Seed]:
    """The creator's replay / freeze / cold-open marks: a payoff they chose."""
    out = []
    marks = [(r["id"], r["from_ms"], r["to_ms"], "replay") for r in hooks.get("replays", [])]
    marks += [(f["id"], f["at_ms"], f["at_ms"] + 500, "freeze frame")
              for f in hooks.get("freeze_frames", [])]
    co = hooks.get("cold_open")
    if co:
        marks.append(("cold_open", co["from_ms"], co["to_ms"], "cold open"))
    for id_, a, b, what in marks:
        a, b = clip_in_ms + a, clip_in_ms + b
        out.append(Seed("hook", a, b, [Ref("hook", id_, "your edit", a, a, b, what, [], 1.0)]))
    return out


# ---------- grouping ----------


def _overlap(a0: int, a1: int, b0: int, b1: int) -> float:
    inter = min(a1, b1) - max(a0, b0)
    return inter / max(1, min(a1 - a0, b1 - b0)) if inter > 0 else 0.0


def group(seeds: list[Seed]) -> list[list[Seed]]:
    """Events merge only with overlapping events (two rounds stay two); reactions and hooks
    join a group when close, a reaction up to 4 s after an event."""
    groups: list[list[Seed]] = []
    for sd in sorted(seeds, key=lambda x: (x.start_ms, x.kind)):
        best = None
        for g in groups:
            lo, hi = min(x.start_ms for x in g), max(x.end_ms for x in g)
            has_event = any(x.kind == "event" for x in g)
            if sd.kind == "event" and has_event:
                ok = any(x.kind == "event" and _overlap(x.start_ms, x.end_ms, sd.start_ms,
                                                        sd.end_ms) >= 0.5 for x in g)
            else:
                gap = REACTION_AFTER_MS if sd.kind == "reaction" and has_event else MERGE_GAP_MS
                ok = sd.start_ms - hi <= gap and lo - sd.end_ms <= MERGE_GAP_MS
            if ok:
                best = g
        if best is None:
            groups.append([sd])
        else:
            best.append(sd)
    return groups


# ---------- scoring ----------


def _facts(g: list[Seed]) -> list[dict]:
    return [f for sd in g if sd.incident for f in sd.incident["facts"]]


def score(g: list[Seed], ctx: Context, window: tuple[int, int]) -> dict:
    """{score, breakdown[{factor, points, max, evidence_ids, note}], missing[], coverage}."""
    br: list[dict] = []

    def add(factor: str, conf: float, ids: list[str], note: str, frac: float = 1.0) -> None:
        mx, words = FACTORS[factor]
        pts = round(mx * frac * scale(conf), 1)
        if pts > 0:
            br.append({"factor": factor, "label": words, "points": pts, "max": mx,
                       "evidence_ids": ids, "note": note})

    reactions = [sd for sd in g if sd.kind == "reaction"]
    comms = [sd for sd in reactions if sd.reaction == "comms"]
    if comms:
        n = len(comms)
        add("comms", max(sd.refs[0].confidence for sd in comms), [sd.refs[0].id for sd in comms],
            f"{n} spike{'s' if n > 1 else ''}: {comms[0].refs[0].raw[0]}",
            min(1.0, (12 + 4 * (n - 1)) / 25))
    for what in ("laughter", "exclaim"):
        xs = [sd for sd in reactions if sd.reaction == what]
        if xs:
            add(what, max(sd.refs[0].confidence for sd in xs), [sd.refs[0].id for sd in xs],
                "“" + xs[0].refs[0].raw[0][:60] + "”")
    facts = _facts(g)
    stakes = [f for f in facts if f["kind"] == "round_end"
              or (f["kind"] == "spike" and f["value"].get("state") in ("defused", "detonated"))]
    if stakes:
        f = max(stakes, key=lambda f: f["confidence"])
        add("stakes", f["confidence"], f["evidence_ids"], f["key"])
    acts = [f for f in facts if f["kind"] == "player_action"]
    ends = [f["main_ms"] for f in facts if f["kind"] == "round_end"]
    hits = [f for f in facts if f["kind"] == "health_drop"
            and any(0 <= e - f["main_ms"] <= 10000 for e in ends)]
    if acts or hits:
        f = max(acts + hits, key=lambda f: f["confidence"])
        add("tension", f["confidence"], f["evidence_ids"],
            "defuse / plant on screen" if acts else "a hit taken before the round ended")
    kf = sorted((f for f in facts if f["kind"] == "killfeed_entry"), key=lambda f: f["main_ms"])
    for i in range(len(kf) - 2):
        if kf[i + 2]["main_ms"] - kf[i]["main_ms"] <= 10000:
            rows = kf[i:i + 3]
            add("busy_fight", min(f["confidence"] for f in rows),
                [x for f in rows for x in f["evidence_ids"]], f"{len(kf)} killfeed rows")
            break
    banners = [f for f in facts if f["kind"] == "callout_banner"]
    if banners:
        f = max(banners, key=lambda f: f["confidence"])
        add("banner", f["confidence"], f["evidence_ids"],
            f"“{str(f['value'].get('text', '')).upper()}” banner read on screen")
    hooks = [sd for sd in g if sd.kind == "hook"]
    if hooks:
        add("hook", 1.0, [sd.refs[0].id for sd in hooks], ", ".join(sd.refs[0].kind
                                                                     for sd in hooks))
    in_clip = window[0] < ctx.clip_out_ms and window[1] > ctx.clip_in_ms
    missing = []
    if ctx.comms == "unscanned":
        missing.append("comms not scanned (Find moments)")
    elif ctx.comms == "no_tracks":
        missing.append("no comms track (label one voice_chat / my_mic)")
    if not ctx.transcript:
        missing.append("no transcript (captions not transcribed)")
    elif not in_clip:
        missing.append("no transcript here (captions cover the current clip only)")
    if not any(s.analysed for s in ctx.sources):
        missing.append("no POV's HUD read")
    families = 4
    have = families - len(missing)
    total = min(100, round(sum(b["points"] for b in br)))
    br.sort(key=lambda b: -b["points"])
    return {"score": total, "breakdown": br, "missing": missing,
            "coverage": f"{have} of {families} signal families"}


def talk_burst(segments: list[dict], clip_in_ms: int, window: tuple[int, int],
               avg_wps: float | None) -> tuple[float, list[str]] | None:
    """The fastest caption line in the window (≥4 timed words) vs the clip's average pace."""
    if not avg_wps:
        return None
    best: tuple[float, list[str]] | None = None
    for s in segments:
        ws = s.get("words", [])
        a, b = clip_in_ms + int(s["start_ms"]), clip_in_ms + int(s["end_ms"])
        if len(ws) < 4 or b <= window[0] or a >= window[1]:
            continue
        rate = len(ws) / max(0.5, (ws[-1]["e"] - ws[0]["s"]) / 1000)
        if rate >= 2 * avg_wps and (best is None or rate > best[0]):
            best = (rate, [s["id"]])
    return best


# ---------- boundaries ----------


def boundaries(g: list[Seed], ctx: Context, captions: list[tuple[int, int, str]]) -> dict:
    """Setup → event → reaction, each edge with its basis; within the main recording."""
    facts = _facts(g)
    events = [(f["main_ms"], f["main_end_ms"], f["kind"]) for f in facts
              if f["kind"] in PAYOFF_KINDS | SETUP_KINDS
              and not (f["kind"] == "spike" and f["value"].get("state") == "carrying")]
    events += [(sd.start_ms, sd.end_ms, "hook") for sd in g if sd.kind == "hook"]
    reactions = [sd for sd in g if sd.kind == "reaction"]
    edges = []
    if events:
        payoffs = [e for e in events if e[2] in PAYOFF_KINDS | {"hook"}] or events
        payoff = max(payoffs, key=lambda e: e[0])
        first = min(e[0] for e in events)
        last_end = max(e[1] for e in events)
    else:  # reaction only: the reaction is the moment
        first = min(sd.start_ms for sd in reactions)
        payoff = (first, first, "reaction")
        last_end = first
    if first < payoff[0] - 500:
        a = first - SETUP_PAD_MS
        edges.append({"edge": "in", "basis": "evidence",
                      "reason": f"{SETUP_PAD_MS / 1000:g} s before the first event on screen"})
    else:
        a = payoff[0] - LEAD_MS
        edges.append({"edge": "in", "basis": "heuristic",
                      "reason": f"{LEAD_MS // 1000} s lead-up (no setup evidence)"})
    late = [sd.end_ms for sd in reactions if last_end - 1000 <= sd.start_ms
            <= max(payoff[1], last_end) + REACTION_TAIL_MS]
    if late and max(late) + END_PAD_MS > last_end + TAIL_MS:
        b = max(late) + END_PAD_MS
        edges.append({"edge": "out", "basis": "evidence", "reason": "the reaction ends"})
    else:
        b = last_end + TAIL_MS
        edges.append({"edge": "out", "basis": "heuristic",
                      "reason": f"{TAIL_MS // 1000} s after the last event"})
    for s0, s1, text in captions:  # never cut a line
        if s0 < a < s1:
            a = s0 - 200
            edges.append({"edge": "in", "basis": "evidence",
                          "reason": f"moved to keep the line “{text[:40]}”"})
        if s0 < b < s1:
            b = s1 + 300
            edges.append({"edge": "out", "basis": "evidence",
                          "reason": f"moved to keep the line “{text[:40]}”"})
    a = max(0, a)
    if b - a < MIN_MS:
        b = a + MIN_MS
        edges.append({"edge": "out", "basis": "heuristic", "reason": "5 s minimum"})
    if b > ctx.main_duration_ms:
        b = ctx.main_duration_ms
        edges.append({"edge": "out", "basis": "evidence", "reason": "end of the recording"})
        if b - a < MIN_MS:
            a = max(0, b - MIN_MS)
    if b - a > MAX_MS:
        a = b - MAX_MS
        edges.append({"edge": "in", "basis": "heuristic",
                      "reason": "setup trimmed to stay under 45 s"})
    notes = []
    for s in ctx.sources[1:]:
        r0, r1 = a + s.offset_ms, b + s.offset_ms
        if r0 < 0 or r1 > s.duration_ms:
            notes.append(f"{s.label} covers only part of this window")
    return {"in_ms": int(a), "out_ms": int(b), "edges": edges, "notes": notes}


# ---------- candidates ----------


def _title(g: list[Seed]) -> str:
    ev = [sd for sd in g if sd.kind == "event"]
    parts = []
    if ev:
        best = max(ev, key=lambda sd: sd.incident["confidence"])
        i = best.incident
        parts.append((i.get("override") or {}).get("title") or i["title"])
    for sd in g:
        if sd.kind == "reaction" and sd.reaction in ("laughter", "exclaim"):
            parts.append("“" + sd.refs[0].raw[0][:40] + "”")
            break
    if any(sd.reaction == "comms" for sd in g):
        parts.append("loud comms")
    if not parts and any(sd.kind == "hook" for sd in g):
        parts.append("your " + next(sd.refs[0].kind for sd in g if sd.kind == "hook"))
    return " · ".join(parts[:3])


def build(incidents: list[dict], comms: list[Seed], captions: list[dict], hooks: dict,
          ctx: Context) -> tuple[list[Candidate], list[str]]:
    """Returns (candidates best first, notes)."""
    seeds = incident_seeds(incidents) + comms + hook_seeds(hooks, ctx.clip_in_ms)
    if not ctx.transcript:  # typed captions / a TTS script are not what anybody said
        captions = []
    seeds += caption_seeds(captions, ctx.clip_in_ms, ctx.sources[0].label if ctx.sources
                           else "your POV")
    cap_spans = [(ctx.clip_in_ms + int(s["start_ms"]), ctx.clip_in_ms + int(s["end_ms"]),
                  s["text"]) for s in captions]
    out, notes, weak = [], [], 0
    for g in group(seeds):
        events = [sd for sd in g if sd.kind == "event"]
        strong = [sd for sd in events if sd.incident["confidence"] >= WEAK_EVENT
                  or sd.incident.get("status") == "confirmed"]
        if not strong and all(sd.kind == "event" for sd in g):
            weak += 1
            continue
        clip = boundaries(g, ctx, cap_spans)
        window = (clip["in_ms"], clip["out_ms"])
        ent = score(g, ctx, window)
        burst = talk_burst(captions, ctx.clip_in_ms, window, ctx.words_per_s)
        if burst:
            mx, words = FACTORS["talk_burst"]
            ent["breakdown"].append({"factor": "talk_burst", "label": words, "points": mx,
                                     "max": mx, "evidence_ids": burst[1],
                                     "note": f"{burst[0]:.1f} words/s"})
            ent["score"] = min(100, ent["score"] + mx)
        conf, basis = None, None
        if events:
            best = max(events, key=lambda sd: (sd.incident.get("status") == "confirmed",
                                               sd.incident["confidence"]))
            i = best.incident
            conf = 1.0 if i.get("status") == "confirmed" else i["confidence"]
            basis = "confirmed by you" if i.get("status") == "confirmed" else i["basis"]
        uncertain = []
        for sd in events:
            for c in sd.incident["contradictions"]:
                uncertain.append(c["message"])
            if sd.incident["confidence"] < WEAK_EVENT:
                uncertain.append(f"weak reading: {sd.incident['title']} "
                                 f"({round(sd.incident['confidence'] * 100)}%)")
        for sd in g:
            for r in sd.refs:
                if r.note == "unsure transcription":
                    uncertain.append(f"unsure transcription: “{r.raw[0][:40]}”")
        uncertain += clip.pop("notes")
        anchor = "event" if events else "hook" if any(sd.kind == "hook" for sd in g) \
            else "reaction"
        refs = sorted({(r.type, r.id): r for sd in g for r in sd.refs}.values(),
                      key=lambda r: (r.main_ms, r.id))
        lo, hi = min(sd.start_ms for sd in g), max(sd.end_ms for sd in g)
        key = hashlib.sha1(json.dumps([anchor, lo // 2000]).encode()).hexdigest()[:12]
        why = [{"text": f"+{b['points']:g} {b['label']}: {b['note']}",
                "evidence_ids": b["evidence_ids"]} for b in ent["breakdown"]]
        out.append(Candidate(key, lo, hi, _title(g) or "moment", why, conf,
                             basis, ent, refs, uncertain, clip,
                             [sd.incident["id"] for sd in events], anchor))
    if weak:
        notes.append(f"{weak} weak reading{'s' if weak > 1 else ''} (under "
                     f"{round(WEAK_EVENT * 100)}%, nothing else around) not offered")
    out.sort(key=lambda c: (-c.entertainment["score"], c.start_ms))
    return out, notes

"""Incidents (F2): evidence from every POV, on one clock, grouped into "what happened here".

Pure: takes plain records, returns incidents. Rules (rule 6):
- Times: every piece of evidence keeps its recording and recording time; incidents use the main
  recording's time (main = recording time - that source's sync_offset_ms).
- HUD banners and the killfeed are *global* game state: the same banner in two POVs is one
  event seen twice, merged into one fact. Personal HUD (health, "you have the spike") is never
  merged across POVs.
- Confidence: a fact's second POV adds only partial support (c1 + 0.3 (1 - c1) c2), because two
  OCR passes over the same on-screen text are not independent witnesses. An incident is as sure
  as its strongest anchor fact, never the sum of its evidence.
- Words: summaries say what was on screen or heard, with names as read; a killfeed row "showed"
  names, nobody "killed" anyone; no fact is said to cause another.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

from studio.ocr import match_player

MERGE_MS = 1500  # same global event in two POVs: starts within this
GAP_MS = 5000  # salient facts further apart than this start a new incident
REACTION_MS = 3000  # comms / laughter this close to an incident belong to it
LEAD_MS, TAIL_MS, REACTION_TAIL_MS = 5000, 2000, 4000
CLIP_MIN_MS, CLIP_MAX_MS = 6000, 60000
SECOND_POV_WEIGHT = 0.3
CONTRADICTION_FACTOR = 0.6

GLOBAL_KINDS = {"round_end", "spike", "player_action", "killfeed_entry", "callout_banner",
                "phase"}
PERSONAL = {("spike", "carrying")}  # "YOU HAVE THE SPIKE" is this player's HUD
SALIENT = {"round_end", "spike", "player_action", "killfeed_entry", "callout_banner",
           "health_drop", "comms_spike", "laughter"}
CONTEXT = {"location", "scene_cut", "phase", "health"}
EVERYONE_SEES = {"round_end", "spike"}  # banners every teammate's screen shows


def salient(f) -> bool:
    return f.kind in SALIENT and (f.kind, f.value.get("state")) not in PERSONAL


@dataclass(frozen=True)
class Source:
    """A recording in the composition: which POV it is and how it lines up with the main one."""

    source_id: str
    media_id: str
    label: str  # "your POV" / "teammate POV"
    offset_ms: int  # sync_offset_ms (0 for the main recording)
    duration_ms: int
    analysed: bool  # has a HUD analysis


@dataclass
class Evidence:
    id: str
    source: str  # hud_ocr | highlight | transcript
    media_id: str
    source_id: str
    pov: str
    recording_ms: int
    recording_end_ms: int
    main_ms: int
    main_end_ms: int
    kind: str
    value: dict
    raw: list[str]
    confidence: float
    basis: str  # observed | inferred | uncertain
    verdict: str = "none"


@dataclass
class Fact:
    key: str
    kind: str
    value: dict
    main_ms: int
    main_end_ms: int
    confidence: float
    basis: str
    evidence_ids: list[str]
    povs: list[str]


@dataclass
class Incident:
    key: str
    start_ms: int
    end_ms: int
    kind: str
    title: str
    confidence: float
    basis: str
    facts: list[Fact]
    evidence: list[Evidence]
    contradictions: list[dict] = field(default_factory=list)
    summary: list[dict] = field(default_factory=list)  # {text, evidence_ids}
    clip: dict = field(default_factory=dict)  # {in_ms, out_ms, reason}

    def to_dict(self) -> dict:
        return asdict(self)


# ---------- evidence ----------


def _basis(obs_basis: str, conf: float) -> str:
    if conf < 0.5:
        return "uncertain"
    return "inferred" if obs_basis == "interpreted" else "observed"


def evidence_from_observations(obs: list[dict], src: Source) -> list[Evidence]:
    """`obs`: observation rows as dicts (id, t_ms, end_ms, kind, value, confidence, basis,
    evidence, verdict, corrected). Rejected ones are left out; corrected ones use the
    creator's value; confirmed / corrected count as certain."""
    out = []
    for o in obs:
        if o.get("verdict") == "rejected":
            continue
        value = dict(o["value"])
        conf = float(o["confidence"])
        if o.get("verdict") in ("confirmed", "corrected"):
            value.update(o.get("corrected") or {})
            conf = 1.0
        out.append(Evidence(
            id=o["id"], source="hud_ocr", media_id=src.media_id, source_id=src.source_id,
            pov=src.label, recording_ms=o["t_ms"], recording_end_ms=o["end_ms"],
            main_ms=o["t_ms"] - src.offset_ms, main_end_ms=o["end_ms"] - src.offset_ms,
            kind=o["kind"], value=value, raw=list(o.get("evidence", {}).get("texts", [])),
            confidence=round(conf, 3), basis=_basis(o.get("basis", "observed"), conf),
            verdict=o.get("verdict", "none")))
    return out


def evidence_from_highlights(moments: list[dict], src: Source) -> list[Evidence]:
    """Comms spikes and transcript laughter from the highlights job (killfeed pixel changes are
    left out: the killfeed OCR reads the same pixels)."""
    out = []
    for m in moments:
        for sg in m.get("signals", []):
            if sg["kind"] not in ("comms_spike", "laughter"):
                continue
            conf = min(0.9, 0.4 + 0.1 * float(sg.get("score", 1.0)))
            t = int(sg["t_ms"])
            out.append(Evidence(
                id=f"hl:{src.media_id[:8]}:{sg['kind']}:{t}", source="highlight",
                media_id=src.media_id, source_id=src.source_id, pov=src.label, recording_ms=t,
                recording_end_ms=t, main_ms=t - src.offset_ms, main_end_ms=t - src.offset_ms,
                kind=sg["kind"], value={"evidence": sg.get("evidence", "")},
                raw=[sg.get("evidence", "")], confidence=round(conf, 3),
                basis=_basis("observed", conf)))
    return out


def evidence_from_transcript(segments: list[dict], src: Source, clip_in_ms: int) -> list[Evidence]:
    """Caption lines (clip time) as heard evidence; ASR-flagged lines are uncertain."""
    out = []
    for s in segments:
        t, e = clip_in_ms + int(s["start_ms"]), clip_in_ms + int(s["end_ms"])
        conf = 0.45 if s.get("uncertain") else 0.8
        out.append(Evidence(
            id=f"cap:{s['id']}", source="transcript", media_id=src.media_id,
            source_id=src.source_id, pov=src.label, recording_ms=t, recording_end_ms=e,
            main_ms=t - src.offset_ms, main_end_ms=e - src.offset_ms, kind="speech",
            value={"text": s["text"], "speaker_player_id": s.get("speaker_player_id")},
            raw=[s["text"]], confidence=conf, basis=_basis("observed", conf)))
    return out


# ---------- facts ----------


def _fact_key(e: Evidence) -> str:
    v = e.value
    if e.kind == "round_end":
        return f"round_end:{v.get('winner') or v.get('result')}"
    if e.kind == "spike":
        return f"spike:{v.get('state')}"
    if e.kind == "player_action":
        return f"player_action:{v.get('action')}"
    if e.kind == "phase":
        return f"phase:{v.get('phase')}"
    if e.kind == "callout_banner":
        return f"callout_banner:{v.get('text')}"
    if e.kind == "killfeed_entry":
        return "killfeed:" + "|".join(sorted(n.lower() for n in v.get("names_text", [])))
    return f"{e.kind}:{e.id}"  # personal / one-off: never merged


def _mergeable(e: Evidence) -> bool:
    return e.kind in GLOBAL_KINDS and (e.kind, e.value.get("state")) not in PERSONAL


def combine(confs_by_pov: dict[str, float]) -> float:
    """Best POV + partial credit for the second (correlated, not independent)."""
    cs = sorted(confs_by_pov.values(), reverse=True)
    if not cs:
        return 0.0
    c1 = cs[0]
    c2 = cs[1] if len(cs) > 1 else 0.0
    return round(min(1.0, c1 + SECOND_POV_WEIGHT * (1 - c1) * c2), 3)


def _killfeed_close(a: Evidence, b: Evidence) -> bool:
    """The same row read twice: same number of names, each name alike (OCR mangles different
    letters in each POV, e.g. "Maverick" / "Maverik"), and alike overall. Kept strict: two rows
    with the same first name and a different second must stay two rows."""
    from difflib import SequenceMatcher

    na = [n.lower() for n in a.value.get("names_text", [])]
    nb = [n.lower() for n in b.value.get("names_text", [])]
    if len(na) != len(nb) or not na:
        return False
    each = [SequenceMatcher(None, x, y).ratio() for x, y in zip(na, nb, strict=True)]
    return min(each) >= 0.6 and sum(each) / len(each) >= 0.7


def build_facts(ev: list[Evidence]) -> list[Fact]:
    facts: list[tuple[Fact, list[Evidence]]] = []
    for e in sorted(ev, key=lambda x: (x.main_ms, x.id)):
        if e.kind == "speech":
            continue
        placed = False
        if _mergeable(e):
            for f, members in facts:
                if f.kind != e.kind or abs(f.main_ms - e.main_ms) > MERGE_MS:
                    continue
                same = f.key == _fact_key(e) or (e.kind == "killfeed_entry"
                                                 and _killfeed_close(members[0], e))
                if same:
                    members.append(e)
                    f.main_ms = min(f.main_ms, e.main_ms)
                    f.main_end_ms = max(f.main_end_ms, e.main_end_ms)
                    if e.pov not in f.povs:
                        f.povs.append(e.pov)
                    placed = True
                    break
        if not placed:
            facts.append((Fact(_fact_key(e), e.kind, dict(e.value), e.main_ms, e.main_end_ms,
                               0.0, e.basis, [], [e.pov]), [e]))
    out = []
    for f, members in facts:
        best: dict[str, float] = {}
        for m in members:
            best[m.pov] = max(best.get(m.pov, 0.0), m.confidence)
        f.confidence = combine(best)
        f.evidence_ids = [m.id for m in members]
        bases = {m.basis for m in members}
        f.basis = ("observed" if "observed" in bases else
                   "inferred" if "inferred" in bases else "uncertain")
        if f.confidence < 0.5:
            f.basis = "uncertain"
        top = max(members, key=lambda m: m.confidence)
        f.value = dict(top.value)
        out.append(f)
    return sorted(out, key=lambda f: (f.main_ms, f.kind))


# ---------- grouping ----------


def group(facts: list[Fact]) -> list[list[Fact]]:
    """Salient facts chain within GAP_MS; a buy phase between them always splits (new round).
    Context facts (location, scene cut, phase) attach to the group they fall in."""
    sal = [f for f in facts if salient(f)]
    buys = [f.main_ms for f in facts if f.key == "phase:buy"]
    groups: list[list[Fact]] = []
    for f in sal:
        if groups:
            g = groups[-1]
            end = max(x.main_end_ms for x in g)
            new_round = any(end <= b <= f.main_ms for b in buys)
            if f.main_ms - end <= GAP_MS and not new_round:
                g.append(f)
                continue
        groups.append([f])
    for f in facts:
        if salient(f):
            continue
        for g in groups:
            lo, hi = min(x.main_ms for x in g), max(x.main_end_ms for x in g)
            if lo - 1000 <= f.main_ms <= hi + 1000:
                g.append(f)
                break
    return [sorted(g, key=lambda x: (x.main_ms, x.kind)) for g in groups]


# ---------- contradictions ----------


def contradictions(g: list[Fact], ev: dict[str, Evidence], sources: list[Source]) -> list[dict]:
    out = []
    ends = [f for f in g if f.kind == "round_end"]
    winners = {f.value.get("winner") for f in ends if f.value.get("winner")}
    if len(winners) > 1:
        out.append({"kind": "round_winner",
                    "message": "the round banner reads differently: " + " vs ".join(
                        sorted(str(w) for w in winners)) + " won",
                    "evidence_ids": [i for f in ends for i in f.evidence_ids]})
    results = {f.value.get("result") for f in ends if f.value.get("result")}
    if {"win", "loss"} <= results:
        out.append({"kind": "round_result",
                    "message": "one POV shows a round win, another a loss (only possible if the "
                               "players were on opposite teams)",
                    "evidence_ids": [i for f in ends for i in f.evidence_ids]})
    states = {f.value.get("state"): f for f in g if f.kind == "spike"}
    if "defused" in states and "detonated" in states:
        out.append({"kind": "spike", "message": "the spike reads both defused and detonated",
                    "evidence_ids": states["defused"].evidence_ids
                    + states["detonated"].evidence_ids})
    # a global event read in one POV but not in another that was analysed and covered then
    for f in g:
        if f.kind not in EVERYONE_SEES or not salient(f):
            continue
        if any(ev[i].verdict in ("confirmed", "corrected") for i in f.evidence_ids):
            continue  # the creator checked it
        missing = []
        for s in sources:
            same_kind = any(s.label in x.povs for x in g if x.kind == f.kind and salient(x))
            if not s.analysed or same_kind:  # read differently there: a contradiction above
                continue
            rec = f.main_ms + s.offset_ms
            if 0 <= rec and rec + 1000 <= s.duration_ms:
                missing.append(s.label)
        if missing:
            out.append({"kind": "missing_in_pov", "minor": True,
                        "message": f"{_fact_phrase(f, ev)} was read in {', '.join(f.povs)} "
                                   f"but not in {', '.join(missing)} (a missed read, or a "
                                   "different screen)",
                        "evidence_ids": f.evidence_ids})
    return out


# ---------- words ----------


def _names(f: Fact) -> str:
    return " · ".join(f.value.get("names_text", []))


def _fact_phrase(f: Fact, ev: dict[str, Evidence]) -> str:
    v = f.value
    if f.kind == "round_end":
        return (f"round banner: {v['winner']} won" if v.get("winner")
                else f"round banner: round {v.get('result')}")
    if f.kind == "spike":
        return "“you have the spike” (own HUD)" if v.get("state") == "carrying" \
            else f"spike {v.get('state')}"
    if f.kind == "player_action":
        return f"“{v.get('name_text', '?')}” {v.get('action')} (as read)"
    if f.kind == "killfeed_entry":
        return f"killfeed showed {_names(f)}"
    if f.kind == "callout_banner":
        return f"{str(v.get('text', '')).upper()} banner"
    if f.kind == "health_drop":
        return f"health {v.get('from')} → {v.get('to')} (inferred from two stable readings)"
    if f.kind == "comms_spike":
        return f"loud comms ({ev[f.evidence_ids[0]].raw[0]})" if f.evidence_ids else "loud comms"
    if f.kind == "laughter":
        return "laughter in the transcript"
    if f.kind == "location":
        return f"at {v.get('name_text')}"
    if f.kind == "phase":
        return f"{str(v.get('phase')).replace('_', ' ')} phase"
    return f.kind


def _roster_hint(name: str, roster: list[tuple[str, str]]) -> str:
    pid, score = match_player(name, roster)
    if pid is None:
        return ""
    username = dict(roster)[pid]
    return f" (possibly {username}, name match {score:.2f})"


PRIORITY = ["player_action", "spike", "callout_banner", "round_end", "killfeed_entry",
            "health_drop", "comms_spike", "laughter"]
KIND_OF = {"player_action": "spike_action", "spike": "spike", "callout_banner": "callout",
           "round_end": "round_end", "killfeed_entry": "fight", "health_drop": "fight",
           "comms_spike": "comms", "laughter": "comms"}


def _title(g: list[Fact], ev: dict[str, Evidence]) -> tuple[str, str]:
    anchors = sorted((f for f in g if salient(f)), key=lambda f: PRIORITY.index(f.kind))
    lead = anchors[0]
    parts = []
    for k in ("player_action", "spike", "callout_banner", "round_end"):
        fs = [f for f in g if f.kind == k and f.value.get("state") != "carrying"]
        if fs:
            parts.append(_fact_phrase(fs[0], ev).replace(" (as read)", ""))
    kf = [f for f in g if f.kind == "killfeed_entry"]
    if kf:
        parts.append(f"{len(kf)} killfeed row{'s' if len(kf) > 1 else ''}")
    if not parts:
        parts.append(_fact_phrase(lead, ev))
    return KIND_OF[lead.kind], " · ".join(parts[:3])


def _fmt(ms: int) -> str:
    s = max(0, ms) / 1000
    return f"{int(s // 60)}:{s % 60:04.1f}"


def summarise(g: list[Fact], ev: dict[str, Evidence], speech: list[Evidence],
              roster: list[tuple[str, str]]) -> list[dict]:
    out = []
    for f in g:
        if f.kind in CONTEXT:
            continue
        text = _fact_phrase(f, ev)
        if f.kind == "player_action":
            text += _roster_hint(str(f.value.get("name_text", "")), roster)
        povs = " and ".join(f.povs)
        when = _fmt(f.main_ms) + (f"–{_fmt(f.main_end_ms)}" if f.main_end_ms > f.main_ms else "")
        out.append({"text": f"{when} {text[0].upper()}{text[1:]} [{povs}, "
                            f"{round(f.confidence * 100)}%]",
                    "evidence_ids": f.evidence_ids})
    for s in speech:
        out.append({"text": f"{_fmt(s.main_ms)} Heard: “{s.value['text']}”"
                            + (" (unsure transcription)" if s.basis == "uncertain" else ""),
                    "evidence_ids": [s.id]})
    loc = next((f for f in g if f.kind == "location"), None)
    if loc:
        out.append({"text": f"Minimap callout: {loc.value.get('name_text')}",
                    "evidence_ids": loc.evidence_ids})
    return out


# ---------- incidents ----------


def suggest_clip(g: list[Fact], main_duration_ms: int) -> dict:
    sal = [f for f in g if salient(f) and f.kind not in ("comms_spike", "laughter")]
    sal = sal or [f for f in g if salient(f)]
    first = min(f.main_ms for f in sal)
    last = max(f.main_end_ms for f in sal)
    reactions = [f.main_end_ms for f in g if f.kind in ("comms_spike", "laughter")
                 and last <= f.main_ms <= last + REACTION_TAIL_MS]
    a = first - LEAD_MS
    b = max([last + TAIL_MS, *[r + 1000 for r in reactions]])
    reason = "5 s of lead-up before the first event, 2 s after the last"
    if reactions:
        reason += ", extended over the reaction"
    a = max(0, a)
    if b - a < CLIP_MIN_MS:
        b = a + CLIP_MIN_MS
    if b - a > CLIP_MAX_MS:
        b = a + CLIP_MAX_MS
        reason += " (capped at 60 s)"
    b = min(main_duration_ms, b)
    return {"in_ms": int(a), "out_ms": int(b), "reason": reason}


def build(sources: list[Source], obs_by_media: dict[str, list[dict]],
          highlights_by_media: dict[str, list[dict]], transcript: list[dict] | None,
          clip_in_ms: int, roster: list[tuple[str, str]]) -> list[Incident]:
    """`sources[0]` is the main recording."""
    main = sources[0]
    ev: list[Evidence] = []
    for s in sources:
        ev += evidence_from_observations(obs_by_media.get(s.media_id, []), s)
        ev += evidence_from_highlights(highlights_by_media.get(s.media_id, []), s)
    speech = evidence_from_transcript(transcript or [], main, clip_in_ms)
    by_id = {e.id: e for e in ev + speech}
    facts = build_facts(ev)
    out = []
    for g in group(facts):
        lo = min(f.main_ms for f in g if salient(f))
        hi = max(f.main_end_ms for f in g if salient(f))
        near = [s for s in speech if lo - REACTION_MS <= s.main_ms <= hi + REACTION_MS]
        kind, title = _title(g, by_id)
        cons = contradictions(g, by_id, sources)
        anchors = [f for f in g if salient(f)]
        observed = [f.confidence for f in anchors if f.basis == "observed"]
        # inferred facts already carry their discount (events.health_drops)
        conf = max(observed) if observed else max(f.confidence for f in anchors)
        serious = [c for c in cons if not c.get("minor")]
        conf *= CONTRADICTION_FACTOR ** len(serious) * (0.9 if len(cons) > len(serious) else 1)
        conf = round(min(1.0, conf), 3)
        basis = ("uncertain" if conf < 0.5 or serious else
                 "observed" if observed and max(observed) >= 0.6 else "inferred")
        ids = {i for f in g for i in f.evidence_ids} | {s.id for s in near}
        evidence = sorted((by_id[i] for i in ids), key=lambda e: (e.main_ms, e.id))
        key = hashlib.sha1(json.dumps([kind, lo // 2000]).encode()).hexdigest()[:12]
        out.append(Incident(
            key=key, start_ms=lo, end_ms=hi, kind=kind, title=title, confidence=conf,
            basis=basis, facts=g, evidence=evidence, contradictions=cons,
            summary=summarise(g, by_id, near, roster),
            clip=suggest_clip(g, main.duration_ms)))
    return out


def signature(sources: list[Source], runs: dict[str, str | None], highlight_job: str | None,
              transcript_ids: list[str]) -> str:
    """What the incidents were built from: if any of it changes, they are stale."""
    data = {"sources": [(s.source_id, s.media_id, s.offset_ms) for s in sources], "runs": runs,
            "highlights": highlight_job, "captions": transcript_ids}
    return hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]

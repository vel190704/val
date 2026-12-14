"""POV recommendation (F4a): which recording tells a moment best, and why.

Pure. For a window on the main recording's clock: per-POV coverage (never past a recording's
ends), sync certainty, and a usefulness score (0–100) kept apart from F2's event confidence
and F3's entertainment score. Evidence is used in three categories (D-047):
- personal: the recording's own HUD (its health readout dropped, "you have the spike");
- unique: a global HUD line read in this POV only, while another analysed POV covered that
  time. It says the indicator was *visible in this recording*: `<name> DEFUSING` never means
  the recording's owner was defusing;
- shared: read in several POVs. It doesn't separate them and scores nothing.
Points are per category, never per observation. The system has no vision: it cannot tell which
POV *looks* better; it only knows what the HUD text said and which recording covers what.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from studio.analysis import incidents as inc
from studio.ocr import match_player

# Every threshold in one place (D-047), to calibrate later.
T = {
    "dual_min_coverage": 0.8,  # window and key moment, both POVs
    "teammate_min_coverage": 0.95,
    "teammate_lead": 20,  # usefulness points ahead of the main POV
    "pip_gap": 15,  # usefulness gap above which dual becomes picture-in-picture
    "key_pad_ms": 1000,  # the key moment = payoff ± this
    "audio_sync_sure": 1.5,  # audio cross-correlation confidence counted as sure
    "conf_full": 0.6,  # evidence at or above this confidence earns full points
    # F4b mid-clip switches (D-048)
    "cut_min_segment_ms": 2500,  # = schema POV_CUT_MIN_SEGMENT_MS
    "cut_spacing_ms": 4000,  # at most one cut per this
    "cut_min_gain": 10,  # usefulness points the switched-to POV must add over the segment
    "cut_lead_ms": 1500,  # show the teammate this long before its evidence
    "cut_tail_ms": 2000,  # and this long after
    "cut_cover_margin_ms": 500,  # the teammate must cover the segment ± this
    "payoff_guard_ms": 1000,  # no cut within the payoff ± this
}
POINTS = {"key": 30, "setup": 10, "aftermath": 10, "personal": 25, "unique": 10,
          "name_in_killfeed": 10}
PAYOFF_KINDS = {"round_end", "spike", "callout_banner"}
CONTEXT_KINDS = {"location", "scene_cut", "phase", "health"}
CONFLICT_KINDS = {"round_end", "spike"}  # one true value at a time


def is_personal(kind: str, value: dict) -> bool:
    return kind == "health_drop" or (kind == "spike" and value.get("state") == "carrying")


def _scale(c: float) -> float:
    return max(0.0, min(1.0, c / T["conf_full"]))


@dataclass(frozen=True)
class PovSource:
    source_id: str
    media_id: str
    label: str
    role: str  # my_pov | teammate_pov
    offset_ms: int  # 0 for the main recording
    duration_ms: int
    analysed: bool
    sync: str  # main | sure | unsure | manual | never
    sync_note: str = ""
    player_name: str | None = None  # from POV labels + roster, if set


@dataclass
class Window:
    in_ms: int
    out_ms: int
    payoff_ms: int | None = None
    payoff_note: str = ""
    evidence_end_ms: int | None = None  # a buy phase after the key moment: the next round

    @property
    def key(self) -> tuple[int, int]:
        if self.payoff_ms is None:
            return (self.in_ms, self.out_ms)
        p = T["key_pad_ms"]
        return (max(self.in_ms, self.payoff_ms - p), min(self.out_ms, self.payoff_ms + p))


@dataclass
class PovReport:
    source_id: str
    media_id: str
    label: str
    role: str
    sync: str
    sync_note: str
    analysed: bool
    coverage: dict  # fraction, covered [a, b] | None, gaps [], key, setup, aftermath
    usefulness: dict  # score, factors [], unknown []
    evidence: dict  # personal [], unique [], shared []


@dataclass
class Recommendation:
    window: dict
    povs: list[PovReport]
    layout: str  # main | teammate | dual
    source_id: str | None  # the teammate for "teammate" / "dual"
    arrangement: str | None  # top_bottom | pip (dual)
    swap: bool
    reasons: list[str]
    blocked: list[str]  # why the other layouts weren't recommended
    conflicts: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    cuts: list[dict] = field(default_factory=list)  # F4b: suggested mid-clip switches
    cut_notes: list[str] = field(default_factory=list)  # why (no) switches

    def to_dict(self) -> dict:
        return asdict(self)


# ---------- sync + coverage ----------


def sync_status(src_id: str, offset_ms: int, is_main: bool,
                jobs: list[dict]) -> tuple[str, str]:
    """`jobs`: succeeded sync job results for this source, newest first, as
    {offset_ms, sure?, confidence?, method?}."""
    if is_main:
        return "main", "the main recording"
    for r in jobs:
        if r.get("offset_ms") != offset_ms:
            continue
        method = r.get("method") or "audio"
        if "sure" in r:
            sure = bool(r["sure"])
        else:
            sure = float(r.get("confidence") or 0) >= T["audio_sync_sure"]
        how = "replay clock" if method == "replay_clock" else \
            f"audio match (confidence {float(r.get('confidence') or 0):.1f})"
        return ("sure", f"synced by {how}") if sure else ("unsure", f"{how}, not sure")
    if offset_ms == 0 and not jobs:
        return "never", "never synced (offset 0 assumed)"
    if jobs:
        r = jobs[0]
        how = "replay clock" if r.get("method") == "replay_clock" else "audio match"
        sure = "sure" if r.get("sure") or float(r.get("confidence") or 0) >= \
            T["audio_sync_sure"] else "not sure"
        return "manual", (f"offset {offset_ms} ms differs from the last sync suggestion "
                          f"({r.get('offset_ms')} ms, {how}, {sure}): treated as unverified")
    return "manual", f"offset {offset_ms} ms set by hand: treated as unverified"


def _overlap(a: int, b: int, c: int, d: int) -> int:
    return max(0, min(b, d) - max(a, c))


def span_on_main(s: PovSource) -> tuple[int, int]:
    """The recording on the main clock (main = recording time - offset)."""
    return (-s.offset_ms, s.duration_ms - s.offset_ms)


def frac(s: PovSource, a: int, b: int) -> float | None:
    if b <= a:
        return None
    lo, hi = span_on_main(s)
    return round(_overlap(a, b, lo, hi) / (b - a), 3)


def coverage(s: PovSource, w: Window) -> dict:
    lo, hi = span_on_main(s)
    a, b = max(w.in_ms, lo), min(w.out_ms, hi)
    def dur(ms: int) -> str:
        return f"{ms} ms" if ms < 100 else f"{ms / 1000:.1f} s"

    gaps = []
    if lo > w.in_ms:
        gaps.append(f"starts {dur(min(lo, w.out_ms) - w.in_ms)} into the window")
    if hi < w.out_ms:
        gaps.append(f"ends {dur(w.out_ms - max(hi, w.in_ms))} before the window does")
    k0, k1 = w.key
    pad = T["key_pad_ms"]
    return {
        "fraction": frac(s, w.in_ms, w.out_ms) or 0.0,
        "covered": [a, b] if b > a else None,
        "gaps": gaps,
        "key": frac(s, k0, k1) if w.payoff_ms is not None else None,
        "setup": frac(s, w.in_ms, w.payoff_ms - pad) if w.payoff_ms is not None else None,
        "aftermath": frac(s, w.payoff_ms + pad, w.out_ms) if w.payoff_ms is not None else None,
    }


# ---------- evidence ----------


def categorise(facts: list[inc.Fact], sources: list[PovSource], w: Window) -> dict[str, dict]:
    """label -> {personal, unique, shared, uncompared, conflicting}: facts in the window."""
    out = {s.label: {"personal": [], "unique": [], "shared": [], "uncompared": [],
                     "conflicting": []} for s in sources}
    def before_end(t: int) -> bool:  # from the buy phase on it's the next round
        return t < w.evidence_end_ms if w.evidence_end_ms is not None else t <= w.out_ms

    inside = [f for f in facts if f.kind not in CONTEXT_KINDS
              and f.main_end_ms >= w.in_ms and before_end(f.main_ms)]
    for f in inside:
        if is_personal(f.kind, f.value):
            for p in f.povs:
                out[p]["personal"].append(f)
            continue
        if len(f.povs) > 1:
            for p in f.povs:
                out[p]["shared"].append(f)
            continue
        p = f.povs[0]
        if f.kind in CONFLICT_KINDS and any(
                g is not f and g.kind == f.kind and not is_personal(g.kind, g.value)
                and g.key != f.key and abs(g.main_ms - f.main_ms) <= inc.MERGE_MS
                for g in inside):  # another POV read it differently: neither counts
            out[p]["conflicting"].append(f)
            continue
        others = [s for s in sources if s.label != p and s.analysed
                  and frac(s, f.main_ms, max(f.main_end_ms, f.main_ms + 1)) == 1.0]
        # the other POV read something of the same kind then (maybe this line, mangled):
        # not unique, just not comparable
        if any(g.kind == f.kind and p not in g.povs
               and abs(g.main_ms - f.main_ms) <= inc.MERGE_MS for g in inside):
            others = []
        # unique: another analysed POV covered it and didn't read it; uncompared: no other
        # analysed POV covered that time, so it says nothing about which POV is better
        out[p]["unique" if others else "uncompared"].append(f)
    return out


def _phrase(f: inc.Fact) -> str:
    v = f.value
    if f.kind == "health_drop":
        return f"its health readout dropped {v.get('from')} → {v.get('to')}"
    if f.kind == "spike" and v.get("state") == "carrying":
        return "its HUD said “you have the spike”"
    if f.kind == "player_action":
        return (f"the “{v.get('name_text')} {str(v.get('action', '')).upper()}” indicator was "
                "visible (who was doing it is not known)")
    if f.kind == "killfeed_entry":
        return f"a killfeed row showing {' · '.join(v.get('names_text', []))}"
    if f.kind == "round_end":
        return f"the round banner ({v.get('winner') or v.get('result')})"
    if f.kind == "spike":
        return f"“spike {v.get('state')}”"
    if f.kind == "callout_banner":
        return f"the “{str(v.get('text', '')).upper()}” banner"
    return f.kind


def _ref(f: inc.Fact) -> dict:
    return {"kind": f.kind, "value": f.value, "main_ms": f.main_ms, "main_end_ms": f.main_end_ms,
            "confidence": f.confidence, "povs": f.povs, "evidence_ids": f.evidence_ids,
            "text": _phrase(f)}


# ---------- usefulness ----------


def usefulness(s: PovSource, cov: dict, ev: dict, w: Window) -> dict:
    factors, unknown = [], []

    def add(factor: str, frac_: float, note: str, ids: list[str] | None = None) -> None:
        pts = round(POINTS[factor] * frac_, 1)
        if pts > 0:
            factors.append({"factor": factor, "points": pts, "max": POINTS[factor],
                            "note": note, "evidence_ids": ids or []})

    if w.payoff_ms is None:
        add("key", cov["fraction"], f"covers {round(cov['fraction'] * 100)}% of the window "
            "(no key moment found, so the whole window counts)")
    else:
        add("key", cov["key"] or 0, f"covers {round((cov['key'] or 0) * 100)}% of the key "
            f"moment ({w.payoff_note})")
        if cov["setup"] is not None:
            add("setup", cov["setup"], f"covers {round(cov['setup'] * 100)}% of the setup")
        if cov["aftermath"] is not None:
            add("aftermath", cov["aftermath"],
                f"covers {round(cov['aftermath'] * 100)}% of the aftermath")
    if not s.analysed:
        unknown.append("HUD not read: personal and unique evidence unknown (not counted "
                       "against it)")
    else:
        if ev["personal"]:
            best = max(ev["personal"], key=lambda f: f.confidence)
            add("personal", _scale(best.confidence), "this recording's own HUD: "
                + "; ".join(_phrase(f) for f in ev["personal"][:3]),
                [i for f in ev["personal"] for i in f.evidence_ids])
        if ev["unique"]:
            best = max(ev["unique"], key=lambda f: f.confidence)
            add("unique", _scale(best.confidence) * 1.0,
                "visible only in this recording (another analysed POV covered the time and "
                "didn't read it; could also be a missed read there): "
                + "; ".join(_phrase(f) for f in ev["unique"][:3]),
                [i for f in ev["unique"] for i in f.evidence_ids])
    if s.player_name and s.analysed:
        rows = [f for k in ("unique", "shared", "uncompared") for f in ev[k]
                if f.kind == "killfeed_entry"]
        for f in rows:
            hit = next((n for n in f.value.get("names_text", [])
                        if match_player(n, [("p", s.player_name)])[0]), None)
            if hit:
                add("name_in_killfeed", _scale(f.confidence),
                    f"the POV's player name ({s.player_name}) matches “{hit}” in a killfeed "
                    "row (a name on screen, not who killed whom)", f.evidence_ids)
                break
    score = min(100, round(sum(x["points"] for x in factors)))
    return {"score": score, "factors": factors, "unknown": unknown}


def meaningful(ev: dict, s: PovSource) -> bool:
    return s.analysed and bool(ev["personal"] or ev["unique"])


# ---------- the recommendation ----------


def payoff(facts: list[inc.Fact], w: Window) -> tuple[int | None, str]:
    """The last round-deciding HUD line in the window; else none."""
    xs = [f for f in facts if f.kind in PAYOFF_KINDS and not is_personal(f.kind, f.value)
          and w.in_ms <= f.main_ms <= w.out_ms]
    if not xs:
        return None, ""
    f = max(xs, key=lambda f: f.main_ms)
    return f.main_ms, _phrase(f)


def recommend(sources: list[PovSource], obs_by_media: dict[str, list[dict]], in_ms: int,
              out_ms: int, notes: list[str] | None = None) -> Recommendation:
    """`sources[0]` is the main recording."""
    isrc = [inc.Source(s.source_id, s.media_id, s.label, s.offset_ms, s.duration_ms, s.analysed)
            for s in sources]
    ev_all = []
    for s, i in zip(sources, isrc, strict=True):
        ev_all += inc.evidence_from_observations(obs_by_media.get(s.media_id, []), i)
    facts = inc.build_facts(ev_all)
    w = Window(in_ms, out_ms)
    w.payoff_ms, w.payoff_note = payoff(facts, w)
    after = w.payoff_ms if w.payoff_ms is not None else w.in_ms
    buys = [f.main_ms for f in facts if f.key == "phase:buy" and after < f.main_ms <= w.out_ms]
    if buys:
        w.evidence_end_ms = min(buys)
    cats = categorise(facts, sources, w)
    reports = []
    for s in sources:
        cov = coverage(s, w)
        ev = cats[s.label]
        reports.append(PovReport(
            s.source_id, s.media_id, s.label, s.role, s.sync, s.sync_note, s.analysed, cov,
            usefulness(s, cov, ev, w),
            {k: [_ref(f) for f in v] for k, v in ev.items()}))
    conflicts = []
    for g in inc.group([f for f in facts if w.in_ms <= f.main_ms <= w.out_ms]):
        conflicts += [c["message"] for c in inc.contradictions(g, {e.id: e for e in ev_all},
                                                               isrc) if not c.get("minor")]
    main, mr = sources[0], reports[0]
    reasons, blocked = [], []
    layout, pick, arrangement, swap = "main", None, None, False
    mcov = mr.coverage
    for s, r in zip(sources[1:], reports[1:], strict=True):
        why_not = []
        c = r.coverage
        if s.sync != "sure":
            why_not.append(f"{s.label}: sync {s.sync} ({s.sync_note})")
        mins = T["dual_min_coverage"]
        if c["fraction"] < mins or (c["key"] is not None and c["key"] < mins):
            why_not.append(f"{s.label}: covers {round(c['fraction'] * 100)}% of the window"
                           + (f", {round(c['key'] * 100)}% of the key moment"
                              if c["key"] is not None else ""))
        if mcov["fraction"] < mins:
            why_not.append(f"your POV covers only {round(mcov['fraction'] * 100)}%")
        both = meaningful(cats[main.label], main) and meaningful(cats[s.label], s)
        if not both:
            why_not.append("dual needs personal or unique evidence in both POVs: "
                           + ", ".join(x.label for x in (main, s)
                                       if not meaningful(cats[x.label], x)) + " has none"
                           + (" (not analysed)" if not (main.analysed and s.analysed) else ""))
        if not why_not:
            layout, pick = "dual", s
            gap = r.usefulness["score"] - mr.usefulness["score"]
            arrangement = "top_bottom" if abs(gap) <= T["pip_gap"] else "pip"
            swap = arrangement == "pip" and gap > 0
            reasons.append(f"both POVs show something of their own and cover the moment "
                           f"(usefulness {mr.usefulness['score']} vs {r.usefulness['score']})")
            reasons.append("stacked, as neither is clearly more useful" if arrangement ==
                           "top_bottom" else f"picture-in-picture with "
                           f"{s.label if swap else 'your POV'} full-screen, as it is "
                           f"{abs(gap)} points more useful")
            break
        blocked.append("dual: " + "; ".join(why_not))
        why_t = []
        if s.sync != "sure":
            why_t.append(f"sync {s.sync}")
        if c["fraction"] < T["teammate_min_coverage"]:
            why_t.append(f"covers {round(c['fraction'] * 100)}% of the window (needs "
                         f"{round(T['teammate_min_coverage'] * 100)}%)")
        lead = r.usefulness["score"] - mr.usefulness["score"]
        if lead < T["teammate_lead"]:
            why_t.append(f"{lead:+d} usefulness points vs your POV (needs "
                         f"+{T['teammate_lead']})")
        if not why_t:
            layout, pick = "teammate", s
            reasons.append(f"{s.label} covers the window and is {lead} points more useful: "
                           + "; ".join(f["note"] for f in r.usefulness["factors"]
                                       if f["factor"] in ("personal", "unique"))[:200])
            break
        blocked.append(f"{s.label} alone: " + "; ".join(why_t))
    if layout == "main":
        reasons.append("your POV (the default; it wins ties)"
                       + (f": {mr.usefulness['score']} usefulness" if len(sources) > 1 else ""))
        if len(sources) == 1:
            reasons.append("there is no teammate POV in this Short")
    notes = list(notes or [])
    if w.payoff_ms is None:
        notes.append("no round-deciding HUD line in the window, so the whole window is the "
                     "key moment")
    if w.evidence_end_ms is not None:
        notes.append(f"evidence after the buy phase at {w.evidence_end_ms / 1000:.1f} s is the "
                     "next round: not counted")
    notes.append("no vision: usefulness comes from HUD text and coverage, not from what the "
                 "picture shows")
    cuts, cut_notes = [], []
    if layout == "teammate":
        cut_notes.append("no mid-clip switches suggested: the teammate POV is recommended for "
                         "the whole window")
    elif len(sources) > 1:
        cuts, cut_notes = suggest_cuts(sources, cats, w)
        if layout == "dual" and cuts:
            cut_notes.insert(0, "an alternative to the dual layout: cuts apply to single-POV "
                             "layouts only")
    win = {"in_ms": in_ms, "out_ms": out_ms, "payoff_ms": w.payoff_ms,
           "payoff": w.payoff_note, "key": list(w.key),
           "evidence_end_ms": w.evidence_end_ms}
    return Recommendation(win, reports, layout, pick.source_id if pick else None, arrangement,
                          swap, reasons, blocked, conflicts, notes, cuts, cut_notes)


# ---------- F4b: mid-clip switches ----------


def _in(f: inc.Fact, a: int, b: int) -> bool:
    return f.main_ms < b and f.main_end_ms >= a


def _seg_points(ev: dict, a: int, b: int) -> tuple[float, list[inc.Fact]]:
    """Usefulness of one POV over [a, b): its own personal and unique evidence there."""
    pts, used = 0.0, []
    for k in ("personal", "unique"):
        xs = [f for f in ev[k] if _in(f, a, b)]
        if xs:
            pts += POINTS[k] * _scale(max(f.confidence for f in xs))
            used += xs
    return pts, used


def suggest_cuts(sources: list[PovSource], cats: dict[str, dict], w: Window
                 ) -> tuple[list[dict], list[str]]:
    """Switches away from your POV and back, for single-POV layouts. Conservative: a switch
    needs the teammate's *personal* evidence (its own HUD), sure sync, full coverage of the
    segment, a usefulness gain of `cut_min_gain` over your POV there, and your POV must not have
    evidence of its own then (it already tells that part). Unique global lines alone never
    switch: they say a line was readable, not that the picture is better. No cut within the
    payoff ± `payoff_guard_ms`, and the key moment stays on your POV (main wins ties). Cut times
    are on the window's clock (= clip time when the window is the clip)."""
    main = sources[0]
    notes: list[str] = []
    lo_w, hi_w, seg_min = w.in_ms, w.out_ms, T["cut_min_segment_ms"]
    k0, k1 = (w.payoff_ms - T["payoff_guard_ms"], w.payoff_ms + T["payoff_guard_ms"]) \
        if w.payoff_ms is not None else (None, None)
    cands = []
    for s in sources[1:]:
        ev = cats[s.label]
        if not s.analysed:
            notes.append(f"{s.label}: HUD not read, so no switch can be justified")
            continue
        if not ev["personal"]:
            notes.append(f"{s.label}: no evidence from its own HUD in the window"
                         + (" (only lines also readable elsewhere)" if ev["unique"] else ""))
            continue
        if s.sync != "sure":
            notes.append(f"{s.label}: not switched to, sync {s.sync} ({s.sync_note})")
            continue
        lo_s, hi_s = span_on_main(s)
        m = T["cut_cover_margin_ms"]
        for f in sorted(ev["personal"], key=lambda f: f.main_ms):
            a = f.main_ms - T["cut_lead_ms"]
            b = max(f.main_end_ms, f.main_ms) + T["cut_tail_ms"]
            if k0 is not None and a < k1 and b > k0:  # keep the key moment on your POV
                a, b = (a, k0) if f.main_ms < w.payoff_ms else (k1, b)
            a, b = max(a, lo_w), min(b, hi_w)
            if b - a < seg_min:  # widen to the minimum, away from the key moment
                need = seg_min - (b - a)
                if k0 is not None and b <= k0:
                    a = max(lo_w, a - need)
                else:
                    b = min(hi_w, b + need)
            if a - lo_w < seg_min:  # too little of your POV before: start on the teammate
                a = lo_w
            if hi_w - b < seg_min:
                b = hi_w
            why = None
            if b - a < seg_min:
                why = "too short a segment between the window edge and the key moment"
            elif lo_s > max(lo_w, a - m) or hi_s < min(hi_w, b + m):
                why = "the recording does not cover the whole segment"
            elif k0 is not None and (k0 < a < k1 or k0 < b < k1):
                why = "a cut would fall within 1 s of the payoff"
            elif _in(f, k0 or 0, k1 or 0) and k0 is not None:
                why = "the evidence is at the key moment, which stays on your POV"
            if why:
                notes.append(f"{s.label} at {f.main_ms / 1000:.1f} s ({_phrase(f)}): {why}")
                continue
            t_pts, used = _seg_points(ev, a, b)
            m_pts, m_used = _seg_points(cats[main.label], a, b)
            if m_used:
                notes.append(f"{s.label} at {f.main_ms / 1000:.1f} s: your POV has evidence of "
                             f"its own then ({_phrase(m_used[0])}), so it already tells it")
                continue
            gain = round(t_pts - m_pts)
            if gain < T["cut_min_gain"]:
                notes.append(f"{s.label} at {f.main_ms / 1000:.1f} s: {gain:+d} usefulness "
                             f"points (needs +{T['cut_min_gain']})")
                continue
            cands.append((gain, a, b, s, used))
    # one teammate's segments that overlap or nearly touch become one
    merged: list[tuple[int, int, int, PovSource, list]] = []
    for c in sorted(cands, key=lambda x: (x[3].source_id, x[1])):
        p = merged[-1] if merged else None
        across_key = k0 is not None and p is not None and p[2] <= k0 < k1 <= c[1]
        if p and p[3] is c[3] and c[1] <= p[2] + T["cut_spacing_ms"] and not across_key:
            merged[-1] = (max(p[0], c[0]), p[1], max(p[2], c[2]), p[3], p[4] + c[4])
        else:
            merged.append(c)
    cands = merged
    # best first; no overlap, cuts at least cut_spacing_ms apart
    chosen: list[tuple[int, int, int, PovSource, list]] = []
    for gain, a, b, s, used in sorted(cands, key=lambda x: (-x[0], x[1])):
        times = [t for _, x, y, _, _ in chosen for t in (x, y) if lo_w < t < hi_w]
        mine = [t for t in (a, b) if lo_w < t < hi_w]
        if any(a < y and b > x for _, x, y, _, _ in chosen):
            notes.append(f"{s.label} {a / 1000:.1f}–{b / 1000:.1f} s overlaps a better switch")
            continue
        if any(abs(t - u) < T["cut_spacing_ms"] for t in mine for u in times) or (
                len(mine) == 2 and mine[1] - mine[0] < T["cut_spacing_ms"]):
            notes.append(f"{s.label} {a / 1000:.1f}–{b / 1000:.1f} s: cuts would be less than "
                         f"{T['cut_spacing_ms'] / 1000:g} s apart")
            continue
        chosen.append((gain, a, b, s, used))
    cuts = []
    for gain, a, b, s, used in sorted(chosen, key=lambda x: x[1]):
        reason = (f"{s.label} {a / 1000:.1f}–{b / 1000:.1f} s: " + "; ".join(
            dict.fromkeys(_phrase(f) for f in used[:3])) + f" (+{gain} usefulness over your "
            "POV, which has "
            "no evidence of its own then)")
        ids = [i for f in used for i in f.evidence_ids]
        cuts.append({"at_ms": a - lo_w, "main_ms": a, "source_id": s.source_id,
                     "label": s.label, "gain": gain, "reason": reason, "evidence_ids": ids})
        if b < hi_w:
            cuts.append({"at_ms": b - lo_w, "main_ms": b, "source_id": main.source_id,
                         "label": main.label, "gain": 0, "reason": "back to your POV",
                         "evidence_ids": []})
    if not cuts:
        notes.insert(0, "no switch justified: your POV tells the whole window")
    return cuts, notes

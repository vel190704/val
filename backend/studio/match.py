"""J2: match-level view (D-063). Pure functions; the API feeds them rows.

- `rounds`: the main recording cut into rounds from what was on screen (F1a banners: BUY PHASE,
  round result, spike). Every boundary says what it rests on. A round whose result banner was not
  read says so. Nothing is guessed from the score or the clock, and round numbers are counted
  within this recording, not the match's own round numbers.
- `overlap_groups`: recordings, from different projects, whose time spans overlap (end = file
  mtime, start = end − duration). File times alone are weak evidence: they're shown as a
  suggestion. When both recordings were read by the HUD scan, their round-end / spike banners are
  lined up as a second, independent signal that can support or contradict the grouping.
  Grouping is never applied without the creator.
"""

from __future__ import annotations

from dataclasses import dataclass, field

MIN_OVERLAP = 0.5  # share of the shorter recording; back-to-back recordings are separate matches
BANNER_TOL_MS = 3000  # the same banner on two screens, after the time shift
MIN_BANNERS = 3  # fewer than this on either side: the HUD can't say
DEDUPE_MS = 8000  # one banner read on several frames
ROUND_END_TAIL_MS = 6000  # a round ends a little after its result banner shows


@dataclass
class Rec:
    project_id: str
    media_id: str
    name: str
    start_s: float  # unix time
    end_s: float
    banners: list[tuple[int, str]] = field(default_factory=list)  # (t_ms in recording, key)
    analysed: bool | None = None  # the HUD scan ran (None = unknown)

    @property
    def duration_s(self) -> float:
        return max(0.0, self.end_s - self.start_s)


# ---------------------------------------------------------------- observations → banners


def _value(o: dict) -> dict:
    return (o.get("corrected") if o.get("verdict") == "corrected" else o.get("value")) or {}


def banner_key(o: dict) -> str | None:
    """Same banner on every teammate's screen → same key. None = not a match-wide banner."""
    if o.get("verdict") == "rejected":
        return None
    v, k = _value(o), o.get("kind")
    if k == "round_end":
        side = v.get("winner") or v.get("result")
        return f"round_end:{side}" if side else "round_end"
    if k == "spike" and v.get("state") in ("planted", "defused", "detonated"):
        return f"spike:{v['state']}"
    if k == "phase" and v.get("phase") == "buy":
        return "phase:buy"
    return None


def banners(obs: list[dict]) -> list[tuple[int, str]]:
    """Match-wide banners in time order, one per showing (repeat readings merged)."""
    out: list[tuple[int, str]] = []
    for o in sorted(obs, key=lambda x: x["t_ms"]):
        k = banner_key(o)
        if k is None:
            continue
        if out and out[-1][1] == k and o["t_ms"] - out[-1][0] < DEDUPE_MS:
            continue
        out.append((int(o["t_ms"]), k))
    return out


# ---------------------------------------------------------------- rounds


def _mmss(ms: int) -> str:
    s = max(0, ms) // 1000
    return f"{s // 60}:{s % 60:02d}"


def rounds(obs: list[dict], duration_ms: int,
           analysed: bool | None = None) -> tuple[list[dict], list[str]]:
    """Rounds of one recording from its banners. Returns (rounds, notes)."""
    bs = banners(obs)
    notes: list[str] = []
    if not obs:
        if analysed:
            return [], ["the HUD was read but nothing was found on it: rounds can't be told "
                        "apart"]
        return [], ["the HUD of this recording hasn't been read yet (Clip step → Read the HUD)"]
    starts = [t for t, k in bs if k == "phase:buy"]
    ends = [(t, k) for t, k in bs if k.startswith("round_end")]
    if not starts and not ends:
        return [], ["no buy-phase or round-result banner was read: rounds can't be told apart"]
    # boundaries: a buy phase starts a round; a result banner ends the one in progress
    events = sorted([(t, "start", None) for t in starts] + [(t, "end", k) for t, k in ends])
    out: list[dict] = []
    cur: dict | None = None

    def open_round(t: int, basis: str) -> dict:
        return {"start_ms": t, "start_basis": basis, "end_ms": None, "end_basis": None,
                "result": None, "spike": []}

    for t, what, key in events:
        if what == "start":
            if cur is not None and cur["end_ms"] is None:
                cur["end_ms"], cur["end_basis"] = t, f"next buy phase at {_mmss(t)}"
                out.append(cur)
            elif cur is not None:
                cur["end_ms"] = min(cur["end_ms"], t)  # rounds never overlap
                out.append(cur)
            cur = open_round(t, f"BUY PHASE banner at {_mmss(t)}")
        else:
            if cur is None:
                cur = open_round(0 if not out else out[-1]["end_ms"],
                                 "recording start" if not out else "previous round's end")
            if cur["end_ms"] is not None:  # two results in a row: the buy phase wasn't read
                out.append(cur)
                cur = open_round(cur["end_ms"], "previous round's end (buy phase not read)")
            side = key.split(":", 1)[1] if ":" in key else None
            cur["result"] = {"banner": key, "side": side, "at_ms": t}
            cur["end_ms"] = min(duration_ms or t + ROUND_END_TAIL_MS, t + ROUND_END_TAIL_MS)
            cur["end_basis"] = f"result banner at {_mmss(t)}"
    if cur is not None:
        if cur["end_ms"] is None:
            cur["end_ms"], cur["end_basis"] = duration_ms or cur["start_ms"], "recording end"
        out.append(cur)
    spikes = [(t, k) for t, k in bs if k.startswith("spike:")]
    for i, r in enumerate(out, 1):
        r["n"] = i
        r["spike"] = [{"at_ms": t, "state": k.split(":", 1)[1]} for t, k in spikes
                      if r["start_ms"] <= t < r["end_ms"]]
        if r["result"] is None:
            r["note"] = "no result banner read for this round"
    notes.append("rounds are counted within this recording; the match's own round numbers "
                 "aren't read")
    return out, notes


def timeline(rnds: list[dict], incidents: list[dict], moments: list[dict]) -> dict:
    """Put incidents and moment candidates (main-recording times) into the rounds."""
    def where(t: int) -> int | None:
        for r in rnds:
            if r["start_ms"] <= t < r["end_ms"]:
                return r["n"]
        return None

    rows = [{**r, "incidents": [], "moments": []} for r in rnds]
    by_n = {r["n"]: r for r in rows}
    outside = {"incidents": [], "moments": []}
    for kind, items in (("incidents", incidents), ("moments", moments)):
        for it in items:
            if it.get("status") == "rejected":
                continue
            n = where(int(it["start_ms"]))
            (by_n[n][kind] if n in by_n else outside[kind]).append(it)
    best = sorted((m for m in moments if m.get("status") != "rejected"),
                  key=lambda m: -float((m.get("entertainment") or {}).get("score") or 0))[:3]
    return {"rounds": rows, "outside": outside,
            "best": [{**m, "round": where(int(m["start_ms"]))} for m in best]}


# ---------------------------------------------------------------- grouping


def overlap_share(a: Rec, b: Rec) -> float:
    ov = min(a.end_s, b.end_s) - max(a.start_s, b.start_s)
    short = min(a.duration_s, b.duration_s)
    return max(0.0, ov) / short if short > 0 else 0.0


def banner_agreement(a: Rec, b: Rec) -> dict | None:
    """Line b's banners up with a's using the file-time shift, then count banners that match
    within BANNER_TOL_MS. None = too few banners on either side to say anything."""
    if len(a.banners) < MIN_BANNERS or len(b.banners) < MIN_BANNERS:
        return None
    shift_ms = int(round((b.start_s - a.start_s) * 1000))  # b time + shift = a time
    # file clocks can be off by a few seconds between PCs: try small corrections, keep the best
    best = None
    for extra in range(-20000, 20001, 500):
        used: set[int] = set()
        hits = 0
        for tb, kb in b.banners:
            ta_want = tb + shift_ms + extra
            for i, (ta, ka) in enumerate(a.banners):
                if i not in used and ka == kb and abs(ta - ta_want) <= BANNER_TOL_MS:
                    used.add(i)
                    hits += 1
                    break
        if best is None or hits > best[0]:
            best = (hits, extra)
    hits, extra = best
    # only banners from the overlapping stretch can match
    lo, hi = max(a.start_s, b.start_s), min(a.end_s, b.end_s)
    in_a = sum(1 for t, _ in a.banners if lo <= a.start_s + t / 1000 <= hi)
    in_b = sum(1 for t, _ in b.banners if lo <= b.start_s + t / 1000 <= hi)
    denom = max(1, min(in_a, in_b))
    return {"matched": hits, "compared": denom, "share": round(min(1.0, hits / denom), 2),
            "clock_correction_ms": extra}


def pair_evidence(a: Rec, b: Rec) -> dict:
    share = overlap_share(a, b)
    ev = [f"file times overlap {share:.0%} of the shorter recording "
          "(end = file modified time, start = end − duration)"]
    d = abs(a.duration_s - b.duration_s)
    ev.append(f"lengths {_mmss(int(a.duration_s * 1000))} and {_mmss(int(b.duration_s * 1000))}"
              + (" (close)" if d <= 90 else ""))
    hud = banner_agreement(a, b)
    contradicts = False
    if hud is None:
        level = "weak"
        unread = [r.name for r in (a, b) if r.analysed is False]
        if unread:
            ev.append(f"HUD not compared: read the HUD of {' and '.join(unread)} for a second "
                      "signal")
        else:
            ev.append(f"HUD not compared: too few round / spike banners were read "
                      f"({len(a.banners)} and {len(b.banners)}; {MIN_BANNERS} each needed)")
    elif hud["share"] >= 0.6 and hud["matched"] >= MIN_BANNERS:
        level = "supported"
        ev.append(f"HUD agrees: {hud['matched']} of {hud['compared']} round / spike banners "
                  f"line up within {BANNER_TOL_MS // 1000} s")
    elif hud["share"] < 0.3:
        level, contradicts = "contradicted", True
        ev.append(f"HUD disagrees: only {hud['matched']} of {hud['compared']} banners line up; "
                  "these may be different matches")
    else:
        level = "weak"
        ev.append(f"HUD unclear: {hud['matched']} of {hud['compared']} banners line up")
    return {"a": a.media_id, "b": b.media_id, "overlap": round(share, 2), "level": level,
            "contradicts": contradicts, "hud": hud, "evidence": ev}


def overlap_groups(recs: list[Rec], dismissed: set[str] | None = None) -> list[dict]:
    """Connected recordings (pairwise overlap ≥ MIN_OVERLAP) spanning ≥ 2 projects."""
    dismissed = dismissed or set()
    n = len(recs)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    pairs: dict[tuple[int, int], dict] = {}
    for i in range(n):
        for j in range(i + 1, n):
            if recs[i].project_id == recs[j].project_id:
                continue
            if overlap_share(recs[i], recs[j]) >= MIN_OVERLAP:
                pairs[(i, j)] = pair_evidence(recs[i], recs[j])
                parent[find(i)] = find(j)
    comps: dict[int, list[int]] = {}
    for i in range(n):
        comps.setdefault(find(i), []).append(i)
    out = []
    for members in comps.values():
        projects = list(dict.fromkeys(recs[i].project_id for i in members))
        if len(projects) < 2:
            continue
        ps = [p for (i, j), p in pairs.items() if i in members and j in members]
        levels = {p["level"] for p in ps}
        level = ("contradicted" if "contradicted" in levels
                 else "supported" if levels == {"supported"} else "weak")
        key = "|".join(sorted(recs[i].media_id for i in members))
        if key in dismissed:
            continue
        out.append({
            "key": key, "level": level, "project_ids": projects,
            "recordings": [{"project_id": recs[i].project_id, "media_id": recs[i].media_id,
                            "name": recs[i].name, "start_s": recs[i].start_s,
                            "end_s": recs[i].end_s, "banners": len(recs[i].banners),
                            "analysed": recs[i].analysed}
                           for i in sorted(members, key=lambda k: recs[k].start_s)],
            "pairs": ps,
            "caveat": "file times change when a file is copied or re-saved, and PC clocks "
                      "differ: check before merging",
        })
    return sorted(out, key=lambda g: -min(r["start_s"] for r in g["recordings"]))

"""Changing the clip (E2): move every clip-timeline item with the clip's start, then clip it to the
new length. Mirrors packages/composition/src/rebase.ts (the meaning of each field is documented
there); pinned by rebase.cases.json, which tests/test_rebase.py writes and the TS tests read.

Works on the project.json dict (as saved / as the editor holds it). Integer arithmetic only.
"""

from __future__ import annotations

import copy
import math

from studio.schema.project import Composition
from studio.timeline import build_edit_list

MIN = {"cold_open": 300, "replay": 200, "speed_ramp": 100}


def _span(a: int, b: int, d: int, length: int, mn: int = 1) -> tuple[int, int, bool] | None:
    a2, b2 = a + d, b + d
    ca, cb = max(0, a2), min(length, b2)
    if cb - ca < mn:
        return None
    return ca, cb, ca != a2 or cb != b2


def _note(notes: list, what: str, id_: str, action: str, variant: str | None = None) -> None:
    n = {"what": what, "id": id_, "action": action}
    if variant:
        n["variant"] = variant
    notes.append(n)


def _hooks(h: dict, d: int, length: int, notes: list, variant: str | None = None) -> dict:
    out = dict(h)
    co = h.get("cold_open")
    if co:
        s = _span(co["from_ms"], co["to_ms"], d, length, MIN["cold_open"])
        if not s:
            _note(notes, "cold_open", "cold_open", "dropped", variant)
        elif s[2]:
            _note(notes, "cold_open", "cold_open", "trimmed", variant)
        out["cold_open"] = {**co, "from_ms": s[0], "to_ms": s[1]} if s else None
    out["freeze_frames"] = []
    for f in h["freeze_frames"]:
        t = f["at_ms"] + d
        if t < 0 or t >= length:
            _note(notes, "freeze", f["id"], "dropped", variant)
        else:
            out["freeze_frames"].append({**f, "at_ms": t})
    for key, kind in (("replays", "replay"), ("speed_ramps", "speed_ramp")):
        out[key] = []
        for r in h[key]:
            s = _span(r["from_ms"], r["to_ms"], d, length, MIN[kind])
            if not s:
                _note(notes, kind, r["id"], "dropped", variant)
                continue
            if s[2]:
                _note(notes, kind, r["id"], "trimmed", variant)
            out[key].append({**r, "from_ms": s[0], "to_ms": s[1]})
    return out


def _main_clip_time(c: Composition, out_ms: int) -> int | None:
    for p in build_edit_list(c).pieces:
        if p.kind == "main" and p.out_start_ms <= out_ms < p.out_end_ms:
            return p.src_start_ms + math.floor((out_ms - p.out_start_ms) * p.speed)
    return None


def _main_out_time(c: Composition, clip_ms: int) -> int | None:
    for p in build_edit_list(c).pieces:
        if p.kind == "main" and p.src_start_ms <= clip_ms < p.src_end_ms:
            if p.speed == 0:
                return p.out_start_ms
            return p.out_start_ms + math.floor((clip_ms - p.src_start_ms) / p.speed)
    return None


def _pov_cuts(cuts: list[dict], main: str, d: int, length: int, notes: list) -> list[dict]:
    """POV cuts move with the clip (they mark moments of the gameplay). A cut before the new
    start becomes a cut at 0 (its POV is what shows there); cuts at or after the new end go;
    a piece left shorter than 2.5 s is given to the piece before it (the first piece to the one
    after); neighbours on the same POV become one piece (the later cut goes)."""
    from studio.schema.layout import POV_CUT_MIN_SEGMENT_MS as MIN

    # pieces on the new clip: [start, end, source, cut id (None = the clip's own start)]
    segs, t, sid, cid = [], 0, main, None
    for x in cuts:
        segs.append((t + d, x["at_ms"] + d, sid, cid))
        t, sid, cid = x["at_ms"], x["source_id"], x["id"]
    segs.append((t + d, None, sid, cid))
    kept = []
    for a, b, sid, cid in segs:
        a2, b2 = max(0, a), length if b is None else min(length, b)
        if b2 > a2:
            kept.append([a2, b2, sid, cid])

    def merge(i: int, into: int) -> None:
        kept[into][0] = min(kept[into][0], kept[i][0])
        kept[into][1] = max(kept[into][1], kept[i][1])
        del kept[i]

    while True:
        same = next((i for i in range(1, len(kept)) if kept[i][2] == kept[i - 1][2]), None)
        if same is not None:
            merge(same, same - 1)
            continue
        short = next((i for i, k in enumerate(kept) if k[1] - k[0] < MIN), None)
        if short is None or len(kept) == 1:
            break
        merge(short, short - 1 if short else 1)
    out = [{"id": cid, "at_ms": a, "source_id": sid}
           for i, (a, _, sid, cid) in enumerate(kept)
           if cid is not None and not (i == 0 and sid == main)]
    at = {x["id"]: x["at_ms"] for x in out}
    for x in cuts:
        if x["id"] not in at:
            _note(notes, "pov_cut", x["id"], "dropped")
        elif at[x["id"]] != x["at_ms"] + d:
            _note(notes, "pov_cut", x["id"], "moved")
    return out


def _overlays(items: list[dict], d: int, length: int, notes: list) -> list[dict]:
    ovs = []
    for o in items:
        s = _span(o["start_ms"], o["end_ms"], d, length)
        # a sound effect has no "start partway" (it would play from its start, shifted)
        if not s or (o["type"] == "sfx" and o["start_ms"] + d < 0):
            _note(notes, "overlay", o["id"], "dropped")
            continue
        if s[2]:
            _note(notes, "overlay", o["id"], "trimmed")
        ovs.append({**o, "start_ms": s[0], "end_ms": s[1]})
    return ovs


def _music(m: dict, d: int, length: int, notes: list) -> dict:
    st = m["start_ms"] + d
    out = ({**m, "start_ms": st} if st >= 0 else
           {**m, "start_ms": 0, "source_offset_ms": m["source_offset_ms"] - st})
    if m.get("end_ms") is not None:  # D-068: the end stays on its moment of the gameplay;
        end = m["end_ms"] + d  # one at or before the (new) start would silence it: it goes
        if end <= out["start_ms"]:
            _note(notes, "music", "end", "dropped")
            end = None
        out["end_ms"] = end
    drops = []
    for i, dr in enumerate(m.get("drops") or []):
        sp = _span(dr["start_ms"], dr["end_ms"], d, length, 100)
        if not sp:
            _note(notes, "music", f"drop{i}", "dropped")
            continue
        if sp[2]:
            _note(notes, "music", f"drop{i}", "trimmed")
        drops.append({"start_ms": sp[0], "end_ms": sp[1]})
    out["drops"] = drops
    return out


def rebase_clip(doc: dict, in_ms: int, out_ms: int) -> tuple[dict, list[dict]]:
    """(doc with the clip set to [in_ms, out_ms] and every clip-timeline item rebased, notes)."""
    c = Composition.model_validate(doc)
    src = c.model_dump(mode="json")
    d = src["clip"]["in_ms"] - in_ms
    length = out_ms - in_ms
    notes: list[dict] = []
    n = copy.deepcopy(src)
    n["clip"] = {**src["clip"], "in_ms": in_ms, "out_ms": out_ms}

    segs = []
    for seg in src["captions"]["segments"]:
        s = _span(seg["start_ms"], seg["end_ms"], d, length)
        if not s:
            _note(notes, "caption", seg["id"], "dropped")
            continue
        # a word stays when its middle is inside the new clip (2x to stay in integers)
        words = [{**w, "s": max(0, w["s"] + d), "e": min(length, w["e"] + d)}
                 for w in seg["words"] if 0 <= w["s"] + w["e"] + 2 * d < 2 * length]
        if seg["words"] and not words:
            _note(notes, "caption", seg["id"], "dropped")
            continue
        lost = len(words) < len(seg["words"])
        if s[2] or lost:
            _note(notes, "caption", seg["id"], "trimmed")
        segs.append({**seg, "start_ms": s[0], "end_ms": s[1], "words": words,
                     "text": " ".join(w["w"] for w in words) if lost else seg["text"]})
    n["captions"]["segments"] = segs

    n["overlays"] = _overlays(src["overlays"], d, length, notes)

    n["hooks"] = _hooks(src["hooks"], d, length, notes)
    n["variants"] = [{**v, "hooks": _hooks(v["hooks"], d, length, notes, v["id"])}
                     for v in src["variants"]]

    tracks = []
    for t in src["audio"]["tracks"]:
        if t["kind"] in ("source", "speaker"):
            tracks.append(t)
            continue
        st = t["start_ms"] + d
        if st < 0:
            _note(notes, "audio", t["id"], "moved")
        elif st >= length:
            _note(notes, "audio", t["id"], "dropped")
        tracks.append({**t, "start_ms": max(0, st)})
    n["audio"]["tracks"] = tracks

    if src["audio"]["music"]:
        n["audio"]["music"] = _music(src["audio"]["music"], d, length, notes)

    lay = src["layout"]
    if lay.get("pov_cuts"):
        n["layout"] = {**lay, "pov_cuts": _pov_cuts(lay["pov_cuts"], src["clip"]["source_id"],
                                                    d, length, notes)}

    # F7: a variant's own POV cuts, memes and music move like the Short's
    for i, v in enumerate(src["variants"]):
        vn: list[dict] = []
        nv = n["variants"][i]
        if (v.get("layout") or {}).get("pov_cuts"):
            nv["layout"] = {**v["layout"], "pov_cuts": _pov_cuts(
                v["layout"]["pov_cuts"], src["clip"]["source_id"], d, length, vn)}
        if v.get("memes"):
            nv["memes"] = _overlays(v["memes"], d, length, vn)
        if v.get("music"):
            nv["music"] = _music(v["music"], d, length, vn)
        notes += [{**x, "variant": v["id"]} for x in vn]

    cover = src["publish"]["cover_ms"]
    if cover is not None:
        ct = _main_clip_time(c, cover)
        nt = None if ct is None else ct + d
        out = (None if nt is None or nt < 0 or nt >= length
               else _main_out_time(Composition.model_validate(n), nt))
        if out is None:
            _note(notes, "cover", "cover", "dropped")
        n["publish"] = {**src["publish"], "cover_ms": out}
    return n, notes

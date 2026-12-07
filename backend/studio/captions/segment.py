"""Words -> readable caption lines.

Rules (defaults): 2–5 words, ≤ 28 chars, ≤ 1.8 s per line; break on pauses ≥ 350 ms and after
sentence punctuation; never leave a lone trailing word if it fits in the previous line; keep
each line on screen ≥ 500 ms (without overlapping the next one).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from statistics import mean

from studio.schema.captions import CaptionSegment, Word

_STRONG = re.compile(r"[.?!…]$")
_WEAK = re.compile(r"[,;:]$")


@dataclass(frozen=True)
class SegmentRules:
    max_words: int = 5
    min_words: int = 2
    max_chars: int = 28
    max_dur_ms: int = 1800
    pause_ms: int = 350
    min_dur_ms: int = 500
    tail_ms: int = 150  # keep a line up a little after its last word
    uncertain_below: float = 0.55  # mean word confidence
    uncertain_word_below: float = 0.25  # any single word this unsure flags the line


@dataclass
class _W:
    w: str
    s: int
    e: int
    p: float | None = None


def _chars(group: list[_W]) -> int:
    return sum(len(x.w) for x in group) + max(0, len(group) - 1)


def group_words(words: list[_W], r: SegmentRules) -> list[list[_W]]:
    groups: list[list[_W]] = []
    cur: list[_W] = []
    for w in words:
        if cur:
            gap = w.s - cur[-1].e
            too_long = (w.e - cur[0].s) > r.max_dur_ms
            too_wide = _chars(cur) + 1 + len(w.w) > r.max_chars
            if gap >= r.pause_ms or len(cur) >= r.max_words or too_long or too_wide:
                groups.append(cur)
                cur = []
        cur.append(w)
        if _STRONG.search(w.w) or (_WEAK.search(w.w) and len(cur) >= r.min_words):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)

    # merge lone words into a neighbour when they fit and aren't separated by a long pause
    merged: list[list[_W]] = []
    for g in groups:
        if (len(g) == 1 and merged and len(merged[-1]) < r.max_words + 1
                and g[0].s - merged[-1][-1].e < r.pause_ms
                and _chars(merged[-1]) + 1 + len(g[0].w) <= r.max_chars + 4
                and not _STRONG.search(merged[-1][-1].w)):
            merged[-1] = merged[-1] + g
        else:
            merged.append(g)
    return merged


def _clean_text(group: list[_W]) -> str:
    text = " ".join(x.w for x in group)
    return re.sub(r"[.,;:]+$", "", text)  # keep ? and ! — they carry tone


def segment_words(
    words: list[Word] | list[dict] | list, *, rules: SegmentRules = SegmentRules(),
    clip_duration_ms: int | None = None, id_prefix: str = "c",
    speaker_player_id: str | None = None,
) -> list[CaptionSegment]:
    ws: list[_W] = []
    for x in words:
        d = x if isinstance(x, dict) else x.model_dump()
        t = str(d["w"]).strip()
        if t:
            ws.append(_W(t, int(d["s"]), int(d["e"]), d.get("p")))
    ws.sort(key=lambda x: x.s)
    if clip_duration_ms is not None:
        ws = [w for w in ws if w.s < clip_duration_ms]
    groups = group_words(ws, rules)
    segs: list[CaptionSegment] = []
    for i, g in enumerate(groups):
        start = g[0].s
        end = max(g[-1].e + rules.tail_ms, start + rules.min_dur_ms)
        nxt = groups[i + 1][0].s if i + 1 < len(groups) else None
        if nxt is not None:
            end = min(end, nxt)
        if clip_duration_ms is not None:
            end = min(end, clip_duration_ms)
        end = max(end, start + 1)
        probs = [w.p for w in g if w.p is not None]
        segs.append(CaptionSegment(
            id=f"{id_prefix}{i + 1}", start_ms=start, end_ms=end, text=_clean_text(g),
            words=[Word(w=w.w, s=w.s, e=w.e, p=w.p, emph=w.w.endswith("!")) for w in g],
            speaker_player_id=speaker_player_id,
            uncertain=bool(probs) and (mean(probs) < rules.uncertain_below
                                       or min(probs) < rules.uncertain_word_below),
        ))
    return segs


def script_words(text: str, duration_ms: int, start_ms: int = 0) -> list[dict]:
    """Approximate word timings for a script with no word boundaries: spread the duration
    proportionally to word length (+1 for the gap), which tracks speech well enough."""
    toks = text.split()
    if not toks or duration_ms <= 0:
        return []
    weights = [len(t) + 1 for t in toks]
    total = sum(weights)
    out, t = [], float(start_ms)
    for tok, wgt in zip(toks, weights, strict=True):
        d = duration_ms * wgt / total
        out.append({"w": tok, "s": round(t), "e": round(t + d * 0.9)})
        t += d
    return out

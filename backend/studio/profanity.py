"""Profanity filter (phase C). Mirrors packages/composition/src/profanity.ts (on-screen masking
is done there); `profanity.cases.json` pins both. Here: where to silence swear words in the
voice tracks, from the captions' word times, on the output timeline."""

from __future__ import annotations

import re

from studio.schema import Composition
from studio.timeline import EditList

# keep in sync with profanity.ts (test_profanity checks the lists are equal)
STEMS = ["fuck", "shit", "bitch", "cunt", "asshole", "bastard", "dickhead", "wanker", "bollocks",
         "motherf"]
WORDS = ["ass", "dick", "cock", "piss", "twat", "prick", "slut", "whore", "fck", "fk", "fuk", "sht",
         "wtf", "stfu", "bs"]
ENDINGS = ["", "s", "es", "ed", "ing", "er", "ers", "y"]
PAD_MS = 40  # a little before/after the word: Whisper's word edges are approximate

_WORD = re.compile(r"[A-Za-z][A-Za-z'’]*")


def _norm(w: str) -> str:
    return re.sub(r"[^a-z]", "", w.lower())


def _squeeze(w: str) -> str:
    return re.sub(r"(.)\1{2,}", r"\1", w)


def is_profane(word: str, extra: list[str] | None = None) -> bool:
    n = _norm(word)
    if not n:
        return False
    words = WORDS + [e for e in (_norm(x) for x in extra or []) if e]
    for v in {n, _squeeze(n)}:
        if any(s in v for s in STEMS):
            return True
        if any(v == w + e for w in words for e in ENDINGS):
            return True
    return False


def mask_word(word: str) -> str:
    out, seen = [], False
    for ch in word:
        if ch.isascii() and ch.isalpha():
            out.append(ch if not seen else "*")
            seen = True
        else:
            out.append(ch)
    return "".join(out)


def mask_text(text: str, extra: list[str] | None = None) -> str:
    return _WORD.sub(lambda m: mask_word(m[0]) if is_profane(m[0], extra) else m[0], text)


def bleep_ranges(c: Composition, el: EditList) -> tuple[list[tuple[int, int]], int]:
    """Output-time ranges to silence (every time the clip range plays: teaser, replays), merged,
    and how many swear words had no word times (lines typed by hand can't be bleeped)."""
    extra = c.profanity.extra_words
    clip: list[tuple[int, int]] = []
    untimed = 0
    for seg in c.captions.segments:
        if seg.words:
            clip += [(max(0, w.s - PAD_MS), w.e + PAD_MS) for w in seg.words
                     if any(is_profane(t, extra) for t in _WORD.findall(w.w))]
        else:
            untimed += sum(1 for t in _WORD.findall(seg.text) if is_profane(t, extra))
    out: list[tuple[int, int]] = []
    for a, b in clip:
        for p in el.pieces:
            if p.speed <= 0:
                continue
            lo, hi = max(a, p.src_start_ms), min(b, p.src_end_ms)
            if hi > lo:
                out.append((p.out_start_ms + round((lo - p.src_start_ms) / p.speed),
                            p.out_start_ms + round((hi - p.src_start_ms) / p.speed)))
    merged: list[tuple[int, int]] = []
    for a, b in sorted(out):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged, untimed


def voice_track_ids(c: Composition) -> set[str]:
    """Tracks with people talking: the ones the captions were transcribed from, speaker files and
    narration (or, if nothing was transcribed, tracks labelled as comms / mic)."""
    ids = set(c.captions.transcript_track_ids)
    for t in c.audio.tracks:
        if t.kind in ("speaker", "narration"):
            ids.add(t.id)
        elif not c.captions.transcript_track_ids and t.label in ("voice_chat", "my_mic"):
            ids.add(t.id)
    return ids

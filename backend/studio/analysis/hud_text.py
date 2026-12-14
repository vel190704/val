"""VALORANT HUD text -> labelled readings. Pure functions, no OCR here.

OCR on game footage drops spaces ("BUYPHASE"), merges an icon into a name ("atPayithran") and
misreads letters, so matching is on letters only and fuzzy. A reading says what text was on
screen; it never says why (a killfeed row with two names is not "A killed B", rule 6).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher


@dataclass(frozen=True)
class Region:
    """A part of the recording, as fractions of the frame."""

    name: str
    x: float
    y: float
    w: float
    h: float
    every_ms: int  # read at most this often while the region keeps changing


# VALORANT at default HUD settings (16:9). Checked on real replay recordings (D-044).
REGIONS = (
    Region("banner", 0.25, 0.09, 0.50, 0.19, 1000),  # round result, spike, defusing, buy phase
    Region("killfeed", 0.68, 0.06, 0.32, 0.26, 1000),
    Region("callout", 0.0, 0.0, 0.30, 0.07, 3000),  # minimap location ("C Long")
    Region("health", 0.25, 0.89, 0.12, 0.10, 1000),
)
REGION = {r.name: r for r in REGIONS}


@dataclass(frozen=True)
class Reading:
    """One thing read in one frame: `key` groups readings of the same thing over time."""

    kind: str
    key: str
    value: dict
    text: str
    conf: float


def letters(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


# banner phrase (letters only) -> (kind, value)
BANNERS: dict[str, tuple[str, dict]] = {
    "ATTACKERSWIN": ("round_end", {"winner": "attackers"}),
    "ATTACKERSWON": ("round_end", {"winner": "attackers"}),
    "DEFENDERSWIN": ("round_end", {"winner": "defenders"}),
    "DEFENDERSWON": ("round_end", {"winner": "defenders"}),
    "ROUNDWIN": ("round_end", {"result": "win"}),
    "ROUNDWON": ("round_end", {"result": "win"}),
    "ROUNDLOSS": ("round_end", {"result": "loss"}),
    "ROUNDLOST": ("round_end", {"result": "loss"}),
    "SPIKEPLANTED": ("spike", {"state": "planted"}),
    "SPIKEDEFUSED": ("spike", {"state": "defused"}),
    "SPIKEDETONATED": ("spike", {"state": "detonated"}),
    "BUYPHASE": ("phase", {"phase": "buy"}),
    "MATCHPOINT": ("phase", {"phase": "match_point"}),
    "LASTROUND": ("phase", {"phase": "last_round"}),
    "YOUHAVETHESPIKE": ("spike", {"state": "carrying"}),
    "CLUTCH": ("callout_banner", {"text": "clutch"}),
    "TEAMACE": ("callout_banner", {"text": "team ace"}),
    "ACE": ("callout_banner", {"text": "ace"}),
    "FLAWLESS": ("callout_banner", {"text": "flawless"}),
    "THRIFTY": ("callout_banner", {"text": "thrifty"}),
}
ACTIONS = {"DEFUSING": "defusing", "PLANTING": "planting"}
MIN_RATIO = 0.82


def parse_banner(text: str, conf: float, parts: int = 1) -> Reading | None:
    """One OCR line from the banner region."""
    t = letters(text)
    if len(t) < 3:
        return None
    # "<name> DEFUSING" / "<name> PLANTING": the action word at the end, a name before it
    for word, action in ACTIONS.items():
        tail = t[-len(word):]
        if len(t) > len(word) + 1 and _ratio(tail, word) >= MIN_RATIO:
            raw = re.sub(rf"(?i)\s*{word[:4]}\w*\s*$", "", text.strip()).strip(" .-")
            return Reading("player_action", f"{action}", {"action": action, "name_text": raw},
                           text, conf * _ratio(tail, word))
    best, score = None, 0.0
    for phrase in BANNERS:
        # short callouts must match whole; long phrases may be read with a letter missing
        if len(phrase) <= 6 and t != phrase:
            continue
        r = _ratio(t, phrase)
        if r > score:
            best, score = phrase, r
    if best is None or score < MIN_RATIO:
        return None
    kind, value = BANNERS[best]
    return Reading(kind, f"{kind}:{best}", dict(value), text, conf * score)


def _name_like(w: str) -> bool:
    return sum(ch.isalpha() for ch in w) >= 3


def parse_killfeed_row(text: str, conf: float, parts: int = 1) -> Reading | None:
    """A killfeed row: the names it shows, as read. Who killed whom is not read (icons).
    A row is two names (killer, victim) read as separate boxes around the weapon icon; other
    text in that corner (cooldown numbers, one-box overlays like "Shooting Error") is dropped."""
    words = [w for w in re.split(r"\s+", text.strip()) if _name_like(w)]
    if len(words) < 2 or parts < 2:
        return None
    return Reading("killfeed_entry", "killfeed:" + letters(text)[:24], {"names_text": words},
                   text, conf)


def parse_callout(text: str, conf: float, parts: int = 1) -> Reading | None:
    """The minimap location name ("C Long", "A Site"). Numbers and timers are not locations."""
    t = text.strip()
    if len(letters(t)) < 3 or re.search(r"\d", t):
        return None
    return Reading("location", "location:" + letters(t), {"name_text": t}, t, conf)


def parse_health(text: str, conf: float, parts: int = 1) -> Reading | None:
    """The health number (0-100). The row reads "<shield> <health>" ("50 100"), sometimes with
    an icon read as a character ("$83"); the last number is the health. Runs of digits glued
    together ("50100") are ambiguous and dropped."""
    m = re.search(r"(?:^|[^\d])(\d{1,3})\D*$", text.strip())
    if not m:
        return None
    t = m.group(1)
    v = int(t)
    if not 0 <= v <= 100:
        return None
    return Reading("health", "health", {"hp": v}, t, conf)


PARSERS = {"banner": parse_banner, "killfeed": parse_killfeed_row, "callout": parse_callout,
           "health": parse_health}

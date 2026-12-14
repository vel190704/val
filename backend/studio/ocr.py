"""Local OCR for M4: read in-game chat from the recording and player names from a scoreboard.

Everything here produces *drafts* (rule 4): the creator confirms each chat line and each roster
match. The OCR engine is pluggable; the default is RapidOCR (PP-OCR models on onnxruntime), an
optional extra (`uv --directory backend sync --extra ocr`). Parsing,
grouping and matching are pure functions, testable without any engine.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal, Protocol

import numpy as np

Channel = Literal["team", "all", "party"]


@dataclass(frozen=True)
class OcrBox:
    text: str
    conf: float  # 0..1
    x0: float
    y0: float
    x1: float
    y1: float


class OcrEngine(Protocol):
    def read(self, image: Path | np.ndarray) -> list[OcrBox]: ...  # a file or an RGB array


class OcrUnavailable(RuntimeError):
    pass


_override: OcrEngine | None = None


def set_engine(engine: OcrEngine | None) -> None:
    """Tests (and future engines) plug in here."""
    global _override
    _override = engine


class _Rapid:
    def __init__(self, **kw: object) -> None:
        from rapidocr_onnxruntime import RapidOCR  # optional install

        self._r = RapidOCR(**kw)

    def read(self, image: Path | np.ndarray) -> list[OcrBox]:
        # RapidOCR takes a path or a BGR array
        result, _ = self._r(str(image) if isinstance(image, Path) else image[..., ::-1].copy())
        out = []
        for box, text, score in result or []:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            out.append(OcrBox(str(text), float(score), min(xs), min(ys), max(xs), max(ys)))
        return out


_rapid: dict[str, _Rapid] = {}
# "default": whole frames / upscaled regions (chat, scoreboard, replay clock).
# "crops": small HUD crops (analysis/scan.py). RapidOCR's detector scales the *shortest* side up
# to 736 px by default, which turns a 50x384 strip into ~736x5600 and costs ~1 s; limiting the
# longest side reads the same text 12-25x faster.
PROFILES: dict[str, dict] = {"default": {},
                             "crops": {"det_limit_type": "max", "det_limit_side_len": 960}}


def get_engine(profile: str = "default") -> OcrEngine:
    if _override is not None:
        return _override
    if profile not in _rapid:
        try:
            _rapid[profile] = _Rapid(**PROFILES[profile])
        except ImportError as e:
            raise OcrUnavailable(
                "OCR isn't installed. It needs RapidOCR (about 100 MB, runs locally): "
                "`uv --directory backend sync --extra ocr` (or `make setup`), "
                "then restart the worker."
            ) from e
    return _rapid[profile]


# ---------- text rows ----------


@dataclass(frozen=True)
class Row:
    text: str
    conf: float
    y: float  # vertical centre (px)
    parts: int = 1  # how many OCR boxes were joined (a killfeed row: name | icon | name)


def group_rows(boxes: Iterable[OcrBox]) -> list[Row]:
    """OCR engines often split one chat line into several boxes (channel / name / message).
    Boxes whose vertical centres fall within half a line height are joined left to right."""
    bs = sorted(boxes, key=lambda b: (b.y0 + b.y1) / 2)
    rows: list[list[OcrBox]] = []
    for b in bs:
        cy, h = (b.y0 + b.y1) / 2, max(1.0, b.y1 - b.y0)
        if rows:
            last = rows[-1]
            ly = sum((x.y0 + x.y1) / 2 for x in last) / len(last)
            if abs(cy - ly) <= h / 2:
                last.append(b)
                continue
        rows.append([b])
    out = []
    for r in rows:
        r.sort(key=lambda b: b.x0)
        text = " ".join(b.text.strip() for b in r if b.text.strip())
        conf = min(b.conf for b in r)
        out.append(Row(text, conf, sum((b.y0 + b.y1) / 2 for b in r) / len(r), len(r)))
    return [r for r in out if r.text]


# ---------- chat ----------

# OCR'd channel tags are often slightly off ("Tearn", "Al1", "Parly"); brackets vary.
_CH = r"[\(\[\{<]\s*(?P<ch>t[e3][a@]?[mrn]{1,2}|a[l1i|]{1,2}|p[a@]r[tl1]y)\s*[\)\]\}>]"
_PREFIX = re.compile(rf"^\s*{_CH}\s*(?P<name>[^:;]{{1,40}}?)\s*[:;]\s*(?P<msg>.+?)\s*$", re.I)
_SUFFIX = re.compile(
    rf"^\s*(?P<name>[^:;\(\[\{{<]{{1,40}}?)\s*{_CH}\s*[:;]\s*(?P<msg>.+?)\s*$", re.I
)


def _channel(tag: str) -> Channel:
    t = tag.lower()
    return "team" if t.startswith("t") else "party" if t.startswith("p") else "all"


@dataclass(frozen=True)
class ChatLine:
    channel: Channel
    sender: str
    message: str


def parse_chat_line(text: str) -> ChatLine | None:
    """`(Team) Name: msg`, `[All] Name: msg` or `Name (Party): msg`. Lines without a channel tag
    (system messages, kill notices) are ignored on purpose: better a missed line than a made-up
    one (rule 6)."""
    m = _PREFIX.match(text) or _SUFFIX.match(text)
    if not m:
        return None
    name, msg = m.group("name").strip(" .-"), m.group("msg").strip()
    if not name or not msg or not re.search(r"\w", name):
        return None
    return ChatLine(_channel(m.group("ch")), name, msg)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, _norm(a), _norm(b)).ratio()


@dataclass
class ChatDraft:
    channel: Channel
    sender: str
    message: str
    first_ms: int
    last_ms: int
    conf: float
    frames: int = 1
    player_id: str | None = None
    uncertain: bool = False
    variants: list[str] = field(default_factory=list)


def merge_chat(
    frames: Sequence[tuple[int, Sequence[Row]]], min_conf: float = 0.5
) -> list[ChatDraft]:
    """One draft per distinct message across sampled frames (a chat line stays on screen for
    seconds). Near-identical OCR readings (≥ 0.85 similar) are the same message; the most
    confident reading wins. Ordered by first appearance."""
    drafts: list[ChatDraft] = []
    for t_ms, rows in sorted(frames, key=lambda f: f[0]):
        for r in rows:
            if r.conf < min_conf:
                continue
            line = parse_chat_line(r.text)
            if line is None:
                continue
            hit = next(
                (
                    d
                    for d in drafts
                    if similar(d.sender, line.sender) >= 0.8
                    and similar(d.message, line.message) >= 0.85
                ),
                None,
            )
            if hit is None:
                drafts.append(
                    ChatDraft(line.channel, line.sender, line.message, t_ms, t_ms, r.conf)
                )
                continue
            hit.last_ms = max(hit.last_ms, t_ms)
            hit.frames += 1
            if r.conf > hit.conf:
                hit.variants.append(f"{hit.sender}: {hit.message}")
                hit.channel, hit.sender, hit.message, hit.conf = (
                    line.channel,
                    line.sender,
                    line.message,
                    r.conf,
                )
    for d in drafts:
        d.uncertain = d.conf < 0.85 or d.frames < 2
    return sorted(drafts, key=lambda d: d.first_ms)


# ---------- names ----------


def _name_key(n: str) -> str:
    return _norm(n.split("#")[0])


def match_player(
    name: str, players: Sequence[tuple[str, str]], threshold: float = 0.8
) -> tuple[str | None, float]:
    """Best (player_id, score) for an OCR'd name among (id, username) pairs; the #TAG is ignored
    (the scoreboard and chat don't show it)."""
    best: tuple[str | None, float] = (None, 0.0)
    k = _name_key(name)
    for pid, username in players:
        sc = SequenceMatcher(None, k, _name_key(username)).ratio()
        if sc > best[1]:
            best = (pid, sc)
    return best if best[1] >= threshold else (None, best[1])


_HEADERS = {
    "agent",
    "score",
    "acs",
    "k",
    "d",
    "a",
    "kda",
    "econ",
    "loadout",
    "ping",
    "first bloods",
    "plants",
    "defuses",
    "ult",
    "team",
    "enemy",
    "rating",
    "combat score",
    "kills",
    "deaths",
    "assists",
    "credits",
    "match",
    "round",
    "spike",
    "attackers",
    "defenders",
    "scoreboard",
}


@dataclass
class NameCandidate:
    text: str
    conf: float
    player_id: str | None
    username: str | None
    score: float
    y: float


def scoreboard_names(
    rows: Sequence[Row], players: Sequence[tuple[str, str]]
) -> list[NameCandidate]:
    """Name-like text from a scoreboard screenshot, each matched against known players. Agent
    icons aren't read (that's image matching of Riot art): the creator picks agents."""
    seen: set[str] = set()
    out = []
    by_id = dict(players)
    for r in rows:
        # a scoreboard row reads "Name 245 18 / 9 / 4 3,900": take the leading name part
        head = re.split(r"\s{2,}|\s(?=\d)", r.text.strip())[0].strip(" |.-")
        if (
            len(head) < 3
            or len(head) > 24
            or not re.search(r"[A-Za-z]", head)
            or _norm(head) in _HEADERS
            or _name_key(head) in seen
        ):
            continue
        seen.add(_name_key(head))
        pid, sc = match_player(head, players)
        if pid is not None:
            if pid in seen:  # a second reading of a player we already have
                continue
            seen.add(pid)
        out.append(
            NameCandidate(head, r.conf, pid, by_id.get(pid) if pid else None, round(sc, 2), r.y)
        )
    return out


# ---------- frames ----------


@dataclass(frozen=True)
class Region:
    """A rectangle of the *source* frame, in fractions."""

    x: float
    y: float
    w: float
    h: float


# VALORANT's chat box at default HUD settings on 16:9 (left side, above the ability bar).
# An assumption: chat position/size are user settings, so the editor lets the creator adjust it.
CHAT_REGION = Region(0.01, 0.55, 0.36, 0.30)


def sample_frames_args(
    src: Path, start_ms: int, dur_ms: int, region: Region, fps: float, out_pattern: Path
) -> list[str | Path]:
    """Crop the region at `fps` frames per second, upscaled 2× (small chat text OCRs far better)."""
    vf = (
        f"fps={fps},crop=iw*{region.w:.4f}:ih*{region.h:.4f}:iw*{region.x:.4f}:ih*{region.y:.4f},"
        "scale=iw*2:ih*2:flags=bicubic"
    )
    return [
        "-ss",
        f"{max(0, start_ms) / 1000:.3f}",
        "-t",
        f"{dur_ms / 1000:.3f}",
        "-i",
        src,
        "-vf",
        vf,
        "-an",
        "-start_number",
        "0",
        out_pattern,
    ]


def frame_grab_args(src: Path, at_ms: int, out: Path) -> list[str | Path]:
    return ["-ss", f"{max(0, at_ms) / 1000:.3f}", "-i", src, "-frames:v", "1", "-an", out]

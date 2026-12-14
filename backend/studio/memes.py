"""Context-aware meme suggestions (F5, D-049). Pure apart from `library_infos`.

A meme fits a moment when what it is for (its emotions, set by the creator or read from its tags
through SYNONYMS) matches a category the moment's evidence supports (analysis/context.py).
Assets with an unknown licence are never suggested; a meme whose emotions contradict the moment
(a celebration meme for a lost round) is left out; memes used in this or recent Shorts score less.
Placement on the canvas is the editor's: it uses the same free-spot search as a meme added by
hand (no HUD, no YouTube buttons, nothing else on screen then).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from studio.analysis.context import CATEGORIES, MomentContext

EMOTIONS = set(CATEGORIES)

# tag word -> emotions it suggests (a tag can suggest several)
SYNONYMS: dict[str, tuple[str, ...]] = {
    "lol": ("funny_communication",), "laugh": ("funny_communication",),
    "laughing": ("funny_communication",), "funny": ("funny_communication",),
    "haha": ("funny_communication",), "joke": ("funny_communication",),
    "win": ("celebration",), "gg": ("celebration",), "dance": ("celebration",),
    "party": ("celebration",), "celebrate": ("celebration",), "hype": ("celebration",),
    "victory": ("celebration",), "yes": ("celebration",),
    "rage": ("frustration",), "angry": ("frustration",), "mad": ("frustration",),
    "tilt": ("frustration",), "tilted": ("frustration",), "facepalm": ("frustration",
                                                                      "embarrassing_failure"),
    "sad": ("frustration",), "cry": ("frustration",),
    "shock": ("surprise",), "shocked": ("surprise",), "wow": ("surprise",),
    "surprised": ("surprise",), "what": ("surprise", "confusion"), "omg": ("surprise",),
    "fail": ("embarrassing_failure",), "cringe": ("embarrassing_failure",),
    "oops": ("embarrassing_failure",), "bruh": ("embarrassing_failure",),
    "clown": ("embarrassing_failure",), "trash": ("embarrassing_failure",),
    "noob": ("embarrassing_failure",), "throw": ("embarrassing_failure",),
    "clutch": ("clutch", "impressive_gameplay"), "ez": ("impressive_gameplay",),
    "goat": ("impressive_gameplay",), "cool": ("impressive_gameplay",),
    "sunglasses": ("impressive_gameplay",), "pro": ("impressive_gameplay",),
    "insane": ("impressive_gameplay", "surprise"),
    "scared": ("panic",), "panic": ("panic",), "run": ("panic",), "help": ("panic",),
    "confused": ("confusion",), "huh": ("confusion",), "math": ("confusion",),
    "silence": ("awkward_silence",), "crickets": ("awkward_silence",),
    "awkward": ("awkward_silence",),
    "betray": ("teammate_betrayal",), "traitor": ("teammate_betrayal",),
    "lucky": ("unexpected_success", "unexpected_outcome"),
    "unexpected": ("unexpected_outcome",), "plot": ("unexpected_outcome",),
    "close": ("unexpected_outcome",),
}
# a meme for one of these would contradict a moment in the other
CONTRADICTS: dict[str, set[str]] = {
    "celebration": {"frustration", "embarrassing_failure"},
    "frustration": {"celebration", "unexpected_success"},
    "embarrassing_failure": {"celebration", "impressive_gameplay", "unexpected_success"},
    "impressive_gameplay": {"embarrassing_failure"},
    "unexpected_success": {"embarrassing_failure", "frustration"},
}
# entrance / motion per category
MOTION = {
    "surprise": ("pop", "shake"), "celebration": ("bounce", "pulse"),
    "frustration": ("pop", "shake"), "funny_communication": ("pop", "bob"),
    "impressive_gameplay": ("pop", "pulse"), "clutch": ("bounce", "pulse"),
    "awkward_silence": ("fade", "none"), "embarrassing_failure": ("pop", "bob"),
    "unexpected_outcome": ("pop", "shake"), "unexpected_success": ("bounce", "pulse"),
    "panic": ("pop", "shake"),
}
UNKNOWN_LICENCES = {"", "unknown", "?", "none", "n/a"}
MAX_PER_SHORT = 3
MIN_GAP_MS = 6000
MIN_FIT = 0.25  # weaker matches aren't offered


def split(s: str | None) -> list[str]:
    return [x for x in (s or "").split(",") if x]


def emotions_from_tags(tags: list[str]) -> list[str]:
    out: list[str] = []
    for t in tags:
        for w in [t, *t.replace("-", " ").replace("_", " ").split()]:
            w = w.lower()
            if w in EMOTIONS:
                out.append(w)
            out += SYNONYMS.get(w, ())
    return list(dict.fromkeys(out))


@dataclass
class AssetInfo:
    id: str
    kind: str  # meme_image | meme_video | sfx
    name: str
    tags: list[str]
    emotions: list[str]  # explicit (the creator's)
    description: str
    licence: str
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    has_audio: bool = False
    transparent: bool | None = None

    @property
    def feels(self) -> dict[str, tuple[float, str]]:
        """emotion -> (weight, where it came from)."""
        if self.emotions:
            return {e: (1.0, "set in the library") for e in self.emotions}
        return {e: (0.7, "from its tags") for e in emotions_from_tags(self.tags)}

    @property
    def usable(self) -> bool:
        return self.licence.strip().lower() not in UNKNOWN_LICENCES


def library_infos(s, kinds: tuple[str, ...] = ("meme_image", "meme_video", "sfx")  # noqa: ANN001
                  ) -> list[AssetInfo]:
    from sqlmodel import col, select

    from studio.db.models import LibraryItem

    rows = s.exec(select(LibraryItem).where(col(LibraryItem.kind).in_(kinds))).all()
    return [AssetInfo(r.id, r.kind, r.name, split(r.tags), split(r.emotions),
                      r.description or "", r.licence or "", r.duration_ms, r.width, r.height,
                      r.has_audio, r.transparent) for r in rows]


def usage_counts(compositions: list[dict]) -> dict[str, int]:
    """asset id -> how many of these Shorts use it (meme / sfx overlays)."""
    out: dict[str, int] = {}
    for c in compositions:
        seen = {o.get("asset_id") for o in c.get("overlays", []) if o.get("asset_id")}
        for a in seen:
            out[a] = out.get(a, 0) + 1
    return out


@dataclass
class Suggestion:
    asset_id: str
    name: str
    kind: str
    fit: float  # 0–1, how well it matches the moment's categories
    category: str
    start_ms: int  # clip time
    end_ms: int
    enter: str
    motion: str
    scale: float
    muted: bool
    reasons: list[str]
    evidence_ids: list[str]
    sfx: dict | None = None  # {asset_id, name, reasons}
    warnings: list[str] = field(default_factory=list)


@dataclass
class MomentSuggestions:
    moment: dict  # key, title, start/end (clip time), payoff, outcome, reaction
    context: dict
    suggestions: list[Suggestion]  # best first: [0] = the recommendation, the rest alternatives
    skipped: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def fit(asset: AssetInfo, ctx: MomentContext) -> tuple[float, str, list[str]]:
    """(score, category it fits best, reasons). 0 when it contradicts the moment."""
    feels = asset.feels
    for c in ctx.categories:
        if c.confidence >= 0.4:
            clash = [e for e in feels if e in CONTRADICTS.get(c.category, set())]
            if clash:
                return 0.0, c.category, [f"contradicts the moment: it's for "
                                         f"{CATEGORIES[clash[0]]}, the moment is "
                                         f"{c.label} ({c.reason})"]
    best, best_cat, why = 0.0, "", []
    for c in ctx.categories:
        if c.category in feels:
            w, src = feels[c.category]
            sc = w * c.confidence
            if sc > best:
                best, best_cat = sc, c.category
                why = [f"the moment reads as {c.label} ({c.basis}: {c.reason})",
                       f"“{asset.name}” is for {c.label} ({src})"]
    return round(best, 3), best_cat, why


def suggest(contexts: list[MomentContext], assets: list[AssetInfo], *, clip_in_ms: int,
            clip_ms: int, used_here: dict[str, int], used_recently: dict[str, int],
            existing_memes: list[tuple[int, int]], alternatives: int = 2,
            prefer_emotion: str | None = None
            ) -> tuple[list[MomentSuggestions], list[str]]:
    """Per moment (inside the clip): the best meme + alternatives, timed to the reaction (or
    just after the payoff). At most MAX_PER_SHORT across the Short, MIN_GAP_MS apart, never
    over a meme that's already there. `existing_memes` = (start, end) clip-time spans."""
    notes: list[str] = []
    memes = [a for a in assets if a.kind in ("meme_image", "meme_video")]
    sfx = [a for a in assets if a.kind == "sfx" and a.usable]
    bad = [a for a in memes if not a.usable]
    if bad:
        notes.append(f"{len(bad)} meme(s) with an unknown licence are never suggested: "
                     + ", ".join(a.name for a in bad[:5]))
    memes = [a for a in memes if a.usable]
    if not memes:
        notes.append("no usable memes in the library (add some with their licence)")
    untagged = [a for a in memes if not a.feels]
    if untagged:
        notes.append(f"{len(untagged)} meme(s) have no emotions and no telling tags, so they "
                     "can't be matched: " + ", ".join(a.name for a in untagged[:5]))
    taken: list[tuple[int, int]] = list(existing_memes)
    placed = 0
    out = []
    chosen_ids: set[str] = set()
    for ctx in sorted(contexts, key=lambda x: -max((c.confidence for c in x.categories),
                                                   default=0)):
        a, b = ctx.start_ms - clip_in_ms, ctx.end_ms - clip_in_ms
        mom = {"key": ctx.key, "title": ctx.title, "start_ms": max(0, a),
               "end_ms": min(clip_ms, b), "payoff": ctx.payoff, "outcome": ctx.outcome,
               "payoff_ms": None if ctx.payoff_ms is None else ctx.payoff_ms - clip_in_ms,
               "reaction": ctx.reaction}
        skipped: list[str] = []
        if b <= 0 or a >= clip_ms:
            continue
        if not ctx.categories:
            skipped.append("no category the evidence supports, so no meme (a random one could "
                           "contradict what happened)")
            out.append(MomentSuggestions(mom, ctx.to_dict(), [], skipped))
            continue
        # when: the reaction if there is one, else just after the payoff
        if ctx.reaction:
            t0 = ctx.reaction["start_ms"] - clip_in_ms
            when = f"on the reaction ({ctx.reaction['kind']})"
        elif ctx.payoff_ms is not None:
            t0 = ctx.payoff_ms - clip_in_ms + 300
            when = f"just after {ctx.payoff}"
        else:
            t0 = (a + b) // 2
            when = "in the middle of the moment (no payoff found)"
        t0 = max(0, min(clip_ms - 1200, t0))
        scored = []
        for m in memes:
            sc, cat, why = fit(m, ctx)
            if sc <= 0:
                if why:
                    skipped.append(f"“{m.name}”: {why[0]}")
                continue
            rep_here = used_here.get(m.id, 0) + (1 if m.id in chosen_ids else 0)
            rep = rep_here * 0.5 + min(0.3, used_recently.get(m.id, 0) * 0.1)
            if rep:
                why = why + [f"used {rep_here} time(s) in this Short and in "
                             f"{used_recently.get(m.id, 0)} recent Short(s): ranked lower"]
            score = sc * (1 - rep)
            if prefer_emotion and cat == prefer_emotion:  # I3: a nudge, never a rewrite
                score += 0.1
                why = why + ["you've usually kept memes of this kind: ranked a little higher"]
            scored.append((round(score, 3), cat, why, m))
        scored = [x for x in scored if x[0] >= MIN_FIT]
        scored.sort(key=lambda x: (-x[0], x[3].name))
        if not scored:
            skipped.append("no meme in the library matches "
                           + ", ".join(c.label for c in ctx.top()[:3]))
            out.append(MomentSuggestions(mom, ctx.to_dict(), [], skipped))
            continue
        length = lambda m: max(1200, min(3000, m.duration_ms or 1800))  # noqa: E731
        sug = []
        for sc, cat, why, m in scored[:1 + alternatives]:
            s0, s1 = t0, min(clip_ms, t0 + length(m))
            enter, motion = MOTION.get(cat, ("pop", "none"))
            warn = []
            if m.kind == "meme_image" and m.transparent is False:
                warn.append("no transparency: it shows as a rectangle")
            c = next(x for x in ctx.categories if x.category == cat)
            sx = _match_sfx(sfx, cat, ctx) if not m.has_audio else None
            sug.append(Suggestion(m.id, m.name, m.kind, sc, cat, s0, s1, enter, motion,
                                  0.55 if (m.width or 1) >= (m.height or 1) else 0.45,
                                  not m.has_audio, why + [f"timed {when}"], c.evidence_ids, sx,
                                  warn))
        first = sug[0]
        clash = next(((x, y) for x, y in taken if first.start_ms < y + MIN_GAP_MS
                      and first.end_ms > x - MIN_GAP_MS), None)
        if placed >= MAX_PER_SHORT:
            skipped.append(f"the Short already has {MAX_PER_SHORT} suggested memes")
            sug = []
        elif clash:
            skipped.append(f"another meme is on screen within {MIN_GAP_MS / 1000:g} s "
                           f"({clash[0] / 1000:.1f}–{clash[1] / 1000:.1f} s)")
            sug = []
        else:
            placed += 1
            taken.append((first.start_ms, first.end_ms))
            chosen_ids.add(first.asset_id)
        out.append(MomentSuggestions(mom, ctx.to_dict(), sug, skipped))
    out.sort(key=lambda x: x.moment["start_ms"])
    return out, notes


def _match_sfx(sfx: list[AssetInfo], cat: str, ctx: MomentContext) -> dict | None:
    best = None
    for a in sfx:
        f = a.feels
        if cat in f and (best is None or f[cat][0] > best[0]):
            best = (f[cat][0], a)
    if not best:
        return None
    a = best[1]
    return {"asset_id": a.id, "name": a.name,
            "reasons": [f"“{a.name}” is for {CATEGORIES[cat]} ({a.feels[cat][1]})"]}

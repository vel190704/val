"""H3: the upload package, improved — title ideas, description, hashtags and agent tags from what
was actually seen or said, licence checks on every credited asset, duplicate titles across
projects, and (on request) title ideas from Claude given the same facts as text.

Titles never claim more than the evidence: a banner word only when the banner was observed; a
quote only as it was captioned; an inferred category gives no claim at all (only a neutral
title). Everything here is a suggestion: the creator's saved details always win (publish.py).
"""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import asdict, dataclass, field

from studio.memes import UNKNOWN_LICENCES
from studio.profanity import mask_text
from studio.publish import YT_TAGS_MAX_CHARS, YT_TITLE_MAX, _agent_name
from studio.schema import Composition

BANNER = re.compile(r"\ban? ([A-Z][A-Z ]+?) banner was on screen")
BANNER_TAGS = {"CLUTCH": "clutch", "ACE": "ace", "TEAM ACE": "teamace", "FLAWLESS": "flawless",
               "THRIFTY": "thrifty"}
CATEGORY_TAGS = {  # observed categories only
    "funny_communication": ["funny", "valorantfunny"],
    "clutch": ["clutch"], "impressive_gameplay": ["valorantclips"],
    "embarrassing_failure": ["valorantfails"],
}
DUPLICATE_AT = 0.85


@dataclass
class TitleIdea:
    text: str
    basis: str  # banner | quote | title_bar | agent | neutral | ai
    reasons: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)


def _masker(c: Composition):  # noqa: ANN202
    return (lambda t: mask_text(t, c.profanity.extra_words)) if c.profanity.mask_text else (
        lambda t: t)


def _fit(t: str) -> str:
    t = re.sub(r"\s+", " ", t.replace("<", "").replace(">", "")).strip()
    return t if len(t) <= YT_TITLE_MAX else t[:YT_TITLE_MAX - 1].rstrip() + "…"


def banners(contexts: list) -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = []
    for ctx in contexts:
        for cat in ctx.categories:
            m = BANNER.search(cat.reason) if cat.basis == "observed" else None
            if m and m.group(1) in BANNER_TAGS and m.group(1) not in [w for w, _ in out]:
                out.append((m.group(1), list(cat.evidence_ids)))
    return out


def quotes(c: Composition, n: int = 2) -> list[str]:
    """Short caption lines worth quoting: emphasised words first, then the shortest lines."""
    segs = [s for s in c.captions.segments if 2 <= len(s.text.split()) <= 8]
    segs.sort(key=lambda s: (-sum(1 for w in s.words if w.emph), len(s.text)))
    return [s.text.strip().rstrip(".") for s in segs[:n]]


def agents(c: Composition) -> list[str]:
    return list(dict.fromkeys(_agent_name(p.agent_id) for p in c.roster.players if p.agent_id))


def title_ideas(project_title: str, c: Composition, contexts: list) -> list[TitleIdea]:
    mask = _masker(c)
    ag = agents(c)
    who = ag[0] if len(ag) == 1 else None
    out: list[TitleIdea] = []
    for word, ev in banners(contexts):
        txt = f"{who} {word.title()}" if who else f"That {word.title()}"
        out.append(TitleIdea(_fit(f"{txt} #Shorts"), "banner",
                             [f"the {word} banner was on screen"], ev))
    for q in quotes(c):
        out.append(TitleIdea(_fit(mask(f"“{q}” #Shorts")), "quote",
                             ["said in the clip, as captioned"]))
    if c.title_bar.text:
        out.append(TitleIdea(_fit(mask(f"{c.title_bar.text} #Shorts")), "title_bar",
                             ["your title bar text"]))
    if who:
        out.append(TitleIdea(_fit(f"{who} moment | VALORANT #Shorts"), "agent",
                             [f"{who} is in the roster"]))
    out.append(TitleIdea(_fit(mask(f"{project_title} | VALORANT #Shorts")), "neutral",
                         ["claims nothing about what happened"]))
    seen: set[str] = set()
    return [t for t in out if not (t.text.lower() in seen or seen.add(t.text.lower()))]


def hashtags_and_tags(c: Composition, contexts: list) -> tuple[list[str], list[str]]:
    ag = agents(c)
    hs = ["Shorts", "VALORANT"] + [a.replace("/", "") for a in ag[:3]]
    hs += [BANNER_TAGS[w] for w, _ in banners(contexts)]
    for ctx in contexts:
        for cat in ctx.categories:
            if cat.basis == "observed":
                hs += CATEGORY_TAGS.get(cat.category, [])
    hashtags = ["#" + h for h in dict.fromkeys(hs)][:8]  # YouTube ignores all past 60; keep few
    tags: list[str] = []
    for t in ["VALORANT", "VALORANT Shorts", "gaming", *ag, *[f"{a} VALORANT" for a in ag],
              *[w.title() for w, _ in banners(contexts)]]:
        if t not in tags and len(",".join([*tags, t])) <= YT_TAGS_MAX_CHARS:
            tags.append(t)
    return hashtags, tags


def description(project_title: str, c: Composition, contexts: list, credits: list[dict],
                hashtags: list[str]) -> str:
    mask = _masker(c)
    lines = [mask(c.title_bar.text or project_title)]
    seen = [w for w, _ in banners(contexts)]
    if seen:
        lines.append("On screen: " + ", ".join(f"the {w} banner" for w in seen) + ".")
    lines.append("")
    if c.branding.handle:
        lines += [f"Follow {c.branding.handle} for more.", ""]
    if credits:
        lines.append("Credits:")
        for cr in credits:
            who = cr.get("attribution") or cr["name"]
            url = f" {cr['source_url']}" if cr.get("source_url") else ""
            lines.append(f"- {who} ({cr['licence']}){url}")
        lines.append("")
    lines.append(" ".join(hashtags))
    return "\n".join(lines).strip() + "\n"


# ---------- checks ----------


def licence_checks(credits: list[dict], description_text: str | None) -> list[dict]:
    out: list[dict] = []
    for cr in credits:
        lic = (cr.get("licence") or "").strip()
        low = lic.lower()
        name = cr.get("name") or cr.get("id")
        if low in UNKNOWN_LICENCES:
            out.append({"level": "error", "text": f"{name}: licence unknown. Replace it or set "
                        "its licence in the Library before uploading"})
            continue
        if "by" in low.replace("-", " ").split() or low.startswith("cc by"):
            if not cr.get("attribution"):
                out.append({"level": "warning", "text": f"{name} ({lic}) needs attribution: add "
                            "who made it in the Library"})
        if "nc" in re.split(r"[\s-]+", low):
            out.append({"level": "warning", "text": f"{name} ({lic}) is non-commercial: not for "
                        "a monetised channel"})
        if "nd" in re.split(r"[\s-]+", low):
            out.append({"level": "warning", "text": f"{name} ({lic}) allows no derivatives: "
                        "editing it into a Short may not be allowed"})
    if description_text is not None and credits:
        def credited(who: str) -> bool:  # whole words, any case
            return re.search(rf"(?<!\w){re.escape(who)}(?!\w)", description_text, re.I) \
                is not None
        missing = [cr.get("attribution") or cr["name"] for cr in credits
                   if not credited(cr.get("attribution") or cr["name"])]
        if missing:
            out.append({"level": "warning", "text": "the description doesn't credit: "
                        + ", ".join(missing)})
    return out


def _norm(t: str) -> str:
    t = re.sub(r"#\w+", "", t.lower())
    return re.sub(r"[^a-z0-9 ]+", "", t).strip()


def duplicates(title: str, others: list[tuple[str, str]]) -> list[dict]:
    """Titles of other projects / uploads (name, title) that read the same as `title`."""
    me = _norm(title)
    if not me:
        return []
    out = []
    for where, t in others:
        r = difflib.SequenceMatcher(None, me, _norm(t)).ratio()
        if r >= DUPLICATE_AT:
            out.append({"where": where, "title": t, "similarity": round(r, 2)})
    return sorted(out, key=lambda d: -d["similarity"])


def suggestions(project_title: str, c: Composition, contexts: list, credits: list[dict],
                others: list[tuple[str, str]]) -> dict:
    ideas = title_ideas(project_title, c, contexts)
    hashtags, tags = hashtags_and_tags(c, contexts)
    desc = description(project_title, c, contexts, credits, hashtags)
    current = c.publish.title or (ideas[0].text if ideas else project_title)
    checks = licence_checks(credits, c.publish.description)
    dups = duplicates(current, others)
    for d in dups:
        checks.append({"level": "warning", "text": f"the title reads like “{d['title']}” "
                       f"({d['where']})"})
    return {"titles": [asdict(t) for t in ideas], "description": desc, "hashtags": hashtags,
            "tags": tags, "agents": agents(c), "checks": checks, "duplicates": dups,
            "title_checked": current}


# ---------- Claude title ideas (on request, text only) ----------

AI_SYSTEM = """You suggest YouTube Shorts titles for a VALORANT clip. You get only facts: what \
was observed on screen, lines said (as captioned), agents in the roster, and the creator's own \
title text. Rules: never claim kills, aces, clutches, wins or outcomes that are not in the \
observed facts; quotes must be verbatim; no slurs; no clickbait lies; each title at most 90 \
characters; vary the style (quote, reaction, understatement, question). Reply with only a JSON \
list of up to 5 strings."""


def ai_facts(project_title: str, c: Composition, contexts: list) -> dict:
    mask = _masker(c)
    return {"project": mask(project_title), "title_bar": mask(c.title_bar.text or ""),
            "agents": agents(c),
            "observed": [f"{cat.label}: {cat.reason}" for ctx in contexts
                         for cat in ctx.categories if cat.basis == "observed"],
            "said": [mask(q) for q in quotes(c, 4)]}


def ai_titles(facts: dict, provider) -> list[TitleIdea]:  # noqa: ANN001
    raw = provider.complete(AI_SYSTEM, json.dumps(facts, ensure_ascii=False))
    m = re.search(r"\[.*\]", raw, re.S)
    try:
        items = json.loads(m.group(0)) if m else []
    except json.JSONDecodeError:
        items = []
    out = []
    for t in items[:5]:
        if not isinstance(t, str) or not t.strip():
            continue
        out.append(TitleIdea(_fit(t if "#shorts" in t.lower() else f"{t} #Shorts"), "ai",
                             ["suggested by Claude from the facts above; check it"]))
    if not out:
        raise ValueError("the model returned no usable titles")
    return out

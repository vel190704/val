"""Upload package for a finished render (M6): title, description and tags to paste into YouTube
Studio. Nothing is uploaded from here (rule 4: nothing is published automatically)."""

from __future__ import annotations

from studio.profanity import mask_text
from studio.schema import Composition

AGENT_NAMES = {  # slug -> display name, for tags/hashtags (names only, no artwork)
    "kayo": "KAY/O",
}
YT_TITLE_MAX = 100
YT_TAGS_MAX_CHARS = 500


def _agent_name(slug: str) -> str:
    return AGENT_NAMES.get(slug, slug.replace("_", " ").title())


def _fmt_ms(ms: int) -> str:
    return f"{ms // 60000}:{ms % 60000 / 1000:04.1f}"


def package(project_title: str, c: Composition, credits: list[dict],
            variant_name: str | None = None) -> dict:
    """The saved details (`c.publish`, edited in the Render step) where set, else drafts."""
    d = draft(project_title, c, credits)
    pub = c.publish
    title = pub.title if pub.title else d["title"]
    description = pub.description if pub.description else d["description"]
    tags = pub.tags if pub.tags is not None else d["tags"]
    checklist = ["Watch it once on your phone before uploading.",
                 "Set 'made for kids' and visibility yourself in YouTube Studio.",
                 "Check the credits are complete for every library asset."]
    if pub.cover_ms is not None:
        checklist.insert(1, f"Cover: pick the frame at {_fmt_ms(pub.cover_ms)} in YouTube's "
                            "cover picker (Shorts covers are chosen from the video).")
    if credits and pub.description and not all(
            (cr.get("attribution") or cr["name"]) in pub.description for cr in credits):
        checklist.insert(0, "Your saved description is missing some credits: compare it with "
                            "the generated one.")
    return {"title": title, "description": description, "tags": tags, "variant": variant_name,
            "cover_ms": pub.cover_ms, "saved": pub.model_dump(exclude_none=True) != {},
            "draft": d, "checklist": checklist}


def draft(project_title: str, c: Composition, credits: list[dict]) -> dict:
    """Generated title / description / tags (what `package` falls back to)."""
    mask = (lambda t: mask_text(t, c.profanity.extra_words)) if c.profanity.mask_text else (
        lambda t: t)
    project_title = mask(project_title)
    title = mask(c.title_bar.text or project_title).strip()
    if len(title) + len(" #Shorts") <= YT_TITLE_MAX:
        title += " #Shorts"
    title = title[:YT_TITLE_MAX]

    agents = list(dict.fromkeys(_agent_name(p.agent_id) for p in c.roster.players))
    lines = [mask(c.title_bar.text or project_title), ""]
    if c.branding.handle:
        lines += [f"Follow {c.branding.handle} for more.", ""]
    if credits:
        lines.append("Credits:")
        for cr in credits:
            who = cr.get("attribution") or cr["name"]
            url = f" {cr['source_url']}" if cr.get("source_url") else ""
            lines.append(f"- {who} ({cr['licence']}){url}")
        lines.append("")
    hashtags = ["#Shorts", "#VALORANT"] + [f"#{a.replace('/', '')}" for a in agents[:3]]
    lines.append(" ".join(hashtags))

    tags: list[str] = []
    for t in ["VALORANT", "VALORANT Shorts", "funny moments", "gaming", *agents]:
        if t not in tags and len(",".join([*tags, t])) <= YT_TAGS_MAX_CHARS:
            tags.append(t)
    return {"title": title, "description": "\n".join(lines).strip() + "\n", "tags": tags}

"""Upload package for a finished render (M6): title, description and tags to paste into YouTube
Studio. Nothing is uploaded from here (rule 4: nothing is published automatically)."""

from __future__ import annotations

from studio.schema import Composition

AGENT_NAMES = {  # slug -> display name, for tags/hashtags (names only, no artwork)
    "kayo": "KAY/O",
}
YT_TITLE_MAX = 100
YT_TAGS_MAX_CHARS = 500


def _agent_name(slug: str) -> str:
    return AGENT_NAMES.get(slug, slug.replace("_", " ").title())


def package(project_title: str, c: Composition, credits: list[dict],
            variant_name: str | None = None) -> dict:
    title = (c.title_bar.text or project_title).strip()
    if len(title) + len(" #Shorts") <= YT_TITLE_MAX:
        title += " #Shorts"
    title = title[:YT_TITLE_MAX]

    agents = list(dict.fromkeys(_agent_name(p.agent_id) for p in c.roster.players))
    lines = [c.title_bar.text or project_title, ""]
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
    return {"title": title, "description": "\n".join(lines).strip() + "\n", "tags": tags,
            "variant": variant_name,
            "checklist": ["Watch it once on your phone before uploading.",
                          "Set 'made for kids' and visibility yourself in YouTube Studio.",
                          "Check the credits are complete for every library asset."]}

"""Who uses a library item (E4): projects, presets, saved versions and the brand kit.

A library file stays until nothing points at it: deleting one that a project, preset or version
still uses would break that edit later (validation 422, a failed render, a preset that no longer
applies). The scan reads raw JSON (versions may be older than today's schema), so it looks for
asset-id fields by name anywhere in the document.
"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from studio.db.models import CompositionVersion, Preset, Project

# every field that holds a library / media asset id in project.json, presets and the brand kit
ASSET_KEYS = frozenset({"asset_id", "logo_asset_id", "sfx_asset_id", "music_asset_id"})


def asset_ids(doc: Any) -> set[str]:
    """Asset ids anywhere in a JSON document."""
    out: set[str] = set()
    stack = [doc]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ASSET_KEYS and isinstance(v, str) and v:
                    out.add(v)
                elif isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(x, list):
            stack.extend(x)
    return out


def dependents(s: Session, item_id: str) -> dict[str, list[dict]]:
    """{projects, presets, versions, brand_kit}: everything that still uses `item_id`."""
    projects = [{"id": p.id, "title": p.title} for p in s.exec(select(Project))
                if p.composition and item_id in asset_ids(p.composition)]
    presets = [{"id": p.id, "name": p.name} for p in s.exec(select(Preset))
               if item_id in asset_ids(p.data)]
    titles = {p.id: p.title for p in s.exec(select(Project))}
    versions = [{"id": v.id, "project_id": v.project_id,
                 "project_title": titles.get(v.project_id, ""), "label": v.label, "auto": v.auto,
                 "created_at": v.created_at.isoformat()}
                for v in s.exec(select(CompositionVersion)) if item_id in asset_ids(v.composition)]
    from studio.library import brand_profiles

    _active, kits = brand_profiles(s)
    brand = [{"id": k, "name": f"Brand profile “{kit.name}”"} for k, kit in kits.items()
             if item_id in asset_ids(kit.model_dump(mode="json"))]
    return {"projects": projects, "presets": presets, "versions": versions, "brand_kit": brand}


def in_use(deps: dict[str, list[dict]]) -> bool:
    return any(deps.values())


def describe(deps: dict[str, list[dict]]) -> str:
    parts = []
    if deps["projects"]:
        parts.append(f"{len(deps['projects'])} project(s): "
                     + ", ".join(p["title"] for p in deps["projects"][:5]))
    if deps["presets"]:
        parts.append(f"{len(deps['presets'])} preset(s): "
                     + ", ".join(p["name"] for p in deps["presets"][:5]))
    if deps["versions"]:
        parts.append(f"{len(deps['versions'])} saved version(s)")
    if deps["brand_kit"]:
        parts.append(", ".join(b["name"] for b in deps["brand_kit"]))
    return "still used by " + "; ".join(parts)

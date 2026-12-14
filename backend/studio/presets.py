"""Presets (phase D): named editing styles saved app-wide and applied to any Short.

A preset holds *parts* of a project.json. Capturing leaves out what belongs to one Short
(the teammate's recording, which players the POV tags name, caption text, the clip…); applying
changes only the chosen parts and keeps those project-specific fields. The brand kit stays the
default for new projects; presets are the alternatives ("replay dual POV", "solo clip, chill").
"""

from __future__ import annotations

import copy

PARTS: dict[str, str] = {
    "layout": "Layout (crop, two-POV arrangement, separator, corners, tags on/off)",
    "captions_style": "Caption style (preset, size, colours, position, speaker labels)",
    "memes": "Meme style (entrance, motion, size of new memes)",
    "audio_mix": "Audio mix (volumes per track type, ducking, loudness, fades)",
    "music": "Music (track, start, loop)",
    "branding": "Branding + title bar style (logo, @handle)",
    "transition": "Transitions (style, length, whoosh)",
    "intro_outro": "Intro / outro templates",
    "loop_ending": "Loop ending + cold-open flash",
    "profanity": "Swear filter",
}


class PresetError(ValueError):
    pass


def capture(doc: dict, parts: list[str]) -> dict:
    """The chosen parts of `doc`, without project-specific fields."""
    bad = [p for p in parts if p not in PARTS]
    if bad or not parts:
        raise PresetError(f"unknown or no parts: {bad or parts}")
    d = copy.deepcopy(doc)
    audio, hooks = d.get("audio") or {}, d.get("hooks") or {}
    out: dict = {}
    for p in parts:
        if p == "layout":
            lay = d.get("layout") or {}
            dual = lay.get("dual") or {}
            dual.pop("second_source_id", None)
            labels = dual.get("labels") or {}
            for k in ("main_player_id", "second_player_id", "main_text", "second_text"):
                labels.pop(k, None)
            out[p] = lay
        elif p == "captions_style":
            cap = d.get("captions") or {}
            out[p] = {k: cap.get(k) for k in ("style_preset", "style_overrides", "speaker_labels")
                      if k in cap}
        elif p == "memes":
            out[p] = d.get("meme_defaults") or {}
        elif p == "audio_mix":
            gains: dict[str, dict] = {}
            for t in audio.get("tracks") or []:
                key = t.get("label") or t.get("kind")
                if key and key not in gains and t.get("kind") in ("source", "speaker"):
                    gains[key] = {"gain_db": t.get("gain_db", 0.0), "mute": t.get("mute", False)}
            out[p] = {"by_label": gains, **{k: audio[k] for k in (
                "ducking", "loudness", "master_fade_in_ms", "master_fade_out_ms") if k in audio}}
        elif p == "music":
            out[p] = audio.get("music")
        elif p == "branding":
            out[p] = {"branding": d.get("branding"),
                      "title_bar_style": (d.get("title_bar") or {}).get("style")}
        elif p == "transition":
            out[p] = d.get("transition")
        elif p == "intro_outro":
            out[p] = {"intro": d.get("intro"), "outro": d.get("outro")}
        elif p == "loop_ending":
            out[p] = {"loop_ending": hooks.get("loop_ending"), "flash_ms": hooks.get("flash_ms")}
        elif p == "profanity":
            out[p] = d.get("profanity")
    return out


def apply(doc: dict, data: dict, parts: list[str] | None = None) -> dict:
    """`doc` with the preset's parts (all, or only `parts`) applied. Not validated here."""
    d = copy.deepcopy(doc)
    use = [p for p in data if p in PARTS and (parts is None or p in parts)]
    audio = d.setdefault("audio", {})
    hooks = d.setdefault("hooks", {})
    for p in use:
        v = copy.deepcopy(data[p])
        if p == "layout":
            old = (d.get("layout") or {}).get("dual") or {}
            dual = v.setdefault("dual", {})
            dual["second_source_id"] = old.get("second_source_id")
            labels = dual.setdefault("labels", {})
            for k in ("main_player_id", "second_player_id", "main_text", "second_text"):
                labels[k] = (old.get("labels") or {}).get(k)
            if v.get("type") == "dual_pov" and not dual["second_source_id"]:
                raise PresetError("this preset uses two POVs: add the teammate's recording in "
                                  "Layout first, or leave the layout out")
            d["layout"] = v
        elif p == "captions_style":
            d.setdefault("captions", {}).update(v)
        elif p == "memes":
            d["meme_defaults"] = v
            for o in d.get("overlays") or []:
                if o.get("type") == "meme":
                    o.update({k: v[k] for k in ("enter", "motion") if k in v})
        elif p == "audio_mix":
            by = v.pop("by_label", {})
            for t in audio.get("tracks") or []:
                g = by.get(t.get("label") or t.get("kind"))
                if g:
                    t.update(g)
            audio.update(v)
        elif p == "music":
            audio["music"] = v
        elif p == "branding":
            d["branding"] = v.get("branding") or d.get("branding")
            if v.get("title_bar_style"):
                d.setdefault("title_bar", {})["style"] = v["title_bar_style"]
        elif p in ("transition", "profanity"):
            d[p] = v
        elif p == "intro_outro":
            d.update({k: v[k] for k in ("intro", "outro") if v.get(k)})
        elif p == "loop_ending":
            hooks.update({k: v[k] for k in ("loop_ending", "flash_ms") if v.get(k) is not None})
    return d

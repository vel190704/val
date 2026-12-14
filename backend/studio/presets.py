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


UNLABELLED = "(unlabelled)"  # audio-mix key for tracks without a label (E4)


def _track_key(t: dict) -> str:
    return t.get("label") or UNLABELLED


def capture(doc: dict, parts: list[str], *, library_ids: set[str] | None = None,
            notes: list[str] | None = None) -> dict:
    """The chosen parts of `doc`, without project-specific fields. A preset is used in other
    projects, so only *library* assets travel (E4): a project's own music / whoosh file or a
    file path is left out, with a line in `notes`. `library_ids` None = every asset id counts
    as a library item (pure tests)."""
    notes = notes if notes is not None else []

    def portable(aid: str | None) -> bool:
        return bool(aid) and (library_ids is None or aid in library_ids)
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
            lay.pop("pov_cuts", None)  # F4b: moments + source ids of this project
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
            # by track label: track ids differ per project; unlabelled tracks share one entry
            gains: dict[str, dict] = {}
            for t in audio.get("tracks") or []:
                key = _track_key(t)
                if key not in gains and t.get("kind") in ("source", "speaker"):
                    gains[key] = {"gain_db": t.get("gain_db", 0.0), "mute": t.get("mute", False)}
            out[p] = {"by_label": gains, **{k: audio[k] for k in (
                "ducking", "loudness", "master_fade_in_ms", "master_fade_out_ms") if k in audio}}
        elif p == "music":
            m = audio.get("music")
            if m and portable(m.get("asset_id")):
                out[p] = {**m, "path": None}
            elif m:
                notes.append("music left out: it is this project's own file, not a library "
                             "item (add it to the Library to use it in presets)")
            else:
                out[p] = None  # "no music" is a valid style
        elif p == "branding":
            b = dict(d.get("branding") or {})
            if b.get("logo_path"):
                b["logo_path"] = None
                notes.append("logo file path left out (use a library logo in presets)")
            if b.get("logo_asset_id") and not portable(b["logo_asset_id"]):
                b["logo_asset_id"] = None
                notes.append("logo left out: not a library item")
            out[p] = {"branding": b,
                      "title_bar_style": (d.get("title_bar") or {}).get("style")}
        elif p == "transition":
            tr = dict(d.get("transition") or {})
            if tr.get("sfx_asset_id") and not portable(tr["sfx_asset_id"]):
                tr["sfx_asset_id"] = None
                notes.append("whoosh left out: not a library item")
            out[p] = tr
        elif p == "intro_outro":
            out[p] = {"intro": d.get("intro"), "outro": d.get("outro")}
        elif p == "loop_ending":
            out[p] = {"loop_ending": hooks.get("loop_ending"), "flash_ms": hooks.get("flash_ms")}
        elif p == "profanity":
            out[p] = d.get("profanity")
    return out


def apply(doc: dict, data: dict, parts: list[str] | None = None, *,
          notes: list[str] | None = None) -> dict:
    """`doc` with the preset's parts (all, or only `parts`) applied. Not validated here.
    `notes` gets a line on how the audio mix matched this project's tracks."""
    notes = notes if notes is not None else []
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
            v["pov_cuts"] = (d.get("layout") or {}).get("pov_cuts") or []  # the project's own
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
            # presets saved before E4 keyed unlabelled tracks by kind ("source" / "speaker")
            fallback = by.get(UNLABELLED) or by.get("source") or by.get("speaker")
            matched, unlabelled, unmatched = [], 0, []
            for t in audio.get("tracks") or []:
                if t.get("kind") not in ("source", "speaker"):
                    continue
                if t.get("label") and t["label"] in by:
                    t.update(by[t["label"]])
                    matched.append(t["label"])
                elif not t.get("label") and fallback:
                    t.update(fallback)
                    unlabelled += 1
                else:
                    unmatched.append(t.get("label") or t["id"])
            msg = [f"{len(matched)} track(s) matched by label"] if matched else []
            if unlabelled:
                msg.append(f"{unlabelled} unlabelled track(s) got the preset's unlabelled volume")
            if unmatched:
                msg.append("unchanged (no such label in the preset): " + ", ".join(unmatched))
            if msg:
                notes.append("audio mix: " + "; ".join(msg))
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

import copy
import json

import pytest
from pydantic import ValidationError

from studio.schema import Composition
from studio.schema.export import schema

SPEC_EXAMPLE = {
    "schema_version": 1,
    "project": {"id": "p1", "title": "bro what"},
    "output": {"width": 1080, "height": 1920, "fps": 30, "codec": "h264", "crf_or_cq": 20},
    "sources": [{"id": "src_main", "media_id": "m1", "role": "my_pov",
                 "audio_tracks": [{"index": 1, "label": "game"},
                                  {"index": 2, "label": "voice_chat"}]}],
    "clip": {"source_id": "src_main", "in_ms": 12000, "out_ms": 33000},
    "layout": {"type": "center_crop", "crop": {"center_x": 0.5, "center_y": 0.5, "zoom": 1.0},
               "blur_fill": {"blur": 30, "panel_scale": 1.0}},
    "audio": {
        "tracks": [
            {"id": "a_game", "source_id": "src_main", "stream_index": 1, "gain_db": -6,
             "mute": False},
            {"id": "a_comms", "source_id": "src_main", "stream_index": 2, "gain_db": 0},
            {"id": "a_narr", "asset_id": "n1", "kind": "narration", "start_ms": 0, "gain_db": 0},
        ],
        "music": None,
        "ducking": {"enabled": True, "duck_under": ["narration", "voice_chat"],
                    "music_gain_ducked": 0.15, "music_gain_normal": 0.45},
    },
    "captions": {
        "source": "transcript", "style_preset": "gold_omen_clean",
        "style_overrides": {"size": "M", "fill": "#FFFFFF", "outline": "#000000",
                            "outline_px": 6, "shadow": True, "position": "lower_third",
                            "y_offset_px": 0, "animation": "pop", "highlight_color": "#FFD400"},
        "segments": [{"id": "c1", "start_ms": 1200, "end_ms": 2600,
                      "text": "BRO WHAT ARE YOU DOING",
                      "words": [{"w": "BRO", "s": 1200, "e": 1450, "emph": True}],
                      "speaker_player_id": None}],
    },
    "roster": {"match_id": "mt1", "players": [
        {"player_id": "pl1", "username": "JettMain#123", "agent_id": "jett", "is_friend": True}]},
    "overlays": [],
    "title_bar": {"text": None, "style": "default"},
    "branding": {"logo_asset_id": None, "position": "top_right", "opacity": 0.8},
}


def test_spec_example_validates_and_roundtrips():
    c = Composition.model_validate(SPEC_EXAMPLE)
    assert c.duration_ms == 21000
    again = Composition.model_validate_json(c.model_dump_json())
    assert again == c


def test_minimal_document_gets_defaults():
    c = Composition.model_validate({
        "project": {"id": "p"}, "sources": [{"id": "s", "path": "clip.mkv"}],
        "clip": {"source_id": "s", "in_ms": 0, "out_ms": 5000}})
    assert c.layout.type == "center_crop" and c.output.width == 1080
    assert c.captions.style_preset == "gold_omen_clean" and c.audio.loudness.target_lufs == -14
    assert c.overlays == []


def _bad(mutate, match):
    doc = copy.deepcopy(SPEC_EXAMPLE)
    mutate(doc)
    with pytest.raises(ValidationError, match=match):
        Composition.model_validate(doc)


def test_rejects_unknown_keys():
    _bad(lambda d: d["layout"].update(typo=1), "Extra inputs")


def test_rejects_bad_clip_and_refs():
    _bad(lambda d: d["clip"].update(out_ms=1000), "clip.out_ms must be > clip.in_ms")
    _bad(lambda d: d["clip"].update(source_id="nope"), "not a source")
    _bad(lambda d: d["audio"]["tracks"][0].update(source_id="nope"), "unknown source")
    _bad(lambda d: d["audio"]["tracks"][2].pop("asset_id"), "need asset_id or path")
    _bad(lambda d: d["audio"]["tracks"].append(dict(d["audio"]["tracks"][0])), "duplicate")


def test_rejects_bad_captions():
    _bad(lambda d: d["captions"]["segments"][0].update(end_ms=1000), "end_ms must be > start")
    _bad(lambda d: d["captions"]["segments"][0].update(start_ms=30000, end_ms=31000),
         "after the clip ends")
    _bad(lambda d: d["captions"]["segments"][0].update(speaker_player_id="ghost"), "roster")
    _bad(lambda d: d["captions"]["style_overrides"].update(fill="white"), "pattern")
    _bad(lambda d: d["sources"][0]["audio_tracks"][0].update(label="Discord"), "pattern")


def test_overlay_union_discriminates():
    doc = copy.deepcopy(SPEC_EXAMPLE)
    doc["overlays"] = [
        {"type": "player_dialogue", "id": "o1", "start_ms": 0, "end_ms": 1000,
         "player_id": "pl1", "text": "nice"},
        {"type": "zoom_punch", "id": "o2", "start_ms": 100, "end_ms": 400},
        {"type": "chat_card", "id": "o3", "start_ms": 0, "end_ms": 2000,
         "sender_username": "x#1", "message": "gg"},
    ]
    c = Composition.model_validate(doc)
    assert [type(o).__name__ for o in c.overlays] == ["PlayerDialogue", "ZoomPunch", "ChatCard"]
    doc["overlays"][0]["player_id"] = "ghost"
    with pytest.raises(ValidationError, match="player not in roster"):
        Composition.model_validate(doc)
    doc["overlays"] = [{"type": "laser_show", "id": "x", "start_ms": 0, "end_ms": 1}]
    with pytest.raises(ValidationError):
        Composition.model_validate(doc)


def test_json_schema_export_is_stable():
    s = schema()
    assert s["title"] == "Composition" and "Composition" not in s.get("$defs", {})
    assert json.dumps(s, sort_keys=True) == json.dumps(schema(), sort_keys=True)
    # field-level titles stripped (keeps generated TS free of alias noise)
    assert "title" not in s["$defs"]["Clip"]["properties"]["in_ms"]

"""E4: library items in use can't be deleted; presets carry only library files; audio mixes
match tracks by label (with an explicit entry for unlabelled tracks)."""

import shutil

import pytest

from studio.presets import UNLABELLED, apply, capture
from studio.references import asset_ids
from tests.test_versions import client, project  # noqa: F401  (fixtures)


def test_asset_ids_found_anywhere_in_old_or_new_json():
    doc = {"overlays": [{"type": "meme", "asset_id": "m1"}, {"type": "sfx", "asset_id": None}],
           "audio": {"music": {"asset_id": "mu"}, "tracks": [{"asset_id": "n1"}]},
           "branding": {"logo_asset_id": "lg"}, "transition": {"sfx_asset_id": "wh"},
           "music_asset_id": "kit", "notes": "asset_id m9 in text is not a reference"}
    assert asset_ids(doc) == {"m1", "mu", "n1", "lg", "wh", "kit"}


def _lib(client, fixture_path, name, fixture):  # noqa: ANN001, F811
    f = client.clips / name
    shutil.copyfile(fixture_path(fixture), f)
    r = client.post("/api/library/local", json={"path": str(f), "licence": "own work"})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.ffmpeg
def test_delete_is_refused_while_used_then_allowed(client, project, fixture_path):  # noqa: F811
    pid, c = project
    meme = _lib(client, fixture_path, "face.png", "meme.png")
    whoosh = _lib(client, fixture_path, "whoosh.m4a", "music_loop.m4a")
    unused = _lib(client, fixture_path, "spare.png", "meme.png")
    c["overlays"] = [{"type": "meme", "id": "m", "start_ms": 0, "end_ms": 1000,
                      "asset_id": meme["id"]}]
    c["transition"] = {"style": "flash", "sfx_asset_id": whoosh["id"]}
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200
    preset = client.post("/api/presets", json={"name": "flashy", "project_id": pid,
                                               "parts": ["transition"]}).json()
    # a saved version that still has the meme after it's removed from the project
    assert client.post(f"/api/projects/{pid}/versions", json={"label": "with meme"}).status_code \
        in (200, 201)

    assert client.delete(f"/api/library/{unused['id']}").status_code == 204
    r = client.delete(f"/api/library/{meme['id']}")
    assert r.status_code == 409
    deps = r.json()["detail"]["dependents"]
    assert [p["id"] for p in deps["projects"]] == [pid] and deps["versions"]
    assert "still used by 1 project(s)" in r.json()["detail"]["message"]
    deps = client.get(f"/api/library/{whoosh['id']}/dependents").json()
    assert [p["id"] for p in deps["presets"]] == [preset["id"]]

    # resolve: take the meme out of the project, delete the version that has it
    c["overlays"] = []
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200
    deps = client.get(f"/api/library/{meme['id']}/dependents").json()
    assert not deps["projects"] and deps["versions"]
    for v in deps["versions"]:
        assert client.delete(f"/api/versions/{v['id']}").status_code == 204
    assert client.delete(f"/api/library/{meme['id']}").status_code == 204
    # the whoosh: still used by the project and the preset
    assert client.delete(f"/api/library/{whoosh['id']}").status_code == 409


@pytest.mark.ffmpeg
def test_brand_kit_counts_as_a_user(client, fixture_path):  # noqa: F811
    logo = _lib(client, fixture_path, "logo.png", "meme.png")
    kit = client.get("/api/brand-kit").json()
    kit["branding"]["logo_asset_id"] = logo["id"]
    assert client.put("/api/brand-kit", json=kit).status_code == 200
    r = client.delete(f"/api/library/{logo['id']}")
    assert r.status_code == 409 and r.json()["detail"]["dependents"]["brand_kit"]


def _doc(tracks):  # noqa: ANN001
    from studio.schema.project import Composition

    return Composition.model_validate({
        "project": {"id": "p"}, "sources": [{"id": "s", "path": "x.mkv"}],
        "clip": {"source_id": "s", "in_ms": 0, "out_ms": 5000},
        "audio": {"tracks": tracks}}).model_dump(mode="json")


def test_audio_mix_by_label_with_an_unlabelled_entry():
    src = _doc([{"id": "a_1", "source_id": "s", "stream_index": 1, "label": "game",
                 "gain_db": -9},
                {"id": "a_2", "source_id": "s", "stream_index": 2, "label": None, "mute": True}])
    pre = capture(src, ["audio_mix"])
    assert pre["audio_mix"]["by_label"] == {"game": {"gain_db": -9.0, "mute": False},
                                            UNLABELLED: {"gain_db": 0.0, "mute": True}}
    # another project: different ids and order, one labelled track the preset doesn't know
    tgt = _doc([{"id": "x9", "source_id": "s", "stream_index": 3, "label": None},
                {"id": "x1", "source_id": "s", "stream_index": 1, "label": "voice_chat"},
                {"id": "x2", "source_id": "s", "stream_index": 2, "label": "game"}])
    notes: list[str] = []
    out = {t["id"]: t for t in apply(tgt, pre, notes=notes)["audio"]["tracks"]}
    assert out["x2"]["gain_db"] == -9 and out["x9"]["mute"] is True
    assert out["x1"]["gain_db"] == 0 and not out["x1"]["mute"]
    assert notes == ["audio mix: 1 track(s) matched by label; 1 unlabelled track(s) got the "
                     "preset's unlabelled volume; unchanged (no such label in the preset): "
                     "voice_chat"]


def test_presets_saved_before_e4_still_apply_to_unlabelled_tracks():
    old = {"audio_mix": {"by_label": {"source": {"gain_db": -4, "mute": False}}}}
    tgt = _doc([{"id": "a", "source_id": "s", "stream_index": 1, "label": None}])
    assert apply(tgt, old)["audio"]["tracks"][0]["gain_db"] == -4


def test_capture_keeps_only_library_files():
    d = _doc([])
    d["audio"]["music"] = {"asset_id": "proj_music", "start_ms": 0}
    d["transition"] = {"style": "whip", "sfx_asset_id": "lib_whoosh", "duration_ms": 260,
                       "sfx_gain_db": -6}
    d["branding"]["logo_path"] = "/somewhere/logo.png"
    notes: list[str] = []
    pre = capture(d, ["music", "transition", "branding"], library_ids={"lib_whoosh"},
                  notes=notes)
    assert "music" not in pre
    assert pre["transition"]["sfx_asset_id"] == "lib_whoosh"
    assert pre["branding"]["branding"]["logo_path"] is None
    assert any("music left out" in n for n in notes) and any("logo file path" in n
                                                              for n in notes)


@pytest.mark.ffmpeg
def test_preset_across_projects(client, project, fixture_path):  # noqa: F811
    """Save in one project (with its own music + a library whoosh), apply in another."""
    pid, c = project
    song = client.clips / "song.m4a"
    shutil.copyfile(fixture_path("music_loop.m4a"), song)
    mu = client.post(f"/api/projects/{pid}/media/local",
                     json={"path": str(song), "kind": "music"}).json()
    from studio.worker.runner import run_once

    while run_once("w") is not None:
        pass
    whoosh = _lib(client, fixture_path, "whoosh.m4a", "music_loop.m4a")
    c["audio"]["music"] = {"asset_id": mu["id"]}
    c["transition"] = {"style": "zoom", "sfx_asset_id": whoosh["id"]}
    c["audio"]["tracks"][0]["gain_db"] = -11
    c["audio"]["tracks"][0]["label"] = "game"
    r = client.put(f"/api/projects/{pid}/composition", json=c)
    assert r.status_code == 200, r.text
    pre = client.post("/api/presets", json={"name": "mine", "project_id": pid,
                                            "parts": ["music", "transition", "audio_mix"]})
    assert pre.status_code == 201 and any("music left out" in n for n in pre.json()["notes"])
    assert pre.json()["parts"] == ["audio_mix", "transition"]

    # a second project from another recording
    src = client.clips / "b.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    pid2 = client.post("/api/projects", json={"title": "other"}).json()["id"]
    m = client.post(f"/api/projects/{pid2}/media/local", json={"path": str(src)}).json()
    while run_once("w") is not None:
        pass
    c2 = client.post(f"/api/projects/{pid2}/composition/init",
                     json={"media_id": m["id"], "in_ms": 0, "out_ms": 2000}).json()
    c2["audio"]["tracks"][0]["label"] = "game"
    assert client.put(f"/api/projects/{pid2}/composition", json=c2).status_code == 200
    r = client.post(f"/api/projects/{pid2}/presets/{pre.json()['id']}/apply", json={})
    assert r.status_code == 200, r.text
    got = r.json()["composition"]
    assert got["transition"]["sfx_asset_id"] == whoosh["id"]
    assert got["audio"]["tracks"][0]["gain_db"] == -11
    assert got["audio"]["music"] is None  # the other project's music didn't travel
    assert any("matched by label" in n for n in r.json()["notes"])

"""Asset library + brand kit through the API."""

import shutil

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(storage, tmp_path, monkeypatch):
    clips = tmp_path / "clips"
    clips.mkdir()
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(clips))
    from studio.config import get_settings
    get_settings.cache_clear()
    from studio.api.main import create_app

    with TestClient(create_app()) as c:
        c.clips = clips
        yield c


@pytest.mark.ffmpeg
def test_library_import_list_update_delete(client, fixture_path):
    png = client.clips / "bruh face.png"
    shutil.copyfile(fixture_path("meme.png"), png)
    r = client.post("/api/library/local", json={"path": str(png), "licence": ""})
    assert r.status_code == 422  # licence required
    it = client.post("/api/library/local", json={
        "path": str(png), "licence": "own work", "tags": "Reaction, Face"}).json()
    assert it["kind"] == "meme_image" and (it["width"], it["height"]) == (320, 240)
    assert it["tags"] == ["reaction", "face"] and it["name"] == "bruh face"
    assert client.get(it["url"]).status_code == 200
    assert png.exists()  # the original is never touched

    beep = fixture_path("music_loop.m4a").read_bytes()
    up = client.post("/api/library/upload", params={"filename": "boom.m4a", "licence": "CC0"},
                     content=beep, headers={"content-type": "application/octet-stream"})
    assert up.status_code == 201, up.text
    assert up.json()["kind"] == "sfx" and up.json()["duration_ms"] > 3000

    assert [i["name"] for i in client.get("/api/library", params={"kind": "sfx"}).json()] == [
        "boom"]
    assert len(client.get("/api/library", params={"q": "react"}).json()) == 1
    bad = client.patch(f"/api/library/{it['id']}", json={"kind": "sfx"})
    assert bad.status_code == 400
    ok = client.patch(f"/api/library/{it['id']}", json={"kind": "logo", "licence": "own"})
    assert ok.json()["kind"] == "logo"
    assert client.delete(f"/api/library/{up.json()['id']}").status_code == 204
    assert len(client.get("/api/library").json()) == 1


@pytest.mark.ffmpeg
def test_gif_becomes_video(client, tmp_path):
    from studio.media.ffmpeg import run_ffmpeg

    gif = client.clips / "dance.gif"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=120x90:rate=10:duration=1", gif])
    it = client.post("/api/library/local", json={"path": str(gif), "licence": "unknown"}).json()
    assert it["kind"] == "meme_video" and it["url"]
    assert 800 <= it["duration_ms"] <= 1200 and not it["has_audio"]


def test_brand_kit_roundtrip_and_validation(client):
    kit = client.get("/api/brand-kit").json()
    assert kit["caption_preset"] == "gold_omen_clean" and kit["loop_ending"] is False
    kit["caption_preset"] = "purple_outline_bold"
    kit["branding"]["handle"] = "@vals"
    kit["loop_ending"] = True
    assert client.put("/api/brand-kit", json=kit).status_code == 200
    assert client.get("/api/brand-kit").json()["branding"]["handle"] == "@vals"
    kit["branding"]["logo_asset_id"] = "nope"
    assert client.put("/api/brand-kit", json=kit).status_code == 400


def _run_all():
    from studio.worker.runner import run_once

    while run_once("w") is not None:
        pass


@pytest.mark.ffmpeg
def test_library_assets_in_a_project(client, fixture_path):
    src = client.clips / "clip.mp4"
    shutil.copyfile(fixture_path("cfr_1080p60_2a.mp4"), src)
    png = client.clips / "sticker.png"
    shutil.copyfile(fixture_path("meme.png"), png)
    meme = client.post("/api/library/local", json={"path": str(png), "licence": "CC BY 4.0",
                                                     "attribution": "by someone"}).json()
    sfx = client.post("/api/library/upload", params={"filename": "boom.m4a", "licence": "CC0"},
                      content=fixture_path("music_loop.m4a").read_bytes(),
                      headers={"content-type": "application/octet-stream"}).json()
    kit = client.get("/api/brand-kit").json()
    kit["branding"]["handle"] = "@vals"
    kit["caption_preset"] = "purple_outline_bold"
    client.put("/api/brand-kit", json=kit)

    pid = client.post("/api/projects", json={"title": "t"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    _run_all()
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000}).json()
    # new projects start from the brand kit
    assert c["branding"]["handle"] == "@vals"
    assert c["captions"]["style_preset"] == "purple_outline_bold"

    c["overlays"] = [
        {"id": "m1", "type": "meme", "asset_id": meme["id"], "start_ms": 500, "end_ms": 1500},
        {"id": "s1", "type": "sfx", "asset_id": sfx["id"], "start_ms": 500, "end_ms": 900},
    ]
    c["hooks"]["freeze_frames"] = [{"id": "f", "at_ms": 400, "hold_ms": 600}]
    r = client.put(f"/api/projects/{pid}/composition", json=c)
    assert r.status_code == 200, r.text
    bad = {**c, "overlays": [{**c["overlays"][0], "asset_id": "missing"}]}
    err = client.put(f"/api/projects/{pid}/composition", json=bad)
    assert err.status_code == 422 and "not found" in err.text

    pv = client.get(f"/api/projects/{pid}/preview").json()
    assert pv["assets"][meme["id"]] == {"src": meme["url"], "video": False}
    sfx_audio = next(a for a in pv["preview"]["audio"] if a["id"] == "s1")
    assert sfx_audio["src"] == sfx["url"] and sfx_audio["source"] is False
    assert all(a["source"] for a in pv["preview"]["audio"] if a["id"].startswith("a_"))

    # changing the kit and re-applying restyles but keeps content
    kit["caption_preset"] = "gold_omen_clean"
    client.put("/api/brand-kit", json=kit)
    applied = client.post(f"/api/projects/{pid}/composition/apply-brand-kit").json()
    assert applied["captions"]["style_preset"] == "gold_omen_clean"
    assert len(applied["overlays"]) == 2

    from studio.compose import referenced_asset_ids
    from studio.db.session import session_scope
    from studio.library import credits
    from studio.schema import Composition

    with session_scope() as s:
        cr = credits(s, referenced_asset_ids(Composition.model_validate(applied)))
    assert [(x["name"], x["licence"]) for x in cr] == [("sticker", "CC BY 4.0"), ("boom", "CC0")]

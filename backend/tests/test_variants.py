"""M6: hook variants (schema, suggestions, with_variant), batch renders, upload package."""

import shutil

import pytest
from fastapi.testclient import TestClient

from studio.schema import Composition
from studio.variants import payoff_ms, suggest_variants


def _comp(**extra):
    base = {
        "project": {"id": "p", "title": "t"},
        "sources": [{"id": "s", "path": "x.mkv"}],
        "clip": {"source_id": "s", "in_ms": 10_000, "out_ms": 20_000},
        "title_bar": {"text": "bro what"},
        "roster": {"players": [{"player_id": "a", "username": "Jett#1", "agent_id": "jett"},
                               {"player_id": "b", "username": "K#2", "agent_id": "kayo"}]},
    }
    base.update(extra)
    return Composition.model_validate(base)


def test_payoff_prefers_highlights_then_emphasis_then_70_percent():
    c = _comp(captions={"segments": [{"id": "c", "start_ms": 3000, "end_ms": 4000, "text": "no way",
                                      "words": [{"w": "no", "s": 3000, "e": 3300},
                                                {"w": "way", "s": 3300, "e": 4000,
                                                 "emph": True}]}]})
    moments = [{"t_ms": 16_000, "score": 2}, {"t_ms": 18_000, "score": 5},
               {"t_ms": 40_000, "score": 9}]  # last one is outside the clip
    assert payoff_ms(c, moments)[0] == 8000
    assert payoff_ms(c, [])[0] == 3300
    assert payoff_ms(_comp(), None) == (7000, payoff_ms(_comp(), None)[1])


def test_suggested_variants_are_valid_and_distinct():
    c = _comp()
    vs, why = suggest_variants(c, [{"t_ms": 18_000, "score": 3}])
    assert [v.name for v in vs] == ["Cold open", "Freeze + replay", "Straight"]
    assert vs[0].hooks.cold_open.from_ms == 6500 and vs[0].hooks.cold_open.to_ms == 9000
    assert vs[1].hooks.freeze_frames[0].at_ms == 8000
    assert vs[1].hooks.replays[0].from_ms == 6000
    assert "highlight" in why
    # round-trip through the schema with variants attached
    c2 = _comp(variants=[v.model_dump() for v in vs])
    r = c2.with_variant("v_cold_open")
    assert r.hooks.cold_open is not None and r.variants == [] and r.title_bar.text == "bro what"
    assert c2.with_variant(None) is c2
    with pytest.raises(ValueError, match="no variant"):
        c2.with_variant("nope")
    # payoff at the very start: no freeze/replay possible, still valid
    vs0, _ = suggest_variants(_comp(clip={"source_id": "s", "in_ms": 0, "out_ms": 1000}),
                              [{"t_ms": 0, "score": 1}])
    assert all(v.hooks.freeze_frames == [] for v in vs0)


def test_variant_validation():
    bad = {"id": "v", "name": "x", "hooks": {"freeze_frames": [{"id": "f", "at_ms": 99_999}]}}
    with pytest.raises(ValueError, match="variant 'x'"):
        _comp(variants=[bad])
    dup = {"id": "v", "name": "x", "hooks": {}}
    with pytest.raises(ValueError, match="duplicate variant"):
        _comp(variants=[dup, dup])
    tt = _comp(variants=[{"id": "v", "name": "x", "hooks": {}, "title_text": "other"}])
    assert tt.with_variant("v").title_bar.text == "other"


def test_upload_package():
    from studio.publish import package

    p = package("my clip", _comp(branding={"handle": "@me"}),
                [{"id": "1", "name": "vine boom", "licence": "CC0", "attribution": None,
                  "source_url": "https://example.com/x"}], variant_name="Cold open")
    assert p["title"] == "bro what #Shorts"
    assert "Follow @me" in p["description"]
    assert "- vine boom (CC0) https://example.com/x" in p["description"]
    assert "#KAYO" in p["description"] and "KAY/O" in p["tags"]
    assert "Jett#1" not in p["description"] + " ".join(p["tags"])  # no usernames
    long = package("x" * 120, _comp(title_bar={"text": None}), [])
    assert len(long["title"]) == 100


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
def test_batch_and_variant_api(client, fixture_path):
    """Queueing only (no worker run): variant/batch bookkeeping and validation."""
    src = client.clips / "a.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    pid = client.post("/api/projects", json={"title": "v"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    from studio.worker.runner import run_once

    while run_once("w") is not None:
        pass
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000}).json()
    sug = client.post(f"/api/projects/{pid}/variants/suggest").json()
    assert len(sug["variants"]) == 3 and "70 %" in sug["payoff"]
    c["variants"] = sug["variants"]
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200

    one = client.post(f"/api/projects/{pid}/renders", json={"variant_id": "v_straight"})
    assert one.status_code == 201 and one.json()["variant_name"] == "Straight"
    assert client.post(f"/api/projects/{pid}/renders", json={"variant_id": "x"}).status_code == 409
    assert client.post(f"/api/projects/{pid}/renders").status_code == 201  # no body still works

    assert client.post("/api/renders/batch", json={}).status_code == 422
    assert client.post("/api/renders/batch", json={"items": [
        {"project_id": pid, "variant_id": "nope"}]}).status_code == 422
    b = client.post("/api/renders/batch", json={"all_variants_of": [pid]}).json()
    assert len(b["renders"]) == 4  # as edited + 3 variants
    st = client.get(f"/api/batches/{b['batch_id']}").json()
    assert st["counts"] == {"queued": 4}
    assert [r["variant_name"] for r in st["renders"]] == [None, "Cold open", "Freeze + replay",
                                                           "Straight"]
    assert client.get(f"/api/renders/{one.json()['id']}/package").status_code == 404  # not done


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.remotion
def test_variant_render_through_the_worker(client, fixture_path):
    from pathlib import Path

    if not (Path(__file__).resolve().parents[2] / "packages/composition/node_modules").exists():
        pytest.skip("pnpm install not run")
    from studio.worker.runner import run_once

    src = client.clips / "a.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    pid = client.post("/api/projects", json={"title": "v"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    while run_once("w") is not None:
        pass
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 0, "out_ms": 2000}).json()
    c["variants"] = [{"id": "fz", "name": "Freeze", "hooks": {
        "freeze_frames": [{"id": "f", "at_ms": 1000, "hold_ms": 800}]}}]
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200
    r = client.post(f"/api/projects/{pid}/renders", json={"variant_id": "fz"}).json()
    while run_once("w") is not None:
        pass
    done = client.get(f"/api/renders/{r['id']}").json()
    assert done["status"] == "succeeded", done["report"]
    assert done["report"]["duration_ms"] == 2800  # clip + the variant's freeze
    pk = client.get(f"/api/renders/{r['id']}/package").json()
    assert pk["variant"] == "Freeze" and pk["title"].endswith("#Shorts")


def test_saved_publish_details_win_and_cover_is_in_the_checklist():
    from studio.publish import package

    cr = [{"id": "1", "name": "vine boom", "licence": "CC0", "attribution": None}]
    c = _comp(publish={"title": "my own title", "tags": ["a", "b"], "cover_ms": 7300,
                       "description": "no credits here"})
    p = package("my clip", c, cr)
    assert (p["title"], p["tags"], p["description"]) == ("my own title", ["a", "b"],
                                                         "no credits here")
    assert p["saved"] and p["cover_ms"] == 7300 and p["draft"]["title"] == "bro what #Shorts"
    assert any("0:07.3" in x for x in p["checklist"])
    assert "missing some credits" in p["checklist"][0]
    assert not package("my clip", _comp(), [])["saved"]


def test_masked_title_in_the_draft():
    from studio.publish import package

    p = package("x", _comp(title_bar={"text": "what the fuck"},
                           profanity={"mask_text": True}), [])
    assert p["title"] == "what the f*** #Shorts" and "fuck" not in p["description"]


@pytest.mark.ffmpeg
def test_publish_draft_and_music_analysis_api(client, fixture_path):
    import wave

    import numpy as np

    from tests.music_synth import track

    src = client.clips / "a.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    pid = client.post("/api/projects", json={"title": "my clip"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    from studio.worker.runner import run_once

    while run_once("w") is not None:
        pass
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000}).json()
    d = client.get(f"/api/projects/{pid}/publish-draft").json()
    assert d["title"].endswith("#Shorts") and "VALORANT" in d["tags"]
    assert client.post(f"/api/projects/{pid}/music/analyse").status_code == 404  # no music

    wav = client.clips / "beat.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(11025)
        w.writeframes((np.clip(track(100, 410, secs=12), -1, 1) * 32000).astype("<i2").tobytes())
    it = client.post("/api/library/local", json={"path": str(wav), "licence": "own work",
                                                 "kind": "music"}).json()
    c["audio"]["music"] = {"asset_id": it["id"]}
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200
    a = client.post(f"/api/projects/{pid}/music/analyse").json()
    assert abs(a["bpm"] - 100) < 0.5 and abs(a["beat_offset_ms"] - 410) <= 15 and a["sure"]

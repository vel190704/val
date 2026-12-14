"""M5 edit-by-chat: RFC 6902 patching, protected fields, proposal retries, and the API flow
(propose → review → accept) with a fake model."""

import json
import shutil

import pytest
from fastapi.testclient import TestClient

from studio import assistant as asst
from studio.assistant import PatchError, apply_patch

# ---------- RFC 6902 (cases from the RFC's appendix A) ----------


@pytest.mark.parametrize(
    "doc,ops,expected",
    [
        ({"foo": "bar"}, [{"op": "add", "path": "/baz", "value": "qux"}],
         {"foo": "bar", "baz": "qux"}),
        ({"foo": ["bar", "baz"]}, [{"op": "add", "path": "/foo/1", "value": "qux"}],
         {"foo": ["bar", "qux", "baz"]}),
        ({"foo": ["bar"]}, [{"op": "add", "path": "/foo/-", "value": "x"}], {"foo": ["bar", "x"]}),
        ({"baz": "qux", "foo": "bar"}, [{"op": "remove", "path": "/baz"}], {"foo": "bar"}),
        ({"foo": ["bar", "qux", "baz"]}, [{"op": "remove", "path": "/foo/1"}],
         {"foo": ["bar", "baz"]}),
        ({"baz": "qux", "foo": "bar"}, [{"op": "replace", "path": "/baz", "value": "boo"}],
         {"baz": "boo", "foo": "bar"}),
        ({"foo": {"bar": "baz", "waldo": "fred"}, "qux": {"corge": "grault"}},
         [{"op": "move", "from": "/foo/waldo", "path": "/qux/thud"}],
         {"foo": {"bar": "baz"}, "qux": {"corge": "grault", "thud": "fred"}}),
        ({"foo": ["all", "grass", "cows", "eat"]},
         [{"op": "move", "from": "/foo/1", "path": "/foo/3"}],
         {"foo": ["all", "cows", "eat", "grass"]}),
        ({"a/b": 1, "m~n": 2}, [{"op": "replace", "path": "/a~1b", "value": 3},
                                {"op": "copy", "from": "/m~0n", "path": "/c"}],
         {"a/b": 3, "m~n": 2, "c": 2}),
        ({"baz": "qux", "foo": ["a", 2, "c"]}, [{"op": "test", "path": "/baz", "value": "qux"},
                                                {"op": "test", "path": "/foo/1", "value": 2}],
         {"baz": "qux", "foo": ["a", 2, "c"]}),
    ],
)
def test_rfc6902(doc, ops, expected):
    before = json.dumps(doc)
    assert apply_patch(doc, ops) == expected
    assert json.dumps(doc) == before  # input untouched


@pytest.mark.parametrize(
    "doc,ops,msg",
    [
        ({"foo": "bar"}, [{"op": "test", "path": "/foo", "value": "x"}], "test failed"),
        ({"foo": "bar"}, [{"op": "remove", "path": "/nope"}], "does not exist"),
        ({"foo": [1]}, [{"op": "add", "path": "/foo/5", "value": 2}], "out of range"),
        ({"foo": [1]}, [{"op": "replace", "path": "/foo/01", "value": 2}], "bad array index"),
        ({"foo": 1}, [{"op": "add", "path": "", "value": {}}], "whole document"),
        ({"foo": 1}, [{"op": "frob", "path": "/foo"}], "unknown op"),
        ({"foo": 1}, [{"op": "add", "path": "/x"}], "missing 'value'"),
        ({"a": {"b": 1}}, [{"op": "move", "from": "/a", "path": "/a/b/c"}], "into itself"),
    ],
)
def test_rfc6902_errors(doc, ops, msg):
    with pytest.raises(PatchError, match=msg):
        apply_patch(doc, ops)


# ---------- guard rails ----------


def _doc():
    from studio.schema import Composition

    return Composition.model_validate({
        "project": {"id": "p", "title": "t"},
        "sources": [{"id": "s", "path": "x.mkv"}],
        "clip": {"source_id": "s", "in_ms": 1000, "out_ms": 11000},
        "audio": {"tracks": [{"id": "vc", "source_id": "s", "stream_index": 3,
                              "label": "voice_chat"}]},
        "captions": {"transcript_track_ids": ["vc"],
                     "segments": [{"id": "c1", "start_ms": 500, "end_ms": 1500,
                                   "text": "bro what", "words": [
                                       {"w": "bro", "s": 500, "e": 800},
                                       {"w": "what", "s": 800, "e": 1500}]}]},
    }).model_dump(mode="json")


def test_protected_fields_are_checked_on_the_result():
    d = _doc()
    caps = dict(d["captions"], transcript_track_ids=[])
    after = apply_patch(d, [{"op": "replace", "path": "/captions", "value": caps}])
    assert asst.protected_changes(d, after) == ["transcript_track_ids"]
    after = apply_patch(d, [{"op": "replace", "path": "/audio/tracks/0/gain_db", "value": -3}])
    assert asst.protected_changes(d, after) == []  # gain is allowed
    after = apply_patch(d, [{"op": "replace", "path": "/audio/tracks/0/label", "value": "game"}])
    assert asst.protected_changes(d, after) == ["tracks"]
    after = apply_patch(d, [{"op": "replace", "path": "/profanity/bleep", "value": "tone"}])
    assert asst.protected_changes(d, after) == ["profanity"]
    # E2: the clip start is the Clip step's (it rebases every timed item); the end may change
    clip = d["clip"]
    after = apply_patch(d, [{"op": "replace", "path": "/clip/in_ms", "value": clip["in_ms"] + 300}])
    assert asst.protected_changes(d, after) == ["clip_start"]
    after = apply_patch(d, [{"op": "replace", "path": "/clip/out_ms",
                             "value": clip["out_ms"] - 300}])
    assert asst.protected_changes(d, after) == []


def test_parse_reply_tolerates_fences_and_rejects_junk():
    r = asst.parse_reply('Sure!\n```json\n{"summary": "s", "patch": []}\n```')
    assert r["patch"] == []
    with pytest.raises(ValueError, match="JSON object"):
        asst.parse_reply("I can't do that")
    with pytest.raises(ValueError, match='"patch"'):
        asst.parse_reply('{"summary": "no patch"}')


def test_user_message_drops_word_timings_but_keeps_indexes():
    m = asst.build_user_message(_doc(), "add a freeze", [{"t_ms": 2000}], [])
    assert '"words"' not in m and "bro what" in m and "add a freeze" in m


class Scripted:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def complete(self, system, user):
        self.prompts.append((system, user))
        return self.replies.pop(0)


def _validate(d):
    from studio.schema import Composition

    Composition.model_validate(d)


FREEZE = {"op": "add", "path": "/hooks/freeze_frames/-",
          "value": {"id": "ai_freeze_1", "at_ms": 1400, "hold_ms": 1000}}


def test_propose_retries_once_with_the_error():
    bad = json.dumps({"summary": "x", "patch": [{"op": "add", "path": "/hooks/freeze_frames/-",
                                                 "value": {"id": "f", "at_ms": 999999}}]})
    good = json.dumps({"summary": "Freeze on the shout.", "patch": [FREEZE],
                       "uncertain": ["I assumed the shout is the kill"]})
    prov = Scripted(bad, good)
    p = asst.propose(_doc(), "freeze when he shouts", moments=[], library=[],
                     validate=_validate, provider=prov)
    assert p.attempts == 2 and p.patch == [FREEZE] and p.uncertain
    assert "previous patch was rejected" in prov.prompts[1][1]
    assert "JSON Schema of project.json" in prov.prompts[0][0]
    line = f"add /hooks/freeze_frames/-: {json.dumps(FREEZE['value'])}"
    assert asst.describe(_doc(), p.patch) == [line]


def test_propose_refuses_protected_changes_and_unknown_assets():
    roster = json.dumps({"summary": "", "patch": [
        {"op": "add", "path": "/roster/players/-",
         "value": {"player_id": "x", "username": "Made Up", "agent_id": "jett"}}]})
    meme = json.dumps({"summary": "", "patch": [
        {"op": "add", "path": "/overlays/-", "value": {
            "id": "m", "type": "meme", "start_ms": 0, "end_ms": 1000, "asset_id": "nope"}}]})
    with pytest.raises(ValueError, match="no valid proposal.*unknown asset"):
        asst.propose(_doc(), "b", moments=[], library=[], validate=_validate,
                     provider=Scripted(roster, meme))


def test_missing_sdk_gives_install_hint(monkeypatch):
    import builtins

    real = builtins.__import__

    def no_sdk(name, *a, **k):
        if name == "anthropic":
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_sdk)
    with pytest.raises(asst.AssistantUnavailable, match="sync --extra ai"):
        asst.AnthropicProvider()


def test_no_credentials_gives_sign_in_hint(monkeypatch, tmp_path):
    pytest.importorskip("anthropic")
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE",
              "ANTHROPIC_CONFIG_DIR", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # no `ant auth login` profile either
    with pytest.raises(asst.AssistantUnavailable, match="ant auth login"):
        asst.AnthropicProvider().complete("s", "u")


# ---------- API ----------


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
    asst.set_provider(None)


def _run_all():
    from studio.worker.runner import run_once

    while run_once("w") is not None:
        pass


@pytest.mark.ffmpeg
def test_assist_propose_review_accept(client, fixture_path):
    src = client.clips / "match.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    pid = client.post("/api/projects", json={"title": "ai"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    assert client.post(f"/api/projects/{pid}/assist", json={"brief": "x y z"}).status_code == 409
    _run_all()
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000}).json()

    # highlights over the recording feed the prompt
    hj = client.post(f"/api/media/{m['id']}/highlights", json={}).json()
    assert client.post(f"/api/media/{m['id']}/highlights",
                       json={"killfeed_region": [0.9, 0, 0.5, 0.1]}).status_code == 422
    prov = Scripted(json.dumps({"summary": "Freeze at 1.4 s.", "patch": [FREEZE],
                                "uncertain": []}))
    asst.set_provider(prov)
    j = client.post(f"/api/projects/{pid}/assist", json={"brief": "add a freeze"}).json()
    _run_all()
    assert client.get(f"/api/jobs/{hj['id']}").json()["status"] == "succeeded"
    job = client.get(f"/api/jobs/{j['id']}").json()
    assert job["status"] == "succeeded", job["error"]
    r = job["result"]
    assert r["summary"] == "Freeze at 1.4 s." and r["changes"][0].startswith("add /hooks")
    assert "Highlight signals" in prov.prompts[0][1]

    # nothing changed until the creator accepts
    assert client.get(f"/api/projects/{pid}/composition").json()["hooks"]["freeze_frames"] == []
    bad = client.post(f"/api/projects/{pid}/composition/patch",
                      json={"patch": [{"op": "replace", "path": "/sources/0/role",
                                       "value": "teammate_pov"}]})
    assert bad.status_code == 422
    ok = client.post(f"/api/projects/{pid}/composition/patch",
                     json={"patch": r["patch"], "base_hash": r["base_hash"]})
    assert ok.status_code == 200, ok.text
    assert ok.json()["hooks"]["freeze_frames"][0]["id"] == "ai_freeze_1"
    stale = client.post(f"/api/projects/{pid}/composition/patch",
                        json={"patch": r["patch"], "base_hash": r["base_hash"]})
    assert stale.status_code == 409

    # accept only some changes: keep the caption switch, leave the freeze edit out
    cur = client.get(f"/api/projects/{pid}/composition").json()
    two = [{"op": "replace", "path": "/hooks/freeze_frames/0/hold_ms", "value": 900},
           {"op": "replace", "path": "/captions/enabled", "value": True}]
    part = client.post(f"/api/projects/{pid}/composition/patch",
                       json={"patch": two, "keep": [1], "base_hash": asst.doc_hash(cur)})
    assert part.status_code == 200, part.text
    assert part.json()["captions"]["enabled"] is True
    assert part.json()["hooks"]["freeze_frames"][0]["hold_ms"] != 900
    assert c["clip"]["out_ms"] == 3000


def test_api_key_from_dotenv_reaches_the_client(storage, monkeypatch, tmp_path):
    pytest.importorskip("anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-from-settings")
    from studio.config import get_settings

    get_settings.cache_clear()
    st = get_settings()
    assert "sk-test" not in repr(st)  # secret stays out of logs / reprs
    p = asst.get_provider()
    assert p._client.api_key == "sk-test-from-settings"
    get_settings.cache_clear()


def test_added_captions_get_switched_on():
    """Adding a caption while captions are off would change nothing on screen: the proposal
    also turns them on, as a visible operation the creator can reject."""
    d = _doc()
    d["captions"]["enabled"] = False
    seg = {"op": "add", "path": "/captions/segments/-",
           "value": {"id": "ai_caption_1", "start_ms": 0, "end_ms": 2000,
                     "text": "trash vs garbage"}}
    reply = json.dumps({"summary": "Added the caption.", "patch": [seg], "uncertain": []})
    p = asst.propose(d, "add a caption", moments=[], library=[], validate=_validate,
                     provider=Scripted(reply))
    assert p.patch == [seg, {"op": "replace", "path": "/captions/enabled", "value": True}]
    assert "turns them on" in p.summary
    # captions already on, or a patch that doesn't touch captions: unchanged
    d["captions"]["enabled"] = True
    p = asst.propose(d, "add a caption", moments=[], library=[], validate=_validate,
                     provider=Scripted(reply))
    assert p.patch == [seg]
    d["captions"]["enabled"] = False
    reply2 = json.dumps({"summary": "Froze.", "patch": [FREEZE], "uncertain": []})
    p = asst.propose(d, "freeze", moments=[], library=[], validate=_validate,
                     provider=Scripted(reply2))
    assert p.patch == [FREEZE]


def _ov(i, x=0.5):
    return {"id": i, "x": x}


def test_select_ops_readdresses_by_id_when_a_change_is_left_out():
    doc = {"overlays": [_ov("a"), _ov("b"), _ov("c")], "captions": {"enabled": False}}
    ops = [{"op": "remove", "path": "/overlays/0"},  # a
           {"op": "replace", "path": "/overlays/1/x", "value": 0.9},  # c (after a is gone)
           {"op": "replace", "path": "/captions/enabled", "value": True}]
    kept = asst.select_ops(doc, ops, [1])
    assert kept == [{"op": "replace", "path": "/overlays/2/x", "value": 0.9}]
    out = asst.apply_patch(doc, kept)
    assert [o["x"] for o in out["overlays"]] == [0.5, 0.5, 0.9]
    # keeping everything is the same as the whole patch
    assert asst.apply_patch(doc, asst.select_ops(doc, ops, [0, 1, 2])) == \
        asst.apply_patch(doc, ops)
    assert asst.select_ops(doc, ops, []) == []


def test_select_ops_names_the_change_a_kept_one_depends_on():
    doc = {"overlays": [_ov("a")]}
    ops = [{"op": "add", "path": "/overlays/-", "value": _ov("new")},
           {"op": "replace", "path": "/overlays/1/x", "value": 0.2},
           {"op": "remove", "path": "/overlays/0"}]
    with pytest.raises(asst.PatchError, match="keep change 1 too"):
        asst.select_ops(doc, ops, [1])
    # removing a, without adding new: fine; an insertion index is clamped
    assert asst.apply_patch(doc, asst.select_ops(doc, ops, [2])) == {"overlays": []}
    ins = [{"op": "add", "path": "/overlays/0", "value": _ov("z")},
           {"op": "add", "path": "/overlays/2", "value": _ov("y")}]
    assert [o["id"] for o in asst.apply_patch(doc, asst.select_ops(doc, ins, [1]))["overlays"]] \
        == ["a", "y"]
    with pytest.raises(asst.PatchError, match="unknown change"):
        asst.select_ops(doc, ops, [7])

"""H3: evidence-based title ideas, hashtags, agent tags, description, licence + duplicate checks,
and Claude title ideas on request (fake provider)."""

from __future__ import annotations

import json

from studio import packaging as pk
from studio.analysis import context as cx
from studio.schema import Composition
from tests.test_memes import cand, fact, ref


def _comp(agents=("jett",), title_bar=None, captions=(), handle=None, mask=False):
    return Composition.model_validate({
        "project": {"id": "p", "title": "t"},
        "sources": [{"id": "s", "path": "x.mkv"}],
        "clip": {"source_id": "s", "in_ms": 0, "out_ms": 20000},
        "roster": {"players": [{"player_id": f"p{i}", "username": f"Alpha{i}", "agent_id": a}
                               for i, a in enumerate(agents)]},
        "title_bar": {"text": title_bar},
        "branding": {"handle": handle},
        "profanity": {"mask_text": mask},
        "captions": {"segments": [
            {"id": f"c{i}", "start_ms": i * 1000, "end_ms": i * 1000 + 900, "text": t,
             "words": [{"w": w, "s": i * 1000, "e": i * 1000 + 100, "emph": w == "what"}
                       for w in t.split()]}
            for i, t in enumerate(captions)]}})


def _ctx(facts=(), refs=()):
    c, incs = cand(facts, refs)
    return cx.describe(c, incs)


CLUTCH = _ctx([fact("callout_banner", {"text": "clutch"}, 14000),
               fact("round_end", {"result": "win"}, 14500)],
              [ref("observation", "killfeed", 14000)])
FAIL = _ctx([fact("round_end", {"result": "loss"}, 4000)],
            [ref("caption", "laughter", 4600, ["hahaha"])])


def test_titles_claim_only_what_was_seen_or_said():
    c = _comp(captions=["bro what was that", "ok", "no way he actually did that to me man"])
    ideas = pk.title_ideas("Night games", c, [CLUTCH])
    by = {t.basis: t for t in ideas}
    assert by["banner"].text == "Jett Clutch #Shorts" and by["banner"].evidence_ids
    assert by["quote"].text.startswith("“bro what was that”")  # emphasised line first
    assert by["neutral"].text == "Night games | VALORANT #Shorts"
    # an inferred category (a lost round with laughter) gives no claim, only quotes / neutral
    ideas = pk.title_ideas("Night games", _comp(agents=()), [FAIL])
    assert {t.basis for t in ideas} == {"neutral"}
    assert all("fail" not in t.text.lower() for t in ideas)


def test_titles_are_masked_and_fit():
    c = _comp(captions=["what the fuck man"], mask=True, title_bar="x" * 120)
    ideas = pk.title_ideas("p", c, [])
    q = next(t for t in ideas if t.basis == "quote")
    assert "fuck" not in q.text and len(next(t for t in ideas if t.basis == "title_bar").text) \
        == 100


def test_hashtags_tags_and_description():
    c = _comp(agents=("jett", "kayo"), handle="@alpha")
    hs, tags = pk.hashtags_and_tags(c, [CLUTCH])
    assert hs[:4] == ["#Shorts", "#VALORANT", "#Jett", "#KAYO"] and "#clutch" in hs
    assert "Jett VALORANT" in tags and "KAY/O VALORANT" in tags and "Clutch" in tags
    assert len(",".join(tags)) <= 500
    hs2, _ = pk.hashtags_and_tags(c, [FAIL])
    assert "#valorantfails" not in hs2  # inferred, not observed
    creds = [{"name": "horn", "licence": "CC BY 4.0", "attribution": "Someone",
              "source_url": "https://example.org/horn"}]
    d = pk.description("Night games", c, [CLUTCH], creds, hs)
    assert d.startswith("Night games\nOn screen: the CLUTCH banner.")
    assert "Follow @alpha" in d and "- Someone (CC BY 4.0) https://example.org/horn" in d
    assert d.rstrip().endswith(" ".join(hs))


def test_licence_checks():
    creds = [{"name": "a", "licence": "unknown"},
             {"name": "b", "licence": "CC BY 4.0", "attribution": None},
             {"name": "c", "licence": "CC BY-NC-ND 4.0", "attribution": "Cee"},
             {"name": "d", "licence": "own work"}]
    out = pk.licence_checks(creds, "Thanks to Cee and d")
    texts = " | ".join(x["text"] for x in out)
    assert out[0]["level"] == "error" and "a: licence unknown" in texts
    assert "b (CC BY 4.0) needs attribution" in texts
    assert "non-commercial" in texts and "no derivatives" in texts
    assert "doesn't credit: a, b" in texts  # whole words: "a" isn't in "Thanks"
    assert pk.licence_checks([{"name": "d", "licence": "CC0"}], None) == []


def test_duplicate_titles_ignore_hashtags_and_case():
    others = [("project “Old”", "Jett Clutch #Shorts #VALORANT"), ("project “X”", "Other")]
    d = pk.duplicates("jett clutch!! #shorts", others)
    assert d == [{"where": "project “Old”", "title": "Jett Clutch #Shorts #VALORANT",
                  "similarity": 1.0}]
    s = pk.suggestions("Night games", _comp(), [CLUTCH], [], others)
    assert s["title_checked"] == "Jett Clutch #Shorts" and s["duplicates"]
    assert any("reads like" in c["text"] for c in s["checks"])


class Fake:
    def __init__(self, reply):
        self.reply, self.seen = reply, []

    def complete(self, system, user):
        self.seen.append((system, user))
        return self.reply


def test_ai_titles_get_facts_only_and_are_checked():
    c = _comp(captions=["bro what was that"])
    facts = pk.ai_facts("Night games", c, [CLUTCH, FAIL])
    assert facts["agents"] == ["Jett"] and facts["said"] == ["bro what was that"]
    assert all("CLUTCH" in o or "banner" in o or ":" in o for o in facts["observed"])
    assert not any("loss" in o.lower() for o in facts["observed"])  # inferred stays out
    f = Fake('Sure: ["The calmest Jett", "x' + "y" * 200 + '", 3, "Wait for it #Shorts"]')
    ideas = pk.ai_titles(facts, f)
    assert [t.basis for t in ideas] == ["ai", "ai", "ai"]
    assert ideas[0].text == "The calmest Jett #Shorts" and len(ideas[1].text) == 100
    assert ideas[2].text == "Wait for it #Shorts"
    assert "never claim" in f.seen[0][0] and json.loads(f.seen[0][1]) == facts


def test_api_suggestions_and_ai_titles(storage):
    from fastapi.testclient import TestClient

    from studio import assistant
    from studio.api.main import create_app
    from studio.db.session import session_scope
    from tests.test_proposal import _project

    with session_scope() as s:
        pid = _project(s)
    with TestClient(create_app()) as cl:
        r = cl.get(f"/api/projects/{pid}/publish/suggestions").json()
        assert r["titles"][0]["basis"] == "banner" and "#clutch" in r["hashtags"]
        f = Fake('["CLUTCH with no time left"]')
        assistant.set_provider(f)
        try:
            a = cl.post(f"/api/projects/{pid}/publish/ai-titles").json()
        finally:
            assistant.set_provider(None)
        assert a["titles"][0]["text"] == "CLUTCH with no time left #Shorts"
        assert a["sent"]["observed"] and "frames" not in json.dumps(a["sent"])

"""F5: moment context from evidence, and memes that fit it (and not ones that contradict it)."""

from studio import memes
from studio.analysis import context as cx
from studio.memes import AssetInfo


def fact(kind, value, t, conf=0.9, ids=None):
    return {"key": f"{kind}:{t}", "kind": kind, "value": value, "main_ms": t,
            "main_end_ms": t + 1000, "confidence": conf, "basis": "observed",
            "evidence_ids": ids or [f"e-{kind}-{t}"], "povs": ["your POV"]}


def ref(type_, kind, t, raw=(), conf=0.8, id_=None):
    return {"type": type_, "id": id_ or f"{type_}-{kind}-{t}", "pov": "your POV",
            "recording_ms": t, "main_ms": t, "main_end_ms": t + 800, "kind": kind,
            "raw": list(raw), "confidence": conf, "note": ""}


def cand(facts=(), refs=(), breakdown=(), missing=(), start=0, end=12000):
    incs = [{"id": "i1", "status": "candidate", "facts": list(facts)}]
    return {"key": "m1", "title": "a moment", "start_ms": start, "end_ms": end,
            "evidence": list(refs), "incident_ids": ["i1"],
            "entertainment": {"breakdown": list(breakdown), "missing": list(missing)}}, incs


def asset(name, tags=(), emotions=(), licence="CC0", kind="meme_image", id_=None, **kw):
    return AssetInfo(id_ or name, kind, name, list(tags), list(emotions), "", licence, **kw)


def cats(ctx):
    return {c.category: c for c in ctx.categories}


# ---------- context ----------


def test_banners_are_observed_categories():
    c, incs = cand([fact("callout_banner", {"text": "clutch"}, 5000)])
    k = cats(cx.describe(c, incs))
    assert k["clutch"].basis == "observed" and k["clutch"].evidence_ids == ["e-callout_banner-5000"]
    assert "impressive_gameplay" in k


def test_a_side_banner_is_not_an_outcome():
    c, incs = cand([fact("round_end", {"winner": "defenders"}, 8000)],
                   [ref("caption", "laughter", 8500, ["hahaha"])])
    ctx = cx.describe(c, incs)
    assert ctx.outcome == "unknown"
    assert any("names a side" in n for n in ctx.notes)
    assert "celebration" not in cats(ctx) and "embarrassing_failure" not in cats(ctx)
    assert "funny_communication" in cats(ctx)  # the laughter itself is observed


def test_won_lost_combinations_are_inferred():
    won = cand([fact("round_end", {"result": "win"}, 8000)],
               [ref("caption", "exclaim", 8400, ["LETS GO"])])
    k = cats(cx.describe(*won))
    assert k["celebration"].basis == "inferred" and k["surprise"]
    lost = cand([fact("round_end", {"result": "loss"}, 8000)],
                [ref("caption", "laughter", 9000, ["lmao"]),
                 ref("caption", "exclaim", 9500, ["what the hell"])])
    k = cats(cx.describe(*lost))
    assert {"embarrassing_failure", "frustration"} <= set(k)
    assert "celebration" not in k


def test_low_health_at_the_round_end_is_a_close_call_not_a_fact():
    c, incs = cand([fact("health_drop", {"from": 28, "to": 2}, 7000, 0.7),
                    fact("spike", {"state": "defused"}, 8000)])
    k = cats(cx.describe(c, incs))
    assert k["unexpected_outcome"].basis == "inferred"
    assert "if the reading is right" in k["unexpected_outcome"].reason
    assert k["unexpected_outcome"].confidence < 0.5


def test_nothing_supported_means_no_categories_and_undetectable_ones_are_listed():
    c, incs = cand([fact("killfeed_entry", {"names_text": ["Alpha", "Bravo"]}, 3000)])
    ctx = cx.describe(c, incs)
    assert ctx.categories == []
    assert {"teammate_betrayal", "missed_opportunity", "confusion"} <= set(ctx.not_detectable)


def test_rejected_incidents_are_ignored():
    c, incs = cand([fact("callout_banner", {"text": "ace"}, 5000)])
    incs[0]["status"] = "rejected"
    assert cx.describe(c, incs).categories == []


# ---------- matching ----------


def ctx_of(*a, **k):
    return cx.describe(*cand(*a, **k))


LOST_LAUGH = dict(facts=[fact("round_end", {"result": "loss"}, 8000)],
                  refs=[ref("caption", "laughter", 9000, ["hahaha"])])


def run(ctxs, assets, **kw):
    args = dict(clip_in_ms=0, clip_ms=20000, used_here={}, used_recently={}, existing_memes=[])
    args.update(kw)
    return memes.suggest(ctxs, assets, **args)


def test_tags_map_through_synonyms_and_explicit_emotions_win():
    assert memes.emotions_from_tags(["bruh", "lol"]) == ["embarrassing_failure",
                                                        "funny_communication"]
    a = asset("x", tags=["lol"], emotions=["surprise"])
    assert set(a.feels) == {"surprise"}


def test_a_matching_meme_is_suggested_on_the_reaction_with_reasons():
    out, _ = run([ctx_of(**LOST_LAUGH)], [asset("clown", ["clown"]), asset("dance", ["dance"])])
    s = out[0].suggestions[0]
    assert s.name == "clown" and s.category == "embarrassing_failure"
    assert s.start_ms == 9000 and "timed on the reaction" in s.reasons[-1]
    assert s.evidence_ids and s.enter == "pop"
    assert any("“dance”: contradicts the moment" in x for x in out[0].skipped)


def test_unknown_licences_are_never_suggested():
    out, notes = run([ctx_of(**LOST_LAUGH)], [asset("clown", ["clown"], licence="unknown")])
    assert out[0].suggestions == []
    assert any("unknown licence" in n for n in notes)


def test_repeats_rank_lower_here_and_across_shorts():
    a, b = asset("clown", ["clown"]), asset("oops", ["oops"])
    out, _ = run([ctx_of(**LOST_LAUGH)], [a, b], used_here={"clown": 1})
    assert out[0].suggestions[0].name == "oops"
    out, _ = run([ctx_of(**LOST_LAUGH)], [a, b], used_recently={"oops": 3})
    assert out[0].suggestions[0].name == "clown"


def test_no_category_no_meme_and_no_match_says_so():
    out, _ = run([ctx_of(facts=[fact("killfeed_entry", {"names_text": ["A", "B"]}, 3000)])],
                 [asset("clown", ["clown"])])
    assert out[0].suggestions == [] and "no category" in out[0].skipped[0]
    out, _ = run([ctx_of(**LOST_LAUGH)], [asset("cat", ["cat", "cute"])])
    assert out[0].suggestions == []
    assert any("no meme in the library matches" in x for x in out[0].skipped)


def test_spacing_limits_and_existing_memes():
    ctxs = [ctx_of(facts=[fact("callout_banner", {"text": "ace"}, t)], start=t - 2000,
                   end=t + 3000) for t in (3000, 5000, 20000, 30000, 40000)]
    for c, k in zip(ctxs, "abcde", strict=True):
        c.key = k
    out, _ = run(ctxs, [asset("goat", ["goat"])], clip_ms=50000)
    got = [m.moment["key"] for m in out if m.suggestions]
    assert len(got) == memes.MAX_PER_SHORT
    starts = sorted(m.suggestions[0].start_ms for m in out if m.suggestions)
    assert all(b - a >= memes.MIN_GAP_MS for a, b in zip(starts, starts[1:], strict=False))
    out, _ = run(ctxs[:1], [asset("goat", ["goat"])], existing_memes=[(2500, 4500)])
    assert out[0].suggestions == [] and "another meme is on screen" in out[0].skipped[0]


def test_opaque_images_warn_and_sfx_comes_along():
    out, _ = run([ctx_of(**LOST_LAUGH)],
                 [asset("clown", ["clown"], transparent=False),
                  asset("sad horn", ["fail"], kind="sfx")])
    s = out[0].suggestions[0]
    assert "no transparency" in s.warnings[0]
    assert s.sfx and s.sfx["name"] == "sad horn"


# ---------- API ----------


def test_recommend_through_the_api(storage):
    from fastapi.testclient import TestClient

    from studio import compose, services
    from studio.analysis import store
    from studio.analysis.events import Obs
    from studio.api.main import create_app
    from studio.db.models import AssetStatus, LibraryItem, MediaAsset
    from studio.db.session import session_scope

    with session_scope() as s:
        p = services.create_project(s, "f5")
        m = MediaAsset(project_id=p.id, original_filename="a.mp4", status=AssetStatus.ready,
                       duration_ms=30000, width=1280, height=720, cfr_fps=60)
        s.add(m)
        s.commit()
        c = compose.default_composition(p, m, s, 0, 20000)
        compose.save_composition(s, p, c)
        clutch = Obs(9000, 11000, "callout_banner", {"text": "clutch"}, 0.9, "observed",
                     {"texts": ["CLUTCH"], "frames": 4})
        won = Obs(10000, 12000, "round_end", {"result": "win"}, 0.9, "observed",
                  {"texts": ["ROUND WON"], "frames": 4})
        store.save_run(s, m, "hud_text", 1, {}, "k1", [clutch, won], {})
        for name, tags, lic in (("goat", "goat", "CC0"), ("party", "party", "unknown")):
            s.add(LibraryItem(kind="meme_image", name=name, original_filename=f"{name}.png",
                              path=f"library/{name}.png", tags=tags, licence=lic,
                              width=400, height=400))
        s.commit()
        pid = p.id
    with TestClient(create_app()) as cl:
        before = cl.get(f"/api/projects/{pid}/composition").json()
        r = cl.post(f"/api/projects/{pid}/memes/recommend").json()
        assert cl.get(f"/api/projects/{pid}/composition").json() == before  # read-only
        sug = [x for mo in r["moments"] for x in mo["suggestions"]]
        assert [x["name"] for x in sug] == ["goat"]
        assert any("unknown licence" in n for n in r["notes"])
        lib = cl.get("/api/library").json()
        goat = next(x for x in lib if x["name"] == "goat")
        assert goat["emotions_auto"] == ["impressive_gameplay"] and goat["emotions"] == []
        ok = cl.patch(f"/api/library/{goat['id']}", json={"emotions": ["clutch"],
                                                          "description": "a goat"})
        assert ok.status_code == 200 and ok.json()["emotions"] == ["clutch"]
        assert cl.patch(f"/api/library/{goat['id']}",
                        json={"emotions": ["joy"]}).status_code == 422


def test_silence_needs_comms_that_were_scanned_and_transcribed():
    c, incs = cand([fact("round_end", {"result": "win"}, 8000)])
    assert "awkward_silence" not in cats(cx.describe(c, incs))
    assert "awkward_silence" not in cats(cx.describe(c, incs, {"comms": "no_tracks",
                                                               "transcript": True}))
    k = cats(cx.describe(c, incs, {"comms": "scanned", "transcript": True}))
    assert k["awkward_silence"].confidence < 0.5

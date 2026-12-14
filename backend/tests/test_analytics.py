"""I2: performance next to editing choices, described without claiming causes."""

from __future__ import annotations

from studio import analytics as an


def S(views, **features):
    return {"title": "t", "views": views, "features": features}


def test_small_groups_say_not_enough():
    out = an.patterns([S(100, layout="dual_pov"), S(900, layout="center_crop"),
                       S(120, layout="dual_pov")])
    lay = next(p for p in out if p["feature"] == "layout")
    assert not lay["readable"] and lay["note"].startswith("Not enough to say")
    assert {g["value"]: g["n"] for g in lay["groups"]} == {"dual_pov": 2, "center_crop": 1}


def test_a_clear_gap_is_described_as_a_pattern_not_a_cause():
    shorts = [S(v, hook_style=["cold_open"]) for v in (900, 1200, 1500)] + \
             [S(v, hook_style=["none"]) for v in (200, 300, 400)]
    hook = next(p for p in an.patterns(shorts) if p["feature"] == "hook_style")
    assert hook["readable"] and hook["groups"][0]["value"] == "cold_open"
    assert "median views of 1200" in hook["note"] and "not proof" in hook["note"]


def test_close_groups_are_no_clear_difference_and_missing_values_are_skipped():
    shorts = [S(v, transition="zoom") for v in (500, 600, 700)] + \
             [S(v, transition="cut") for v in (450, 550, 650)] + [S(None, transition="cut")]
    t = next(p for p in an.patterns(shorts) if p["feature"] == "transition")
    assert t["note"] == "No clear difference between the groups."
    assert {g["value"]: g["n"] for g in t["groups"]} == {"zoom": 3, "cut": 3}
    assert an.patterns([S(5, layout="a")]) == []  # one group: nothing to compare


def test_refresh_and_report_through_the_api(storage, monkeypatch):
    import json
    import urllib.parse

    from fastapi.testclient import TestClient

    from studio import preferences, services
    from studio import youtube as yt
    from studio.api.main import create_app
    from studio.db.models import Render, YoutubeUpload
    from studio.db.session import session_scope
    from tests.test_youtube import FakeGoogle, _connect

    g = FakeGoogle()

    def fake(method, url, headers, body):
        if url.startswith(f"{yt.API}/videos?part=statistics"):
            ids = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["id"][0].split(",")
            return yt.Response(200, {}, json.dumps({"items": [
                {"id": i, "statistics": {"viewCount": str(100 * (n + 1)), "likeCount": "5"},
                 "status": {"privacyStatus": "private"}} for n, i in enumerate(ids)]}).encode())
        if url.startswith(an.ANALYTICS):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            if "dimensions" in q:
                return yt.Response(200, {}, b'{"rows": [[0.0, 1.0], [0.5, 0.62]]}')
            return yt.Response(200, {}, b'{"rows": [[100, 9.5, 71.2]]}')
        return g(method, url, headers, body)

    yt.set_transport(fake)
    try:
        with TestClient(create_app()) as cl:
            assert cl.post("/api/youtube/analytics/refresh").status_code == 409
            _connect(cl, g)
            with session_scope() as s:
                p = services.create_project(s, "a")
                for i in range(2):
                    r = Render(project_id=p.id, status="succeeded")
                    s.add(r)
                    s.commit()
                    preferences.record(s, "final", "final", {
                        "render_id": r.id, "layout": "dual_pov" if i else "center_crop",
                        "hooks": ["cold_open"], "duration_ms": 18000}, p.id)
                    s.add(YoutubeUpload(project_id=p.id, render_id=r.id, path="/x.mp4",
                                        title=f"T{i}", status="succeeded", video_id=f"v{i}"))
                s.commit()
            r = cl.post("/api/youtube/analytics/refresh").json()
            assert r == {"fetched": 2, "retention": False}  # no analytics scope yet
            url = cl.post("/api/youtube/analytics/connect").json()["auth_url"]
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
            assert an.ANALYTICS_SCOPE in q["scope"] and q["include_granted_scopes"] == "true"
            tok = yt._read_secret(yt.TOKEN)
            yt._write_secret(yt.TOKEN, {**tok, "scope": tok["scope"] + " " + an.ANALYTICS_SCOPE})
            assert cl.post("/api/youtube/analytics/refresh").json()["retention"] is True
            rep = cl.get("/api/analytics").json()
            by = {x["title"]: x for x in rep["shorts"]}
            assert by["T0"]["views"] == 100 and by["T1"]["views"] == 200
            assert by["T1"]["avg_view_pct"] == 71.2 and by["T1"]["curve"][1] == [0.5, 0.62]
            assert by["T1"]["features"]["layout"] == "dual_pov"
            assert by["T0"]["features"]["duration"] == "15–25 s"
            lay = next(p for p in rep["patterns"] if p["feature"] == "layout")
            assert not lay["readable"]  # two Shorts say nothing
    finally:
        yt.set_transport(None)

"""H2: YouTube connection + confirmed, resumable, private-by-default uploads (fake Google)."""

from __future__ import annotations

import json
import os
import urllib.parse

import pytest

from studio import youtube as yt

SESSION = "https://upload.example/session/"


class FakeGoogle:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.sessions: dict[str, dict] = {}
        self.fail_next: list[int] = []  # statuses to return for the next chunk PUTs
        self.thumb_status = 403
        self.revoked = False

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url.split("?")[0]))
        assert "refresh_token" not in url
        if url == yt.TOKEN_URL:
            f = dict(urllib.parse.parse_qsl(body.decode()))
            if f["grant_type"] == "authorization_code":
                assert f["code"] == "good-code" and len(f["code_verifier"]) >= 43
                return yt.Response(200, {}, json.dumps({
                    "access_token": "at-1", "refresh_token": "rt-secret", "expires_in": 0,
                    "scope": " ".join(yt.SCOPES)}).encode())
            assert f["grant_type"] == "refresh_token" and f["refresh_token"] == "rt-secret"
            return yt.Response(200, {}, b'{"access_token": "at-2", "expires_in": 3600}')
        if url == yt.REVOKE_URL:
            self.revoked = True
            return yt.Response(200, {}, b"")
        assert headers.get("Authorization", "").startswith("Bearer at-")
        if url.startswith(f"{yt.API}/channels"):
            return yt.Response(200, {}, b'{"items": [{"id": "UC1", "snippet": '
                                         b'{"title": "Alpha Clips"}}]}')
        if url.startswith(f"{yt.UPLOAD}/videos"):
            sid = f"{SESSION}{len(self.sessions) + 1}"
            self.sessions[sid] = {"meta": json.loads(body), "data": b"",
                                  "size": int(headers["X-Upload-Content-Length"])}
            return yt.Response(200, {"location": sid}, b"")
        if url.startswith(f"{yt.UPLOAD}/thumbnails"):
            return yt.Response(self.thumb_status, {}, b'{"error": {"message": "unverified", '
                                                      b'"errors": [{"reason": "forbidden"}]}}')
        if url in self.sessions:
            s = self.sessions[url]
            rng = headers["Content-Range"]
            if rng.startswith("bytes */"):
                return self._state(s)
            if self.fail_next:
                return yt.Response(self.fail_next.pop(0), {}, b"")
            start = int(rng.split(" ")[1].split("-")[0])
            assert start == len(s["data"])
            s["data"] += body
            return self._state(s)
        raise AssertionError(url)

    @staticmethod
    def _state(s):
        if len(s["data"]) == s["size"]:
            return yt.Response(200, {}, json.dumps({
                "id": "vid123", "status": {"privacyStatus": s["meta"]["status"]
                                           ["privacyStatus"]}}).encode())
        h = {"range": f"bytes=0-{len(s['data']) - 1}"} if s["data"] else {}
        return yt.Response(308, h, b"")


@pytest.fixture
def google(storage, monkeypatch):
    g = FakeGoogle()
    yt.set_transport(g)
    monkeypatch.setattr(yt, "CHUNK", 256 * 1024)
    yield g
    yt.set_transport(None)


CLIENT = {"installed": {"client_id": "123-abc.apps.googleusercontent.com",
                        "client_secret": "s3cret"}}


def test_metadata_rules():
    assert yt.check_metadata("ok", "", ["a b"], "private") == []
    probs = yt.check_metadata("x" * 101, "<b>", ["t" * 501], "friends")
    assert len(probs) == 4
    assert yt.check_metadata(" ", "", [], "public") == ["the title is empty"]
    b = yt.body("T", "D", ["valorant"], "private")
    assert b["status"]["privacyStatus"] == "private" and b["snippet"]["categoryId"] == "20"
    assert b["status"]["selfDeclaredMadeForKids"] is False


def _connect(cl, google):
    assert cl.post("/api/youtube/client", json={"web": {}}).status_code == 422
    r = cl.post("/api/youtube/client", json=CLIENT)
    assert r.status_code == 200 and "s3cret" not in r.text
    url = cl.post("/api/youtube/connect").json()["auth_url"]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    assert q["code_challenge_method"] == "S256" and q["access_type"] == "offline"
    assert q["redirect_uri"].endswith("/api/youtube/oauth/callback")
    bad = cl.get("/api/youtube/oauth/callback", params={"code": "good-code", "state": "nope"})
    assert "Not connected" in bad.text
    ok = cl.get("/api/youtube/oauth/callback", params={"code": "good-code", "state": q["state"]})
    assert "YouTube connected" in ok.text and "Alpha Clips" in ok.text
    return q


def _render(storage, size=600 * 1024):
    from studio import services
    from studio.db.models import Render
    from studio.db.session import session_scope

    with session_scope() as s:
        p = services.create_project(s, "yt")
        out = storage / "projects" / p.id / "renders" / "r.mp4"
        out.parent.mkdir(parents=True)
        out.write_bytes(os.urandom(size))
        r = Render(project_id=p.id, status="succeeded", output_path=services.storage_rel(out),
                   report={"duration_ms": 2000})
        s.add(r)
        s.commit()
        return p.id, r.id


def _run():
    from studio.worker.runner import run_once

    while run_once("w") is not None:
        pass


def test_connect_upload_private_resume_quota_and_disconnect(google, storage, monkeypatch):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app

    monkeypatch.setenv("STUDIO_YOUTUBE_DAILY_QUOTA", "3200")
    from studio.config import get_settings

    get_settings.cache_clear()
    with TestClient(create_app()) as cl:
        st = cl.get("/api/youtube/status").json()
        assert st == {"client": False, "connected": False, "channel": None,
                      "quota": {**st["quota"], "used": 0, "limit": 3200}}
        _connect(cl, google)
        st = cl.get("/api/youtube/status")
        assert st.json()["channel"] == {"id": "UC1", "title": "Alpha Clips"}
        assert "rt-secret" not in st.text and "at-" not in st.text
        tok = storage / "secrets" / "youtube_token.json"
        assert oct(tok.stat().st_mode & 0o777) == "0o600"
        assert oct((storage / "secrets").stat().st_mode & 0o777) == "0o700"

        pid, rid = _render(storage)
        base = {"title": "NO WAY", "description": "desc", "tags": ["valorant", "clutch"]}
        assert cl.post(f"/api/renders/{rid}/youtube", json=base).status_code == 422  # confirm
        pub = cl.post(f"/api/renders/{rid}/youtube",
                      json={**base, "privacy": "public", "confirm": True})
        assert pub.status_code == 422 and "type “public”" in pub.json()["detail"]
        long = cl.post(f"/api/renders/{rid}/youtube",
                       json={**base, "title": "x" * 101, "confirm": True})
        assert long.status_code == 422

        # private by default; a 503 mid-way is retried from where YouTube says it is
        google.fail_next = [503]
        up = cl.post(f"/api/renders/{rid}/youtube", json={**base, "confirm": True}).json()
        assert up["privacy"] == "private" and up["status"] == "queued"
        _run()
        u = cl.get(f"/api/projects/{pid}/youtube/uploads").json()[0]
        assert u["status"] == "succeeded", u["error"]
        assert u["video_id"] == "vid123" and u["bytes_sent"] == 600 * 1024
        assert u["studio_url"].endswith("/video/vid123/edit") and not u["resumable"]
        sess = next(iter(google.sessions.values()))
        assert sess["meta"]["status"]["privacyStatus"] == "private"
        assert len(sess["data"]) == 600 * 1024
        assert ("PUT", SESSION + "1") in google.calls

        # the same file again needs `again`; quota: 1600 used of 3200
        dup = cl.post(f"/api/renders/{rid}/youtube", json={**base, "confirm": True})
        assert dup.status_code == 409
        assert cl.get("/api/youtube/status").json()["quota"]["used"] == 1600

        # a non-retryable error fails the upload but keeps the session: retry resumes it
        google.fail_next = [403]
        up2 = cl.post(f"/api/renders/{rid}/youtube",
                      json={**base, "confirm": True, "again": True, "privacy": "unlisted",
                            "confirm_visibility": "unlisted"}).json()
        _run()
        u2 = next(x for x in cl.get(f"/api/projects/{pid}/youtube/uploads").json()
                  if x["id"] == up2["id"])
        assert u2["status"] == "failed" and u2["resumable"]
        n_sessions = len(google.sessions)
        r = cl.post(f"/api/youtube/uploads/{up2['id']}/retry")
        assert r.status_code == 200 and r.json()["status"] == "queued"
        _run()
        u2 = next(x for x in cl.get(f"/api/projects/{pid}/youtube/uploads").json()
                  if x["id"] == up2["id"])
        assert u2["status"] == "succeeded" and len(google.sessions) == n_sessions
        assert google.sessions[SESSION + "2"]["meta"]["status"]["privacyStatus"] == "unlisted"

        # 3200 used: a third upload would go over the day's quota
        over = cl.post(f"/api/renders/{rid}/youtube", json={**base, "confirm": True,
                                                            "again": True})
        assert over.status_code == 429

        cl.post("/api/youtube/disconnect")
        assert google.revoked and not tok.exists()
        assert cl.get("/api/youtube/status").json()["connected"] is False
        assert cl.post(f"/api/renders/{rid}/youtube",
                       json={**base, "confirm": True, "again": True}).status_code == 409


def test_nothing_reaches_youtube_without_a_connection(google, storage):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app

    with TestClient(create_app()) as cl:
        _, rid = _render(storage)
        r = cl.post(f"/api/renders/{rid}/youtube", json={"title": "t", "confirm": True})
        assert r.status_code == 409 and google.calls == []
        assert cl.post("/api/youtube/connect").status_code == 409  # no client yet


@pytest.mark.ffmpeg
def test_cover_is_sent_and_an_unverified_channel_is_a_warning(google, storage):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.db.models import Render
    from studio.db.session import session_scope
    from studio.media.ffmpeg import run_ffmpeg

    with TestClient(create_app()) as cl:
        _connect(cl, google)
        pid, rid = _render(storage, size=10)
        with session_scope() as s:
            r = s.get(Render, rid)
            path = storage / r.output_path
        run_ffmpeg(["-y", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=30:d=1", "-c:v",
                    "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", path])
        cl.post(f"/api/renders/{rid}/youtube",
                json={"title": "t", "confirm": True, "cover_ms": 500})
        _run()
        u = cl.get(f"/api/projects/{pid}/youtube/uploads").json()[0]
        assert u["status"] == "succeeded"
        assert any("cover not set" in w for w in u["warnings"])
        assert ("POST", f"{yt.UPLOAD}/thumbnails/set") in google.calls

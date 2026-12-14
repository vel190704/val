"""H2: YouTube Data API v3 — connect a channel (OAuth for installed apps, PKCE, loopback
redirect) and upload a finished Short with a resumable upload.

Safeguards (the creator's, not the app's, decision to publish):
- the visibility defaults to private; public / unlisted must be confirmed separately and typed;
- nothing is uploaded without an explicit request carrying `confirm: true`; nothing is uploaded
  automatically (no job other than the creator's request enqueues one);
- the OAuth client and tokens live in `<storage>/secrets/` (0600), are never returned by the
  API, never logged, never sent to the browser;
- quota is estimated locally per Pacific day (YouTube's reset) and an upload that would exceed
  the configured daily quota is refused before anything is sent.

No Google client library: plain HTTPS through `Transport` (urllib), which tests replace.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets as pysecrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

log = logging.getLogger("studio.youtube")

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
SCOPES = ("https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly")
CALLBACK_PATH = "/api/youtube/oauth/callback"
CHUNK = 8 * 1024 * 1024  # a multiple of 256 KiB, as the protocol requires
COST = {"insert": 1600, "thumbnail": 50, "channel": 1}  # quota units (API documentation)
PRIVACY = ("private", "unlisted", "public")
GAMING = "20"


class YouTubeError(RuntimeError):
    pass


class NotConnected(YouTubeError):
    pass


# ---------- transport ----------


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict:
        return json.loads(self.body or b"{}")


class Transport(Protocol):
    def __call__(self, method: str, url: str, headers: dict[str, str],
                 body: bytes | None) -> Response: ...


def urllib_transport(method: str, url: str, headers: dict[str, str],
                     body: bytes | None) -> Response:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310 - https only
            return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
    except urllib.error.HTTPError as e:  # 308 / 4xx / 5xx carry a response we need
        return Response(e.code, {k.lower(): v for k, v in (e.headers or {}).items()},
                        e.read() or b"")


_transport: Transport = urllib_transport


def set_transport(t: Transport | None) -> None:
    global _transport
    _transport = t or urllib_transport


def _call(method: str, url: str, headers: dict | None = None, body: bytes | None = None
          ) -> Response:
    return _transport(method, url, dict(headers or {}), body)


# ---------- secrets on disk ----------


def secrets_dir() -> Path:
    from studio.config import get_settings

    d = get_settings().storage_dir / "secrets"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def _write_secret(name: str, data: dict) -> None:
    p = secrets_dir() / name
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, p)


def _read_secret(name: str) -> dict | None:
    p = secrets_dir() / name
    return json.loads(p.read_text()) if p.is_file() else None


CLIENT, TOKEN, PENDING = "youtube_client.json", "youtube_token.json", "youtube_pending.json"


def save_client(raw: dict) -> dict:
    """Keep the creator's OAuth client (Google Cloud → Credentials → Desktop app JSON)."""
    c = raw.get("installed") or {}
    if not c.get("client_id") or not c.get("client_secret"):
        raise YouTubeError("that isn't a Desktop-app OAuth client JSON (needs \"installed\" "
                           "with client_id and client_secret)")
    _write_secret(CLIENT, {"client_id": c["client_id"], "client_secret": c["client_secret"]})
    return {"client_id_end": c["client_id"][-12:]}


def _client() -> dict:
    c = _read_secret(CLIENT)
    if not c:
        raise NotConnected("add your OAuth client first (YouTube settings)")
    return c


# ---------- OAuth (installed app, PKCE, loopback) ----------


def start_auth(redirect_base: str, extra_scopes: tuple[str, ...] = ()) -> str:
    """The consent URL to open in the browser. State + verifier are kept until the callback."""
    c = _client()
    verifier = pysecrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()
                                         ).rstrip(b"=").decode()
    state = pysecrets.token_urlsafe(24)
    redirect = redirect_base.rstrip("/") + CALLBACK_PATH
    _write_secret(PENDING, {"state": state, "verifier": verifier, "redirect": redirect,
                            "at": time.time()})
    q = {"client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code",
         "scope": " ".join((*SCOPES, *extra_scopes)), "access_type": "offline",
         "prompt": "consent", "include_granted_scopes": "true",
         "code_challenge": challenge, "code_challenge_method": "S256", "state": state}
    return AUTH_URL + "?" + urllib.parse.urlencode(q)


def finish_auth(code: str, state: str) -> dict:
    pend = _read_secret(PENDING)
    if not pend or not pysecrets.compare_digest(pend["state"], state or ""):
        raise YouTubeError("this sign-in link is stale: start Connect again")
    if time.time() - pend["at"] > 900:
        raise YouTubeError("the sign-in took too long: start Connect again")
    c = _client()
    r = _call("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"},
              urllib.parse.urlencode({
                  "code": code, "client_id": c["client_id"], "client_secret": c["client_secret"],
                  "redirect_uri": pend["redirect"], "grant_type": "authorization_code",
                  "code_verifier": pend["verifier"]}).encode())
    (secrets_dir() / PENDING).unlink(missing_ok=True)
    if r.status != 200:
        raise YouTubeError(f"Google refused the sign-in ({r.status}: {_reason(r)})")
    tok = r.json()
    if not tok.get("refresh_token"):
        raise YouTubeError("Google returned no refresh token: remove the app's access in your "
                           "Google account and connect again")
    _write_secret(TOKEN, {"refresh_token": tok["refresh_token"],
                          "access_token": tok.get("access_token"),
                          "expires_at": time.time() + int(tok.get("expires_in", 0)) - 60,
                          "scope": tok.get("scope", "")})
    ch = channel()
    _write_secret(TOKEN, {**_read_secret(TOKEN), "channel": ch})
    return ch


def access_token() -> str:
    tok = _read_secret(TOKEN)
    if not tok:
        raise NotConnected("connect your YouTube channel first")
    if tok.get("access_token") and tok.get("expires_at", 0) > time.time():
        return tok["access_token"]
    c = _client()
    r = _call("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"},
              urllib.parse.urlencode({"client_id": c["client_id"],
                                      "client_secret": c["client_secret"],
                                      "refresh_token": tok["refresh_token"],
                                      "grant_type": "refresh_token"}).encode())
    if r.status in (400, 401):
        raise NotConnected("YouTube access was revoked or expired: connect again")
    if r.status != 200:
        raise YouTubeError(f"couldn't refresh the YouTube sign-in ({r.status})")
    t = r.json()
    _write_secret(TOKEN, {**tok, "access_token": t["access_token"],
                          "expires_at": time.time() + int(t.get("expires_in", 0)) - 60})
    return t["access_token"]


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token()}"}


def channel() -> dict:
    r = _call("GET", f"{API}/channels?part=snippet&mine=true", _auth())
    if r.status != 200:
        raise YouTubeError(f"couldn't read your channel ({r.status}: {_reason(r)})")
    items = r.json().get("items") or []
    if not items:
        raise YouTubeError("this Google account has no YouTube channel")
    return {"id": items[0]["id"], "title": items[0]["snippet"]["title"]}


def disconnect() -> None:
    tok = _read_secret(TOKEN)
    if tok:
        try:  # best effort: the local token is removed either way
            _call("POST", REVOKE_URL, {"Content-Type": "application/x-www-form-urlencoded"},
                  urllib.parse.urlencode({"token": tok["refresh_token"]}).encode())
        except OSError as e:
            log.warning("revoking the YouTube token failed: %s", type(e).__name__)
    for n in (TOKEN, PENDING):
        (secrets_dir() / n).unlink(missing_ok=True)


def status() -> dict:
    tok = _read_secret(TOKEN)
    return {"client": _read_secret(CLIENT) is not None, "connected": tok is not None,
            "channel": (tok or {}).get("channel")}


def _reason(r: Response) -> str:
    try:
        e = r.json().get("error")
    except (ValueError, AttributeError):
        return r.body[:200].decode(errors="replace")
    if isinstance(e, dict):
        errs = e.get("errors") or [{}]
        return f"{errs[0].get('reason', '')} {e.get('message', '')}".strip()
    return str(e or r.body[:200])


# ---------- metadata + quota ----------


def check_metadata(title: str, description: str, tags: list[str], privacy: str) -> list[str]:
    """What YouTube would reject, in words (empty = fine)."""
    out = []
    if not title.strip():
        out.append("the title is empty")
    if len(title) > 100:
        out.append(f"the title is {len(title)} characters (YouTube allows 100)")
    if "<" in title or ">" in title or "<" in description or ">" in description:
        out.append("YouTube doesn't allow < or > in the title or description")
    if len(description.encode()) > 5000:
        out.append("the description is over 5000 bytes")
    # tags with spaces count their quotes
    if sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1) > 500:
        out.append("the tags are over 500 characters in total")
    if privacy not in PRIVACY:
        out.append(f"unknown visibility {privacy!r}")
    return out


def body(title: str, description: str, tags: list[str], privacy: str) -> dict:
    return {"snippet": {"title": title, "description": description, "tags": tags,
                        "categoryId": GAMING},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False,
                       "embeddable": True}}


def pacific_day(now: datetime | None = None) -> str:
    return (now or datetime.now(ZoneInfo("UTC"))).astimezone(
        ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")


def quota_needed(with_thumbnail: bool) -> int:
    return COST["insert"] + (COST["thumbnail"] if with_thumbnail else 0)


# ---------- resumable upload ----------


def open_session(meta: dict, size: int) -> str:
    """Start a resumable upload; returns the session URI (kept to resume after a crash)."""
    r = _call("POST", f"{UPLOAD}/videos?uploadType=resumable&part=snippet,status",
              {**_auth(), "Content-Type": "application/json; charset=UTF-8",
               "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
              json.dumps(meta).encode())
    if r.status == 403 and "quota" in _reason(r).lower():
        raise YouTubeError("YouTube's daily upload quota is used up: try again after midnight "
                           "Pacific time")
    if r.status != 200 or "location" not in r.headers:
        raise YouTubeError(f"YouTube didn't start the upload ({r.status}: {_reason(r)})")
    return r.headers["location"]


def _received(r: Response) -> int:
    rng = r.headers.get("range")  # "bytes=0-12345"
    return int(rng.rsplit("-", 1)[1]) + 1 if rng else 0


def resume_offset(session: str, size: int) -> tuple[int, dict | None]:
    """How much the session already has: (bytes, video resource if complete)."""
    r = _call("PUT", session, {**_auth(), "Content-Range": f"bytes */{size}",
                               "Content-Length": "0"}, b"")
    if r.status in (200, 201):
        return size, r.json()
    if r.status == 308:
        return _received(r), None
    if r.status == 404:
        raise YouTubeError("the upload session expired: start the upload again")
    raise YouTubeError(f"couldn't resume the upload ({r.status}: {_reason(r)})")


def send(session: str, path: Path, start: int, on_progress=None,  # noqa: ANN001
         retries: int = 5, sleep=time.sleep) -> dict:  # noqa: ANN001
    """Send the file from `start` in chunks; retries 5xx / network errors with backoff,
    asking the server where it stands each time. Returns the video resource."""
    size = path.stat().st_size
    pos, tries = start, 0
    with path.open("rb") as f:
        while True:
            f.seek(pos)
            chunk = f.read(CHUNK)
            end = pos + len(chunk) - 1
            try:
                r = _call("PUT", session, {**_auth(), "Content-Length": str(len(chunk)),
                                           "Content-Range": f"bytes {pos}-{end}/{size}"}, chunk)
            except OSError:
                r = Response(599, {}, b"")
            if r.status in (200, 201):
                if on_progress:
                    on_progress(size, size)
                return r.json()
            if r.status == 308:
                pos, tries = _received(r), 0
                if on_progress:
                    on_progress(pos, size)
                continue
            if r.status in (500, 502, 503, 504, 599) and tries < retries:
                tries += 1
                sleep(min(60, 2 ** tries))
                pos, done = resume_offset(session, size)
                if done:
                    return done
                continue
            raise YouTubeError(f"the upload failed ({r.status}: {_reason(r)})")


def set_thumbnail(video_id: str, jpg: Path) -> str | None:
    """None when set; else why not (unverified channels can't set custom thumbnails)."""
    r = _call("POST", f"{UPLOAD}/thumbnails/set?videoId={video_id}",
              {**_auth(), "Content-Type": "image/jpeg"}, jpg.read_bytes())
    return None if r.status == 200 else f"cover not set ({r.status}: {_reason(r)})"

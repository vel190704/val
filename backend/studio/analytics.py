"""I2: how the creator's uploaded Shorts did, next to how they were edited.

Only on request, only for videos this app uploaded, only with the access the creator granted:
- views / likes / comments come from the Data API (`videos.list`, the youtube.readonly scope
  H2 already has; 1 quota unit per 50 videos);
- average view percentage / duration and the retention curve come from the YouTube Analytics API
  and need the extra `yt-analytics.readonly` scope, asked for by a separate "Connect analytics".

Patterns are descriptive: per editing choice, the median of each group with its size. A
difference is only called out when both groups have at least `MIN_GROUP` Shorts and the medians
differ by `MIN_RATIO`; even then it is worded as what happened in these videos, never as the
effect causing views (the roadmap's rule, and the honest reading of a handful of uploads).
"""

from __future__ import annotations

import statistics
import urllib.parse
from datetime import date, timedelta

from studio import youtube as yt

ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
MIN_GROUP = 3
MIN_RATIO = 1.5
FEATURES = {"hook_style": "Hook", "layout": "Layout", "caption_preset": "Captions",
            "transition": "Transition", "pacing": "Pacing", "duration": "Length",
            "variant": "Variant"}


def has_analytics_scope() -> bool:
    tok = yt._read_secret(yt.TOKEN) or {}
    return ANALYTICS_SCOPE in (tok.get("scope") or "")


def fetch_stats(video_ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(video_ids), 50):
        ids = ",".join(video_ids[i:i + 50])
        r = yt._call("GET", f"{yt.API}/videos?part=statistics,status&id={ids}", yt._auth())
        if r.status != 200:
            raise yt.YouTubeError(f"couldn't read video statistics ({r.status}: "
                                  f"{yt._reason(r)})")
        for it in r.json().get("items") or []:
            st = it.get("statistics") or {}
            out[it["id"]] = {
                "views": int(st.get("viewCount", 0)),
                "likes": int(st["likeCount"]) if "likeCount" in st else None,
                "comments": int(st["commentCount"]) if "commentCount" in st else None,
                "privacy": (it.get("status") or {}).get("privacyStatus")}
    return out


def fetch_retention(video_id: str, published: date, today: date | None = None) -> dict | None:
    """Average view % / duration and the audience-retention curve; None without the scope."""
    if not has_analytics_scope():
        return None
    today = today or date.today()
    base = {"ids": "channel==MINE", "startDate": (published - timedelta(days=1)).isoformat(),
            "endDate": today.isoformat(), "filters": f"video=={video_id}"}
    q = urllib.parse.urlencode({**base, "metrics": "views,averageViewDuration,"
                                                  "averageViewPercentage"})
    r = yt._call("GET", f"{ANALYTICS}?{q}", yt._auth())
    if r.status != 200:
        raise yt.YouTubeError(f"couldn't read analytics ({r.status}: {yt._reason(r)})")
    rows = r.json().get("rows") or []
    out: dict = {"avg_view_s": None, "avg_view_pct": None, "curve": []}
    if rows:
        out["avg_view_s"], out["avg_view_pct"] = rows[0][1], rows[0][2]
    q = urllib.parse.urlencode({**base, "metrics": "audienceWatchRatio",
                                "dimensions": "elapsedVideoTimeRatio"})
    r = yt._call("GET", f"{ANALYTICS}?{q}", yt._auth())
    if r.status == 200:
        out["curve"] = [[round(a, 3), round(b, 3)] for a, b in r.json().get("rows") or []]
    return out


# ---------- patterns (pure) ----------


def _median(xs: list[float]) -> float | None:
    return statistics.median(xs) if xs else None


def patterns(shorts: list[dict], metric: str = "views") -> list[dict]:
    """`shorts`: [{title, features: {dim: value}, views, avg_view_pct, …}]. Per feature, the
    groups with their size and median; `note` says whether anything can be read from it."""
    out: list[dict] = []
    for dim, label in FEATURES.items():
        groups: dict[str, list[float]] = {}
        for s in shorts:
            v = (s.get("features") or {}).get(dim)
            m = s.get(metric)
            if v is None or m is None:
                continue
            for val in (v if isinstance(v, list) else [v]):
                groups.setdefault(str(val), []).append(float(m))
        if len(groups) < 2:
            continue
        rows = sorted(({"value": k, "n": len(xs), "median": _median(xs)}
                       for k, xs in groups.items()), key=lambda g: -(g["median"] or 0))
        big = [g for g in rows if g["n"] >= MIN_GROUP]
        if len(big) >= 2 and big[-1]["median"] and big[0]["median"] / big[-1]["median"] \
                >= MIN_RATIO:
            note = (f"In these Shorts, {label.lower()} “{big[0]['value']}” had a median "
                    f"{metric.replace('_', ' ')} of {big[0]['median']:g} (n={big[0]['n']}) vs "
                    f"{big[-1]['median']:g} for “{big[-1]['value']}” (n={big[-1]['n']}). "
                    "That's a pattern in your videos, not proof the edit caused it: topic, "
                    "timing and the algorithm vary too.")
            readable = True
        else:
            small = sum(g["n"] for g in rows)
            note = (f"Not enough to say: {small} Shorts split into groups of "
                    f"{', '.join(str(g['n']) for g in rows)} (needs ≥ {MIN_GROUP} in two "
                    f"groups and a clear gap)." if len(big) < 2 else
                    "No clear difference between the groups.")
            readable = False
        out.append({"feature": dim, "label": label, "metric": metric, "groups": rows,
                    "readable": readable, "note": note})
    return out

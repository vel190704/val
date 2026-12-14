"""I1 + I3: what the creator does with suggestions, and what it says about their taste.

Events are small facts recorded locally (`feedback_events`): a suggestion accepted / rejected,
a preset or variant used, a render rated, and — at every successful render — the choices the
Short actually shipped with ("final"), which captures manual adjustments without tracking each
edit. Nothing here leaves the machine.

The profile is derived, never assumed from one action: a preference needs at least
`MIN_EVENTS` observations and a clear share (`MIN_SHARE`), recent events weigh more
(half-life `HALF_LIFE_DAYS`), and every preference lists the evidence it rests on. The creator
can pin or ignore any preference (`overrides`), and reset everything.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

MIN_EVENTS = 3
MIN_SHARE = 0.6
HALF_LIFE_DAYS = 45

# preference dimension -> (label, how its value is read from events)
DIMENSIONS = {
    "hook_style": "Hook style",
    "variant_approach": "Variant approach you pick",
    "caption_preset": "Caption style",
    "meme_emotion": "Meme categories",
    "layout": "POV layout",
    "transition": "Transitions",
    "music_mood": "Music mood",
    "duration": "Typical length",
    "pacing": "Pacing",
}
ACTIONS = ("accepted", "rejected", "adjusted", "used", "rated", "final")


@dataclass
class Evidence:
    value: str
    weight: float  # decayed, signed (rejections count against)
    accepted: int = 0
    rejected: int = 0
    shipped: int = 0


@dataclass
class Preference:
    dimension: str
    label: str
    value: str | None  # None = no clear preference yet
    share: float
    events: int
    status: str  # learned | not_enough | mixed | pinned | ignored
    why: str
    options: list[dict] = field(default_factory=list)  # every value with its counts


def _age_days(when: datetime, now: datetime) -> float:
    w = when if when.tzinfo else when.replace(tzinfo=UTC)
    return max(0.0, (now - w).total_seconds() / 86400)


def _decay(days: float) -> float:
    return 0.5 ** (days / HALF_LIFE_DAYS)


def signals(ev: dict) -> list[tuple[str, str, float]]:
    """(dimension, value, sign) an event says something about. Unknown kinds say nothing."""
    kind, action, d = ev["kind"], ev["action"], ev.get("data") or {}
    sign = {"accepted": 1.0, "used": 1.0, "final": 1.0, "adjusted": 0.5,
            "rejected": -1.0}.get(action, 0.0)
    out: list[tuple[str, str, float]] = []
    if kind == "final":
        for dim in ("caption_preset", "layout", "transition", "music_mood", "pacing"):
            if d.get(dim):
                out.append((dim, str(d[dim]), 1.0))
        for h in d.get("hooks") or []:
            out.append(("hook_style", h, 1.0))
        if d.get("duration_ms"):
            out.append(("duration", duration_bucket(d["duration_ms"]), 1.0))
        return out
    if kind == "variant" and d.get("approach"):
        out.append(("variant_approach", d["approach"], sign))
    if kind in ("meme", "proposal_meme") and d.get("emotions"):
        for e in d["emotions"]:
            out.append(("meme_emotion", e, sign))
    if kind in ("story", "proposal_hooks") and d.get("emphasis"):
        out.append(("hook_style", d["emphasis"], sign))
    if kind == "audio" and d.get("mood"):
        out.append(("music_mood", d["mood"], sign))
    if kind == "preset" and d.get("caption_preset"):
        out.append(("caption_preset", d["caption_preset"], sign))
    if kind == "rating" and isinstance(d.get("stars"), int):
        # a rated Short says how much its own choices worked for the creator
        w = (d["stars"] - 3) / 2  # 1★ = -1 … 5★ = +1
        for dim, val, _ in signals({"kind": "final", "action": "final",
                                    "data": d.get("final") or {}}):
            out.append((dim, val, w))
    return out


def duration_bucket(ms: int) -> str:
    s = ms / 1000
    return "under 15 s" if s < 15 else "15–25 s" if s < 25 else "25–40 s" if s < 40 else \
        "over 40 s"


def profile(events: list[dict], overrides: dict[str, dict] | None = None,
            now: datetime | None = None) -> list[Preference]:
    """The preference profile from events (each {kind, action, data, created_at})."""
    now = now or datetime.now(UTC)
    overrides = overrides or {}
    acc: dict[str, dict[str, Evidence]] = defaultdict(dict)
    counts: dict[str, int] = defaultdict(int)
    for ev in events:
        k = _decay(_age_days(ev["created_at"], now))
        for dim, val, sign in signals(ev):
            e = acc[dim].setdefault(val, Evidence(val, 0.0))
            e.weight += sign * k
            if ev["action"] == "rejected":
                e.rejected += 1
            elif ev["kind"] == "final":
                e.shipped += 1
            elif sign > 0:
                e.accepted += 1
            counts[dim] += 1
    out: list[Preference] = []
    for dim, label in DIMENSIONS.items():
        opts = sorted(acc.get(dim, {}).values(), key=lambda e: -e.weight)
        n = counts.get(dim, 0)
        pos = sum(max(0.0, e.weight) for e in opts)
        best = opts[0] if opts and opts[0].weight > 0 else None
        share = round(best.weight / pos, 2) if best and pos else 0.0
        ov = overrides.get(dim) or {}
        options = [{"value": e.value, "weight": round(e.weight, 2), "accepted": e.accepted,
                    "rejected": e.rejected, "shipped": e.shipped} for e in opts]
        if ov.get("ignore"):
            out.append(Preference(dim, label, None, share, n, "ignored",
                                  "you chose to ignore this", options))
            continue
        if ov.get("pin"):
            out.append(Preference(dim, label, ov["pin"], 1.0, n, "pinned",
                                  "set by you", options))
            continue
        if n < MIN_EVENTS or best is None:
            out.append(Preference(dim, label, None, share, n, "not_enough",
                                  f"{n} observation{'s' if n != 1 else ''}; at least "
                                  f"{MIN_EVENTS} are needed", options))
        elif share < MIN_SHARE:
            out.append(Preference(dim, label, None, share, n, "mixed",
                                  f"no clear favourite yet ({best.value} at {share:.0%})", options))
        else:
            bits = [f"{best.shipped} shipped" if best.shipped else "",
                    f"{best.accepted} accepted" if best.accepted else "",
                    f"{best.rejected} rejected" if best.rejected else ""]
            out.append(Preference(dim, label, best.value, share, n, "learned",
                                  f"{best.value}: {', '.join(b for b in bits if b)} "
                                  f"({share:.0%} of the weight, recent counts more)", options))
    return out


def learned(prefs: list[Preference]) -> dict[str, str]:
    """dimension -> value, for the ones that are learned or pinned (what I3 may use)."""
    return {p.dimension: p.value for p in prefs
            if p.status in ("learned", "pinned") and p.value is not None}


def to_dicts(prefs: list[Preference]) -> list[dict]:
    return [asdict(p) for p in prefs]


# ---------- what a finished Short shipped with ----------


def final_choices(doc: dict, output_ms: int | None, music_mood: str | None = None) -> dict:
    """The choices a rendered Short actually has (manual adjustments included)."""
    hooks = doc.get("hooks") or {}
    hs = []
    if hooks.get("cold_open"):
        hs.append("cold_open")
    if hooks.get("freeze_frames"):
        hs.append("freeze")
    reps = hooks.get("replays") or []
    if reps:
        hs.append("replay")
    if any((r.get("speed") or 1) < 1 for r in hooks.get("speed_ramps") or []):
        hs.append("slow_motion")
    fast = any((r.get("speed") or 1) > 1 for r in hooks.get("speed_ramps") or [])
    if not hs:
        hs.append("none")
    lay = doc.get("layout") or {}
    mode = lay.get("type") or "center_crop"
    if lay.get("pov_cuts"):
        mode = f"{mode} + POV cuts"
    tr = (doc.get("transition") or {}).get("style")
    return {"caption_preset": (doc.get("captions") or {}).get("style_preset"),
            "layout": mode, "transition": tr, "music_mood": music_mood,
            "hooks": hs, "pacing": "fast-forwards" if fast else "real time",
            "duration_ms": output_ms}


def weight_for(value: str | None, pref: str | None, bonus: float = 0.1) -> float:
    """I3: a small ranking nudge for a suggestion matching a learned preference (never enough
    to put a weaker-evidence suggestion above a clearly stronger one)."""
    return bonus if value is not None and pref is not None and value == pref else 0.0


# ---------- store ----------

KINDS = ("final", "variant", "meme", "proposal_meme", "story", "proposal_hooks", "audio",
         "preset", "rating", "assist", "brand", "export", "upload")
OVERRIDES_KEY = "preferences"


def record(s, kind: str, action: str, data: dict | None = None,  # noqa: ANN001
           project_id: str | None = None, commit: bool = True) -> None:
    from studio.db.models import FeedbackEvent

    if kind not in KINDS or action not in ACTIONS:
        raise ValueError(f"unknown feedback {kind}/{action}")
    s.add(FeedbackEvent(project_id=project_id, kind=kind, action=action, data=data or {}))
    if commit:
        s.commit()


def events(s) -> list[dict]:  # noqa: ANN001
    from sqlmodel import col, select

    from studio.db.models import FeedbackEvent

    rows = s.exec(select(FeedbackEvent).order_by(col(FeedbackEvent.created_at).desc())).all()
    return [{"id": e.id, "project_id": e.project_id, "kind": e.kind, "action": e.action,
             "data": e.data, "created_at": e.created_at} for e in rows]


def get_overrides(s) -> dict:  # noqa: ANN001
    from studio.db.models import AppSetting

    row = s.get(AppSetting, OVERRIDES_KEY)
    return dict(row.value) if row and row.value else {}


def set_overrides(s, ov: dict) -> dict:  # noqa: ANN001
    from studio.db.models import AppSetting, utcnow

    clean = {}
    for dim, v in ov.items():
        if dim not in DIMENSIONS or not isinstance(v, dict):
            raise ValueError(f"unknown preference {dim!r}")
        if v.get("ignore"):
            clean[dim] = {"ignore": True}
        elif isinstance(v.get("pin"), str) and v["pin"].strip():
            clean[dim] = {"pin": v["pin"].strip()[:60]}
    row = s.get(AppSetting, OVERRIDES_KEY) or AppSetting(key=OVERRIDES_KEY)
    row.value, row.updated_at = clean, utcnow()
    s.add(row)
    s.commit()
    return clean


def current(s) -> dict[str, str]:  # noqa: ANN001
    """The learned / pinned preferences (what suggestions may lean on)."""
    return learned(profile(events(s), get_overrides(s)))

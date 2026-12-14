"""G4: multi-turn editing with the assistant.

A session is a run of turns (brief → proposal → accept / part / reject). Each new brief is sent
with what happened before (briefs, summaries, which changes were kept) and an index of the edit's
items with the turn that added them, so "make that meme smaller" or "undo the replay you added"
can be resolved to an item id instead of guessed. The pure parts are `history_for_prompt` and
`items_index`; the rest keeps the turns in the database.

Nothing here changes the edit: accepting still goes through POST /composition/patch, and undoing a
session restores the version taken before its first accepted change (studio/versions.py).
"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session, col, select

from studio.db.models import AssistSession, AssistTurn

MAX_HISTORY = 8  # turns sent back to the model; older ones are summarised by count
_TIME_KEYS = ("start_ms", "end_ms", "at_ms", "from_ms", "to_ms", "hold_ms")
_LABEL_KEYS = ("text", "title", "label", "name", "speaker")
# lists whose items the creator might refer to ("that meme", "the second replay")
_LISTS = (("overlays",), ("hooks", "freeze_frames"), ("hooks", "replays"),
          ("hooks", "speed_ramps"), ("audio", "tracks"), ("layout", "pov_cuts"),
          ("audio", "music", "drops"))


def added_by_turn(turns: list[AssistTurn]) -> dict[str, int]:
    """Item id → number of the accepted turn whose (kept) operations added it."""
    out: dict[str, int] = {}
    for t in turns:
        if t.status not in ("accepted", "partial"):
            continue
        kept = set(t.kept) if t.kept is not None else set(range(len(t.patch)))
        for i, op in enumerate(t.patch):
            v = op.get("value") if isinstance(op, dict) else None
            if i in kept and op.get("op") in ("add", "replace", "copy") and isinstance(v, dict) \
                    and isinstance(v.get("id"), str):
                out.setdefault(v["id"], t.n)
    return out


def items_index(doc: dict, added: dict[str, int] | None = None) -> list[dict]:
    """Every addressable item: JSON pointer, id, kind, times, a short label, and which turn of
    this session added it (if one did)."""
    added = added or {}
    out: list[dict] = []
    for keys in _LISTS:
        cur: Any = doc
        for k in keys:
            cur = cur.get(k) if isinstance(cur, dict) else None
        if not isinstance(cur, list):
            continue
        for i, it in enumerate(cur):
            if not isinstance(it, dict):
                continue
            row: dict[str, Any] = {"path": "/" + "/".join(keys) + f"/{i}"}
            if isinstance(it.get("id"), str):
                row["id"] = it["id"]
            row["kind"] = it.get("kind") or keys[-1].rstrip("s")
            row.update({k: it[k] for k in _TIME_KEYS if isinstance(it.get(k), int)})
            label = next((str(it[k]) for k in _LABEL_KEYS if it.get(k)), "")
            if label:
                row["label"] = label[:60]
            if it.get("asset_id"):
                row["asset_id"] = it["asset_id"]
            if row.get("id") in added:
                row["added_in_turn"] = added[row["id"]]
            out.append(row)
    return out


def history_for_prompt(turns: list[AssistTurn]) -> list[dict]:
    """Earlier turns as the model should see them: the brief, what it proposed, and what the
    creator did with it (kept changes listed; rejected ones named so they aren't proposed again)."""
    done = [t for t in turns if t.status not in ("pending",)]
    out: list[dict] = []
    if len(done) > MAX_HISTORY:
        out.append({"note": f"{len(done) - MAX_HISTORY} earlier turns omitted"})
    for t in done[-MAX_HISTORY:]:
        row: dict[str, Any] = {"turn": t.n, "brief": t.brief[:600], "outcome": t.status}
        if t.summary:
            row["your_summary"] = t.summary[:400]
        if t.status in ("accepted", "partial"):
            kept = set(t.kept) if t.kept is not None else set(range(len(t.changes)))
            row["kept_changes"] = [c[:160] for i, c in enumerate(t.changes) if i in kept]
            left = [c[:160] for i, c in enumerate(t.changes) if i not in kept]
            if left:
                row["left_out_changes"] = left
        elif t.status == "rejected":
            row["rejected_changes"] = [c[:160] for c in t.changes]
        elif t.status == "failed":
            row["error"] = t.error[:200]
        out.append(row)
    return out


# ---------- store ----------


def current_session(s: Session, project_id: str) -> AssistSession | None:
    """The latest session of the project (possibly undone: the next brief then starts anew)."""
    return s.exec(select(AssistSession).where(AssistSession.project_id == project_id)
                  .order_by(col(AssistSession.created_at).desc())).first()


def new_session(s: Session, project_id: str) -> AssistSession:
    a = AssistSession(project_id=project_id)
    s.add(a)
    s.flush()
    return a


def turns(s: Session, session_id: str) -> list[AssistTurn]:
    return list(s.exec(select(AssistTurn).where(AssistTurn.session_id == session_id)
                       .order_by(col(AssistTurn.n))).all())


def add_turn(s: Session, sess: AssistSession, brief: str) -> AssistTurn:
    prev = turns(s, sess.id)
    t = AssistTurn(project_id=sess.project_id, session_id=sess.id,
                   n=(prev[-1].n + 1) if prev else 1, brief=brief)
    s.add(t)
    s.flush()
    return t


def turn_out(t: AssistTurn) -> dict:
    return {"id": t.id, "n": t.n, "brief": t.brief, "status": t.status, "job_id": t.job_id,
            "summary": t.summary, "patch": t.patch, "changes": t.changes,
            "uncertain": t.uncertain, "kept": t.kept, "base_hash": t.base_hash, "error": t.error,
            "created_at": t.created_at.isoformat()}


def session_out(s: Session, sess: AssistSession | None) -> dict:
    if sess is None:
        return {"id": None, "turns": [], "can_undo": False}
    ts = turns(s, sess.id)
    return {"id": sess.id, "version_id": sess.version_id, "undone": sess.undone,
            "can_undo": sess.version_id is not None and not sess.undone
            and any(t.status in ("accepted", "partial") for t in ts),
            "turns": [turn_out(t) for t in ts]}

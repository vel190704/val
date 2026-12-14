"""Edit-by-chat (M5): an LLM proposes changes to project.json as an RFC 6902 JSON Patch.

The creator stays in control (rule 4): a proposal is only *shown*; nothing changes until they
accept it, and the patch is applied through the same validation as a manual edit. The model only
sees the creator's brief, the project, its transcript and the cheap highlight signals, and is told
not to invent events (rule 6) and to list what it is unsure about.

The model is called through the official `anthropic` SDK, an optional install like OCR
(`uv --directory backend sync --extra ai`); credentials come from `ant auth login` or
`ANTHROPIC_API_KEY`. Tests plug in a fake provider.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

DEFAULT_MODEL = "claude-opus-5-5"


class PatchError(ValueError):
    pass


# ---------- RFC 6902 ----------


def _tokens(pointer: str) -> list[str]:
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise PatchError(f"bad JSON pointer {pointer!r}")
    return [t.replace("~1", "/").replace("~0", "~") for t in pointer[1:].split("/")]


def _index(container: list, tok: str, *, for_add: bool) -> int:
    if tok == "-" and for_add:
        return len(container)
    if not re.fullmatch(r"0|[1-9][0-9]*", tok):
        raise PatchError(f"bad array index {tok!r}")
    i = int(tok)
    if i > len(container) or (i == len(container) and not for_add):
        raise PatchError(f"array index {i} out of range")
    return i


def _parent(doc: Any, pointer: str) -> tuple[Any, str]:
    toks = _tokens(pointer)
    if not toks:
        raise PatchError("operations on the whole document are not allowed")
    cur = doc
    for t in toks[:-1]:
        if isinstance(cur, list):
            cur = cur[_index(cur, t, for_add=False)]
        elif isinstance(cur, dict) and t in cur:
            cur = cur[t]
        else:
            raise PatchError(f"path {pointer!r} does not exist")
    return cur, toks[-1]


def _get(doc: Any, pointer: str) -> Any:
    cur = doc
    for t in _tokens(pointer):
        if isinstance(cur, list):
            cur = cur[_index(cur, t, for_add=False)]
        elif isinstance(cur, dict) and t in cur:
            cur = cur[t]
        else:
            raise PatchError(f"path {pointer!r} does not exist")
    return cur


def _add(doc: Any, pointer: str, value: Any) -> None:
    parent, last = _parent(doc, pointer)
    if isinstance(parent, list):
        parent.insert(_index(parent, last, for_add=True), value)
    elif isinstance(parent, dict):
        parent[last] = value
    else:
        raise PatchError(f"cannot add below a value at {pointer!r}")


def _remove(doc: Any, pointer: str) -> Any:
    parent, last = _parent(doc, pointer)
    if isinstance(parent, list):
        return parent.pop(_index(parent, last, for_add=False))
    if isinstance(parent, dict) and last in parent:
        return parent.pop(last)
    raise PatchError(f"path {pointer!r} does not exist")


def apply_patch(doc: Any, ops: list[dict]) -> Any:
    """Apply a JSON Patch to a deep copy (all or nothing)."""
    out = copy.deepcopy(doc)
    if not isinstance(ops, list):
        raise PatchError("a patch is a list of operations")
    for n, op in enumerate(ops):
        if not isinstance(op, dict) or "op" not in op or "path" not in op:
            raise PatchError(f"operation {n}: needs 'op' and 'path'")
        kind, path = op["op"], op["path"]
        try:
            if kind == "add":
                _add(out, path, copy.deepcopy(op["value"]))
            elif kind == "remove":
                _remove(out, path)
            elif kind == "replace":
                _remove(out, path)
                _add(out, path, copy.deepcopy(op["value"]))
            elif kind == "move":
                if path.startswith(op["from"] + "/"):
                    raise PatchError("cannot move a value into itself")
                _add(out, path, _remove(out, op["from"]))
            elif kind == "copy":
                _add(out, path, copy.deepcopy(_get(out, op["from"])))
            elif kind == "test":
                if _get(out, path) != op["value"]:
                    raise PatchError(f"test failed at {path!r}")
            else:
                raise PatchError(f"unknown op {kind!r}")
        except KeyError as e:
            raise PatchError(f"operation {n} ({kind}): missing {e.args[0]!r}") from e
        except PatchError as e:
            raise PatchError(f"operation {n} ({kind} {path}): {e}") from e
    return out


# ---------- accepting only some operations (phase B) ----------
# Array indexes in a patch assume every earlier operation ran: dropping "remove /overlays/1"
# would make "replace /overlays/2/x" hit the wrong item. So items are tracked by their `id`
# (overlays, caption segments, hooks, tracks all have one) and the kept operations are re-addressed.


def _esc(t: str) -> str:
    return t.replace("~", "~0").replace("/", "~1")


def _anchors(doc: Any, pointer: str, insert_last: bool) -> list[tuple[int, str]]:
    """(token position, item id) for every list index on the path whose item has an id."""
    out: list[tuple[int, str]] = []
    cur = doc
    toks = _tokens(pointer)
    for j, t in enumerate(toks):
        if isinstance(cur, list):
            if j == len(toks) - 1 and insert_last:
                break
            el = cur[_index(cur, t, for_add=False)]
            if isinstance(el, dict) and isinstance(el.get("id"), str):
                out.append((j, el["id"]))
            cur = el
        elif isinstance(cur, dict) and t in cur:
            cur = cur[t]
        else:
            break
    return out


class _Missing(PatchError):
    def __init__(self, item_id: str):
        super().__init__(item_id)
        self.item_id = item_id


def _readdress(doc: Any, pointer: str, anchors: list[tuple[int, str]]) -> str:
    toks = _tokens(pointer)
    want = dict(anchors)
    cur = doc
    for j, t in enumerate(toks):
        if isinstance(cur, list):
            if j in want:
                k = next((i for i, el in enumerate(cur)
                          if isinstance(el, dict) and el.get("id") == want[j]), None)
                if k is None:
                    raise _Missing(want[j])
                toks[j] = str(k)
            elif j == len(toks) - 1:
                if t != "-" and t.isdigit():
                    toks[j] = str(min(int(t), len(cur)))  # insertion point: clamp
                break
            cur = cur[_index(cur, toks[j], for_add=False)]
        elif isinstance(cur, dict) and t in cur:
            cur = cur[t]
        else:
            break
    return "/" + "/".join(_esc(t) for t in toks)


def _ids_in(v: Any) -> set[str]:
    if isinstance(v, dict):
        own = {v["id"]} if isinstance(v.get("id"), str) else set()
        return own.union(*(_ids_in(x) for x in v.values())) if v else own
    if isinstance(v, list):
        return set().union(*(_ids_in(x) for x in v)) if v else set()
    return set()


def select_ops(doc: dict, ops: list[dict], keep: list[int]) -> list[dict]:
    """The kept operations (0-based, in order), re-addressed so they apply without the others.
    PatchError if a kept change edits something only a left-out change creates."""
    if not isinstance(ops, list):
        raise PatchError("a patch is a list of operations")
    keep_set = set(keep)
    if any(not 0 <= k < len(ops) for k in keep_set):
        raise PatchError("unknown change number")
    sim = copy.deepcopy(doc)
    plan: list[tuple[int, dict, list, list]] = []
    made_by: dict[str, int] = {}
    for n, op in enumerate(ops):
        kind = op.get("op")
        a_path = _anchors(sim, op.get("path", ""), insert_last=kind in ("add", "move", "copy"))
        a_from = _anchors(sim, op["from"], insert_last=False) if "from" in op else []
        before = _ids_in(sim)
        sim = apply_patch(sim, [op])
        for i in _ids_in(sim) - before:
            made_by.setdefault(i, n)
        plan.append((n, op, a_path, a_from))
    cur = copy.deepcopy(doc)
    out: list[dict] = []
    for n, op, a_path, a_from in plan:
        if n not in keep_set:
            continue
        try:
            new = dict(op)
            if "from" in op:
                new["from"] = _readdress(cur, op["from"], a_from)
            new["path"] = _readdress(cur, op["path"], a_path)
        except _Missing as e:
            dep = made_by.get(e.item_id)
            hint = f": keep change {dep + 1} too" if dep is not None else ""
            raise PatchError(f"change {n + 1} edits {e.item_id!r}, which a change you left out "
                             f"adds or removes{hint}") from None
        cur = apply_patch(cur, [new])
        out.append(new)
    return out


# ---------- what the assistant may touch ----------

# Identity, sources and output format are the creator's (rules 1, 5); asset references must come
# from the creator's library, not be made up. Checked on the *result*, so replacing a parent
# (e.g. all of /captions) can't sneak a change through.
_TRACK_IDENTITY = ("id", "kind", "source_id", "stream_index", "asset_id", "path", "label",
                   "sync_offset_ms")


def protected_view(doc: dict) -> dict:
    return {
        "schema_version": doc.get("schema_version"), "project": doc.get("project"),
        "output": doc.get("output"), "sources": doc.get("sources"), "roster": doc.get("roster"),
        "privacy": doc.get("privacy"), "narration": doc.get("narration"),
        "music": (doc.get("audio") or {}).get("music"),
        "tracks": [{k: t.get(k) for k in _TRACK_IDENTITY}
                   for t in (doc.get("audio") or {}).get("tracks", [])],
        "transcript_track_ids": (doc.get("captions") or {}).get("transcript_track_ids"),
        "logo": (doc.get("branding") or {}).get("logo_asset_id"),
        "profanity": doc.get("profanity"), "publish": doc.get("publish"),
        # E2: moving the clip start must rebase every timed item (the Clip step does that);
        # a patch could only shift the start under them. The end may change.
        "clip_start": {k: (doc.get("clip") or {}).get(k) for k in ("source_id", "in_ms")},
    }


def protected_changes(before: dict, after: dict) -> list[str]:
    a, b = protected_view(before), protected_view(after)
    return [k for k in a if a[k] != b[k]]


def _new_asset_refs(before: dict, after: dict) -> list[str]:
    """Overlay asset ids the patch introduces that weren't in the project already."""
    def ids(d: dict) -> set[str]:
        return {o["asset_id"] for o in d.get("overlays", []) if o.get("asset_id")}
    return sorted(ids(after) - ids(before))


def doc_hash(doc: dict) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()[:16]


# ---------- prompt ----------

SYSTEM = """You edit VALORANT YouTube Shorts for a creator. The Short is described by a JSON \
document (project.json) whose JSON Schema is below. You propose changes as an RFC 6902 JSON Patch.

Rules:
- The creator decides. Make only the changes the brief asks for (or that clearly serve it); keep \
everything else as it is. If the brief is unclear, make a minimal proposal and say what you assumed.
- Never invent match events, kills, clutches or quotes. Use only the creator's brief, the \
transcript lines and the highlight signals given to you. A signal such as "killfeed changed" or \
"comms got loud" says something happened, not what. If you rely on a guess, list it in "uncertain".
- Times are integer milliseconds on the clip timeline (0 = clip start, see clip.in_ms/out_ms; \
caption, overlay and hook times are all relative to the clip start, and must stay inside the clip).
- Do not touch: schema_version, project, output, sources, roster, privacy, narration, audio.music, \
profanity, publish, captions.transcript_track_ids, clip.source_id, clip.in_ms, audio \
track identity fields (id/kind/source_id/stream_index/asset_id/path/label/sync_offset_ms). You \
may change gain_db/mute/fades of existing tracks, and clip.out_ms (a shorter or longer end). To \
start the clip elsewhere, say so in the summary: the creator moves the start in the Clip step, \
which keeps every caption, overlay and hook on its moment.
- Only reference library assets (asset_id) listed under "library". New ids for overlays/hooks: \
short lowercase strings like "ai_freeze_1".
- Caption text must stay faithful to what was said; you may shorten, split, fix spelling, or set \
emphasis on words.
- Captions are drawn only while captions.enabled is true. If you add or change caption segments \
and it is false, also set /captions/enabled to true.
- This may be a conversation: "earlier turns" lists the creator's previous briefs, your \
summaries and which of your changes they kept, left out or rejected. "items" lists every item \
with its current JSON pointer, id and the turn that added it. Resolve "that", "it", "the one you \
added" to an item there; if more than one item fits, change none of them and ask in "uncertain". \
Don't propose again what the creator rejected or left out unless the new brief asks for it. \
Earlier changes are already applied: patch the project as it is now.

Reply with only a JSON object, no prose around it:
{"summary": "<one or two sentences for the creator>", \
"patch": [<RFC 6902 operations>], "uncertain": ["<anything you guessed>"]}

JSON Schema of project.json:
"""


def schema_text() -> str:
    from studio.schema import Composition

    return json.dumps(Composition.model_json_schema(), separators=(",", ":"))


def build_user_message(doc: dict, brief: str, moments: list[dict], library: list[dict],
                       history: list[dict] | None = None,
                       items: list[dict] | None = None) -> str:
    slim = copy.deepcopy(doc)
    for seg in slim.get("captions", {}).get("segments", []):
        seg.pop("words", None)  # word timings are bulky; indexes are unchanged
    parts = [
        "Creator's brief:\n" + brief.strip(),
        "project.json (caption word timings omitted):\n" + json.dumps(slim, separators=(",", ":")),
        "Highlight signals inside the clip (clip time):\n" + (json.dumps(moments) if moments
                                                              else "none"),
        "library (assets you may reference):\n" + (json.dumps(library) if library else "none"),
    ]
    if items is not None:
        parts.insert(2, "items (current JSON pointers):\n"
                     + json.dumps(items, separators=(",", ":")))
    if history:
        parts.insert(0, "Earlier turns of this conversation (oldest first):\n"
                     + json.dumps(history, ensure_ascii=False))
    return "\n\n".join(parts)


# ---------- providers ----------


class Provider(Protocol):
    def complete(self, system: str, user: str) -> str: ...


class AssistantUnavailable(RuntimeError):
    pass


NOT_SIGNED_IN = (
    "Not signed in to the Claude API: run `ant auth login` "
    "(or set ANTHROPIC_API_KEY), then restart the worker."
)


class AnthropicProvider:
    """Claude via the official SDK. Refusals fall back server-side (`fallbacks: "default"`)."""

    def __init__(
        self, model: str = DEFAULT_MODEL, effort: str = "high", api_key: str = ""
    ) -> None:
        try:
            import anthropic
        except ImportError as e:
            raise AssistantUnavailable(
                "The assistant needs the Anthropic SDK: "
                "`uv --directory backend sync --extra ai` (or `make setup`), "
                "then restart the worker. "
                "Sign in with `ant auth login` (or set ANTHROPIC_API_KEY)."
            ) from e
        self._anthropic = anthropic
        # explicit key (from .env) or the SDK's own lookup (env var / `ant auth login` profile)
        self._client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self.model = model
        self.effort = effort

    def complete(self, system: str, user: str) -> str:
        a = self._anthropic
        try:
            r = self._client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={"effort": self.effort},
                # the schema + rules never change: cache them
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
            )
        except a.AuthenticationError as e:
            raise AssistantUnavailable(NOT_SIGNED_IN) from e
        except TypeError as e:  # the SDK found no credentials at all
            if "authentication" not in str(e):
                raise
            raise AssistantUnavailable(NOT_SIGNED_IN) from e
        except a.RateLimitError as e:
            raise AssistantUnavailable("Claude API rate limit: try again in a minute.") from e
        except a.APIConnectionError as e:
            raise AssistantUnavailable("Couldn't reach the Claude API (offline?).") from e
        if r.stop_reason == "refusal":
            raise AssistantUnavailable("The model declined this request.")
        if r.stop_reason == "max_tokens":
            raise ValueError("the proposal was cut off (too long): ask for fewer changes")
        return "".join(b.text for b in r.content if b.type == "text")


_override: Provider | None = None


def set_provider(p: Provider | None) -> None:
    global _override
    _override = p


def get_provider() -> Provider:
    if _override is not None:
        return _override
    from studio.config import get_settings

    st = get_settings()
    return AnthropicProvider(model=st.llm_model, effort=st.llm_effort,
                             api_key=st.anthropic_api_key.get_secret_value())


# ---------- proposals ----------


@dataclass
class Proposal:
    summary: str
    patch: list[dict]
    uncertain: list[str] = field(default_factory=list)
    attempts: int = 1


def parse_reply(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)  # tolerate a code fence around the object
    if not m:
        raise ValueError("the model did not return a JSON object")
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise ValueError(f"the reply was not valid JSON: {e}") from e
    if not isinstance(obj, dict) or not isinstance(obj.get("patch"), list):
        raise ValueError('the reply needs a "patch" list')
    return obj


def check_patch(doc: dict, ops: list[dict], validate) -> dict:  # noqa: ANN001
    """Apply + validate; returns the patched document or raises ValueError with reasons."""
    after = apply_patch(doc, ops)
    bad = protected_changes(doc, after)
    if bad:
        raise ValueError(f"the patch changes fields the assistant may not change: {bad}")
    validate(after)
    return after


def _show_new_captions(doc: dict, ops: list[dict], after: dict, validate):  # noqa: ANN001
    """Caption segments the patch adds or edits are invisible while captions are switched off.
    Add the switch as one more (reviewable) operation instead of shipping an edit that does
    nothing on screen."""
    cap_b, cap_a = doc.get("captions") or {}, after.get("captions") or {}
    if cap_a.get("enabled") or not cap_a.get("segments") \
            or cap_a.get("segments") == cap_b.get("segments"):
        return ops, after, ""
    ops = [*ops, {"op": "replace", "path": "/captions/enabled", "value": True}]
    return ops, check_patch(doc, ops, validate), "Captions were off, so this also turns them on."


def propose(doc: dict, brief: str, *, moments: list[dict], library: list[dict],
            validate, provider: Provider | None = None, retries: int = 1,  # noqa: ANN001
            history: list[dict] | None = None, items: list[dict] | None = None) -> Proposal:
    """Ask for a patch; if it doesn't apply or validate, show the model the error once."""
    prov = provider or get_provider()
    library_ids = {x["id"] for x in library}
    system = SYSTEM + schema_text()
    user = build_user_message(doc, brief, moments, library, history, items)
    last_err = ""
    for attempt in range(1, retries + 2):
        msg = user if not last_err else (
            f"{user}\n\nYour previous patch was rejected: {last_err}\n"
            "Reply again with a corrected JSON object.")
        try:
            obj = parse_reply(prov.complete(system, msg))
            ops = obj["patch"]
            after = check_patch(doc, ops, validate)
            unknown = [a for a in _new_asset_refs(doc, after) if a not in library_ids]
            if unknown:
                raise ValueError(f"unknown asset ids (not in the library): {unknown}")
            ops, after, note = _show_new_captions(doc, ops, after, validate)
        except (ValueError, PatchError) as e:
            last_err = str(e)[:1500]
            continue
        summary = str(obj.get("summary", "")).strip()
        return Proposal(f"{summary} {note}".strip() if note else summary, ops,
                        [str(u) for u in obj.get("uncertain", []) if str(u).strip()], attempt)
    raise ValueError(f"no valid proposal after {retries + 1} tries: {last_err}")


def describe(doc: dict, ops: list[dict]) -> list[str]:
    """One human-readable line per operation, for the review list."""
    out = []
    for op in ops:
        p, kind = op.get("path", ""), op.get("op")
        val = op.get("value")
        short = json.dumps(val)[:120] if val is not None else ""
        if kind == "replace":
            try:
                old = json.dumps(_get(doc, p))[:60]
            except PatchError:
                old = "?"
            out.append(f"change {p}: {old} → {short}")
        elif kind == "add":
            out.append(f"add {p}: {short}")
        elif kind == "remove":
            out.append(f"remove {p}")
        elif kind in ("move", "copy"):
            out.append(f"{kind} {op.get('from')} → {p}")
        else:
            out.append(f"{kind} {p}")
    return out

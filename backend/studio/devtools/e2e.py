"""End-to-end M1 run without real footage (`make e2e`).

speech fixture (espeak comms on the voice_chat track) -> add (reference mode) -> ingest ->
init composition with clip in/out -> extract -> transcribe -> apply captions -> render ->
validate. Drives the real FastAPI app in-process and runs jobs inline, so it needs no
running server/worker. Output: `<STUDIO_STORAGE_DIR>/e2e/short.mp4` + `short.report.json`.

    uv --directory backend run python -m studio.devtools.e2e [--keep]
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def _step(msg: str) -> float:
    print(f"==> {msg}", flush=True)
    return time.monotonic()


def _run_jobs() -> None:
    from studio.worker.runner import run_once

    while run_once("e2e") is not None:
        pass


def main(argv: list[str]) -> int:
    keep = "--keep" in argv
    base = Path(os.environ.get("STUDIO_STORAGE_DIR", REPO / "storage")).resolve() / "e2e"
    if base.exists() and not keep:
        shutil.rmtree(base)
    clips, store = base / "clips", base / "storage"
    clips.mkdir(parents=True, exist_ok=True)
    # isolate from the user's real DB/storage; settings are read on first use
    os.environ["STUDIO_STORAGE_DIR"] = str(store)
    os.environ.pop("STUDIO_DATABASE_URL", None)
    os.environ["STUDIO_SOURCE_ROOTS"] = str(clips)
    os.environ.setdefault("STUDIO_WHISPER_MODEL", "tiny.en")
    os.environ.setdefault("STUDIO_MIN_FREE_BYTES", str(500 * 1024**2))

    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.config import get_settings
    from studio.devtools import speech_fixture

    get_settings.cache_clear()
    t0 = _step("generate speech fixture")
    fx = speech_fixture.build(clips)
    if fx is None:
        print("espeak-ng is required for the e2e fixture", file=sys.stderr)
        return 2
    src = clips / "e2e comms clip.mkv"  # space on purpose
    fx.rename(src)

    def ok(r):  # noqa: ANN001, ANN202
        if not 200 <= r.status_code < 300:
            raise SystemExit(f"{r.request.method} {r.request.url} -> {r.status_code}: {r.text}")
        return r.json()

    with TestClient(create_app()) as c:
        _step("create project + add clip (reference mode) + ingest")
        pid = ok(c.post("/api/projects", json={"title": "e2e"}))["id"]
        mid = ok(c.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}))["id"]
        _run_jobs()
        m = ok(c.get(f"/api/media/{mid}"))
        if m["status"] != "ready":
            raise SystemExit(f"ingest failed: {m}")
        print("    tracks:", [a["label"] for a in m["audio_streams"]])

        _step("init composition (clip 0.5 s - 10.5 s)")
        comp = ok(c.post(f"/api/projects/{pid}/composition/init",
                         json={"media_id": mid, "in_ms": 500, "out_ms": 10500}))

        _step(f"transcribe voice_chat (whisper {os.environ['STUDIO_WHISPER_MODEL']})")
        j = ok(c.post(f"/api/projects/{pid}/transcribe", json={"language": "en"}))
        _run_jobs()
        j = ok(c.get(f"/api/jobs/{j['id']}"))
        if j["status"] != "succeeded":
            raise SystemExit(f"transcribe failed: {j['error']}")
        segs = j["result"]["segments"]
        for sg in segs:
            flag = " (uncertain)" if sg.get("uncertain") else ""
            print(f"    {sg['start_ms']:>6}-{sg['end_ms']:<6} {sg['text']}{flag}")

        _step("apply captions + save")
        comp["captions"]["segments"] = segs
        comp["captions"]["style_preset"] = "purple_outline_bold"
        comp["layout"]["type"] = "blurred_fill"
        ok(c.put(f"/api/projects/{pid}/composition", json=comp))

        _step("render (extract -> base -> mix -> overlay -> mux -> validate)")
        rid = ok(c.post(f"/api/projects/{pid}/renders"))["id"]
        _run_jobs()
        r = ok(c.get(f"/api/renders/{rid}"))
        report = r.get("report") or {}
        out = base / "short.mp4"
        if r["status"] == "succeeded":
            out.write_bytes(c.get(r["output_url"]).content)
        (base / "short.report.json").write_text(json.dumps(report, indent=2))

    v = report.get("validation") or {}
    print()
    for chk in v.get("checks", []):
        mark = "ok  " if chk.get("ok") else "FAIL"
        print(f"    {mark} {chk.get('name')}: {chk.get('actual') or ''}")
    if r["status"] != "succeeded" or not v.get("ok"):
        print(f"\nE2E FAILED ({r['status']}): {r.get('error') or 'validation failed'}",
              file=sys.stderr)
        return 1
    print(f"\nE2E OK in {time.monotonic() - t0:.0f}s -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

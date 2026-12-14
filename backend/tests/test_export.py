"""H1: export presets, organised folders, checks against the master, history, comparing renders."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from studio import export as ex


def test_presets_and_custom_settings_resolve():
    assert ex.resolve("youtube", master_fps=60) == ("youtube", ex.Settings())
    pid, st = ex.resolve("youtube_30", master_fps=60)
    assert pid == "youtube_30" and st == ex.Settings(1080, 30, "high")
    # 30 fps master: "30 fps" is the master's own rate, nothing to drop
    assert ex.resolve("youtube_30", master_fps=30)[1] == ex.Settings(1080, None, "high")
    assert ex.resolve("youtube", width=720, master_fps=30) == ("custom",
                                                               ex.Settings(720, None, "high"))
    assert ex.resolve(None, quality="small", master_fps=30)[0] == "custom"
    for bad in ({"fps": 60}, {"width": 1440}, {"quality": "ultra"}, {"fps": 25}):
        with pytest.raises(ValueError):
            ex.resolve("youtube", master_fps=30, **bad)
    with pytest.raises(ValueError, match="unknown export preset"):
        ex.resolve("tiktok")
    assert ex.Settings(540).height == 960


def test_ffmpeg_args_copy_scale_and_audio():
    src, out = Path("m.mp4"), Path("o.mp4")
    copy = ex.ffmpeg_args(src, out, ex.Settings(), "libx264", 256)
    assert copy[copy.index("-c") + 1] == "copy" and "-vf" not in copy
    a = ex.ffmpeg_args(src, out, ex.Settings(540, 30, "small"), "libx264", 256)
    assert a[a.index("-vf") + 1] == "scale=540:960:flags=lanczos,fps=30"
    assert a[a.index("-c:a") + 1] == "aac" and a[a.index("-b:a") + 1] == "160k"
    assert a[a.index("-maxrate") + 1] == "5000k" and a[a.index("-crf") + 1] == "24"
    h = ex.ffmpeg_args(src, out, ex.Settings(1080, 30, "high"), "libx264", 256)
    assert h[h.index("-vf") + 1] == "fps=30" and h[h.index("-c:a") + 1] == "copy"
    assert not ex.audio_copied(ex.Settings(540, 30, "small"), 256)
    assert ex.audio_copied(ex.Settings(540, 30, "small"), 128)  # never upsample the audio


def test_organised_paths_never_overwrite(tmp_path):
    when = datetime(2026, 12, 14, 9, 30)
    p = ex.target_path(tmp_path, "Ascent nights!", "NO WAY 😱", "Teaser first", "share_720",
                       when)
    assert p == tmp_path / "ascent-nights" / "2026-12-14_no-way_teaser-first_share_720.mp4"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"x")
    q = ex.target_path(tmp_path, "Ascent nights!", "NO WAY 😱", "Teaser first", "share_720",
                       when)
    assert q.name.endswith("_share_720_2.mp4")
    assert ex.target_path(tmp_path, "çà", None, None, "youtube", when).parent.name == "ca"


def test_loudness_checks_against_the_master():
    m = {"integrated_lufs": -14.0, "true_peak_dbtp": -1.2}
    ok = ex.loudness_checks(m, {"integrated_lufs": -14.05, "true_peak_dbtp": -1.1}, -1.0, True)
    assert all(c["ok"] for c in ok)
    bad = ex.loudness_checks(m, {"integrated_lufs": -14.3, "true_peak_dbtp": -0.5}, -1.0, True)
    assert [c["ok"] for c in bad] == [False, False]
    reenc = ex.loudness_checks(m, {"integrated_lufs": -14.3, "true_peak_dbtp": -1.0}, -1.0,
                               False)
    assert all(c["ok"] for c in reenc)  # ±0.5 LU after a re-encode
    assert ex.loudness_checks(None, None, -1.0, True) == []


def _rep(dur, size, lufs, warn=(), sha="abc", variant=None):
    checks = [{"name": w, "ok": False, "warning": True} for w in warn]
    return {"variant_name": variant, "created_at": "2026-12-14T10:00:00",
            "report": {"duration_ms": dur, "encoder": "libx264", "composition_sha1": sha,
                       "timings_s": {"base": 10.0, "overlay": 20.0},
                       "validation": {"size_bytes": size, "checks": checks,
                                      "loudness": {"integrated_lufs": lufs,
                                                   "true_peak_dbtp": -1.2}}}}


def test_compare_states_facts_side_by_side():
    rows = {r["what"]: r for r in ex.compare(
        _rep(18000, 9_000_000, -14.0), _rep(21500, 12_000_000, -15.0, ("hud",), "def",
                                            "Teaser first"))}
    assert rows["variant"]["b"] == "Teaser first" and rows["variant"]["a"] == "as edited"
    assert rows["length"]["note"] == "+3.50 s"
    assert rows["average bitrate"]["a"] == "4000 kbit/s"
    assert rows["loudness"]["note"] == "differs by ≥ 0.5 LU"
    assert rows["warnings"]["b"] == "hud" and rows["warnings"]["a"] == "none"
    assert rows["edit"]["note"] == "different edits" and rows["render time"]["a"] == "30 s"


# ---------- through the API + worker ----------


def _master(path: Path, fps: int = 60, ms: int = 1500) -> None:
    from studio.media.ffmpeg import run_ffmpeg

    run_ffmpeg(["-y", "-f", "lavfi", "-i", f"testsrc2=s=1080x1920:r={fps}:d={ms / 1000}",
                "-f", "lavfi", "-i", f"sine=frequency=440:d={ms / 1000}",
                "-af", "volume=-6dB", "-c:v", "libx264", "-preset", "ultrafast",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-shortest",
                "-movflags", "+faststart", path])


@pytest.mark.ffmpeg
def test_export_copy_and_reencode_with_cover_history_and_delete(storage):
    from fastapi.testclient import TestClient

    from studio import services
    from studio.api.main import create_app
    from studio.db.models import Render
    from studio.db.session import session_scope
    from studio.media.audio_mix import measure_loudness
    from studio.worker.runner import run_once

    with session_scope() as s:
        p = services.create_project(s, "Night games")
        out = storage / "projects" / p.id / "renders" / "r1.mp4"
        out.parent.mkdir(parents=True)
        _master(out)
        ln = measure_loudness(out)
        reps = []
        for i in range(2):
            r = Render(project_id=p.id, status="succeeded", output_path=services.storage_rel(out),
                       variant_name="Teaser first" if i else None,
                       report={"duration_ms": 1500, "encoder": "libx264",
                               "composition_sha1": "x", "credits": [{"name": "horn"}],
                               "validation": {"fps": 60.0, "duration_ms": 1500,
                                              "size_bytes": out.stat().st_size,
                                              "loudness": ln, "checks": []}})
            s.add(r)
            reps.append(r)
        s.commit()
        pid, rid, rid2 = p.id, reps[0].id, reps[1].id

    with TestClient(create_app()) as cl:
        assert [x["id"] for x in cl.get("/api/export/presets").json()][0] == "youtube"
        assert cl.post(f"/api/renders/{rid}/exports",
                       json={"preset": "youtube", "cover_ms": 9000}).status_code == 422
        e1 = cl.post(f"/api/renders/{rid}/exports", json={"preset": "youtube"}).json()
        e2 = cl.post(f"/api/renders/{rid2}/exports",
                     json={"preset": "preview_540", "cover_ms": 700}).json()
        while run_once("w") is not None:
            pass
        hist = {x["id"]: x for x in cl.get(f"/api/projects/{pid}/exports").json()}
        a, b = hist[e1["id"]], hist[e2["id"]]
        assert a["status"] == "succeeded", a["report"]
        assert b["status"] == "succeeded", b["report"]

        # organised folder, sidecar, copy is bit-exact
        pa = Path(a["path"])
        assert pa.parent == storage / "exports" / "night-games"
        assert pa.name.endswith("_night-games_youtube.mp4")
        assert pa.read_bytes() != b"" and a["report"]["audio"] == "copied"
        side = json.loads(pa.with_suffix(".json").read_text())
        assert side["credits"] == [{"name": "horn"}] and side["ok"]
        checks = {c["name"]: c for c in a["report"]["checks"]}
        assert checks["loudness_as_master"]["ok"] and checks["dimensions"]["ok"]

        # re-encode: 540×960 at 30 fps, audio re-encoded, same loudness, cover written
        pb = Path(b["path"])
        assert "_teaser-first_preview_540" in pb.name
        cb = {c["name"]: c for c in b["report"]["checks"]}
        assert cb["dimensions"]["actual"] == "540x960" and cb["fps"]["ok"]
        assert b["report"]["audio"] == "re-encoded" and cb["loudness_as_master"]["ok"]
        assert b["cover_url"] and pb.with_suffix(".cover.jpg").is_file()
        assert cl.get(b["cover_url"]).status_code == 200
        assert cl.get(a["file_url"]).status_code == 200

        # comparing two renders of the project
        rows = cl.get(f"/api/projects/{pid}/renders/compare",
                      params={"a": rid, "b": rid2}).json()["rows"]
        assert rows[0]["b"] == "Teaser first"

        # forgetting keeps the file unless asked; deleting removes the file + sidecars
        assert cl.delete(f"/api/exports/{e1['id']}").status_code == 204
        assert pa.is_file()
        assert cl.delete(f"/api/exports/{e2['id']}", params={"delete_file": True}
                         ).status_code == 204
        assert not pb.exists() and not pb.with_suffix(".cover.jpg").exists()
        assert not pb.with_suffix(".json").exists()
        assert cl.get(f"/api/projects/{pid}/exports").json() == []

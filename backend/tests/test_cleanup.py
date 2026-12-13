"""Recording cleanup: geometry (pinned for the TS mirror), still-band detection, render + scan."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from studio.media import cleanup as cu
from studio.schema.layout import SourceCleanup

CASES = Path(__file__).parents[2] / "packages/composition/src/cleanup.cases.json"

GEOM_INPUTS = [
    (848, 478, {}),
    (848, 478, {"cut_band": {"y0": 0.7547, "y1": 0.8498}}),
    (1280, 720, {"cut_band": {"y0": 0.7547, "y1": 0.8498}, "trim": {"left": 0.05}}),
    (1920, 1080, {"trim": {"top": 0.1, "bottom": 0.1}}),
    (1920, 1080, {"trim": {"top": 0.1}, "cut_band": {"y0": 0.05, "y1": 0.2}}),  # band half-trimmed
    (1920, 1080, {"cut_band": {"y0": 0.9, "y1": 1.0}}),  # band at the edge
    (1919, 1081, {"trim": {"left": 0.0333, "right": 0.0333}}),  # odd sizes
]


def _geom_cases():
    out = []
    for w, h, cl in GEOM_INPUTS:
        g = cu.cleanup_geom(w, h, SourceCleanup.model_validate(cl))
        out.append({"src": [w, h], "cleanup": SourceCleanup.model_validate(cl).model_dump(),
                    "x": g.x, "w": g.w, "parts": [list(p) for p in g.parts], "h": g.h})
    return out


def test_geometry_cases_match_the_ts_mirror():
    """cleanup.cases.json pins cleanup_geom() for layout.ts::cleanupGeom (node --test reads it).
    STUDIO_UPDATE_GOLDENS=1 rewrites it."""
    cases = _geom_cases()
    if os.environ.get("STUDIO_UPDATE_GOLDENS"):
        CASES.write_text(json.dumps(cases, indent=1) + "\n")
    assert json.loads(CASES.read_text()) == cases


def test_geometry():
    g = cu.cleanup_geom(848, 478, SourceCleanup.model_validate(
        {"cut_band": {"y0": 0.7547, "y1": 0.8498}}))
    assert g.x == 0 and g.w == 848
    assert g.parts == ((0, 360), (406, 72)) and g.h == 432  # 46 rows cut out
    assert all(v % 2 == 0 for p in g.parts for v in p)
    with pytest.raises(ValueError):
        cu.cleanup_geom(101, 100, SourceCleanup.model_validate(
            {"trim": {"left": 0.4, "right": 0.4}}))  # 20 of 101 columns left
    with pytest.raises(ValueError):
        cu.cleanup_geom(100, 100, SourceCleanup.model_validate(
            {"trim": {"top": 0.4, "bottom": 0.4}, "cut_band": {"y0": 0.35, "y1": 0.65}}))


def test_chain():
    none, w, h = cu.cleanup_chain("[0:0]", "[c]", 848, 478, SourceCleanup())
    assert none is None and (w, h) == (848, 478)
    one, w, h = cu.cleanup_chain("[0:0]", "[c]", 1920, 1080, SourceCleanup.model_validate(
        {"trim": {"top": 0.1, "bottom": 0.1}}))
    assert one == "[0:0]crop=1920:864:0:108[c]" and (w, h) == (1920, 864)
    two, w, h = cu.cleanup_chain("[0:0]", "[c]", 848, 478, SourceCleanup.model_validate(
        {"cut_band": {"y0": 0.7547, "y1": 0.8498}}), tag="t")
    assert two == ("[0:0]split=2[ts0][ts1];[ts0]crop=848:360:0:0[tp0];"
                   "[ts1]crop=848:72:0:406[tp1];[tp0][tp1]vstack=inputs=2[c]")
    assert (w, h) == (848, 432)


def _frames(n=24, h=240, w=424, seed=1):
    """Moving noise 'gameplay' (uint8 grey)."""
    rng = np.random.default_rng(seed)
    return rng.integers(60, 200, size=(n, h, w), dtype=np.uint8)


def test_detects_a_dark_still_bar_and_black_borders_but_not_a_bright_still_hud():
    f = _frames()
    f[:, 185:203, :] = 40  # dark, still bar between gameplay and HUD (77–85 %)
    f[:, 0:12, :] = 0  # black letterbox on top
    f[:, :, 400:] = 0  # black pillarbox on the right
    f[:, 215:235, :] = 230  # bright still HUD strip near the bottom: must be kept
    s = cu.suggest(f)
    assert s["cut_band"] is not None
    band = s["cut_band"]
    assert abs(band["y0"] - 185 / 240) < 0.02 and abs(band["y1"] - 203 / 240) < 0.02
    assert s["cut_band"]["y0"] < 185 / 240  # safety margin above (playhead knob)
    assert s["trim"]["top"] == pytest.approx(13 / 240, abs=0.01)
    assert s["trim"]["right"] == pytest.approx(1 - 399 / 424, abs=0.01)
    assert s["trim"]["bottom"] == 0  # the bright HUD strip isn't a border
    kinds = {x["kind"] for x in s["found"]}
    assert kinds >= {"band", "border"}


def test_still_bar_hidden_in_a_few_frames_is_still_found():
    f = _frames()
    f[:18, 185:203, :] = 40  # visible in 18 of 24 frames (UI hidden for a moment)
    assert cu.suggest(f)["cut_band"] is not None


def test_no_motion_means_no_guess():
    f = np.full((24, 240, 424), 100, np.uint8)
    f[:, 185:203, :] = 40
    s = cu.suggest(f)
    assert s["cut_band"] is None and s["motion"] < 2


def test_replay_bar_text():
    assert cu.looks_like_replay_bar(["9 / 18", "1.0x"])
    assert cu.looks_like_replay_bar(["00:14:29 / 00:29:07", "12/24"])
    assert not cu.looks_like_replay_bar(["DEFENDERS WON"])


# ---------- ffmpeg: render + scan job ----------

def _clip_with_bar(out: Path, w=640, h=360, dur=4):
    """Moving grey noise ('gameplay') + a still red bar at 77–85 % (like VALORANT's replay bar)."""
    y0, bh = int(0.77 * h), int(0.08 * h)
    subprocess.run([
        "ffmpeg", "-v", "error", "-y",
        "-f", "lavfi", "-i", f"color=c=0x808080:s={w}x{h}:r=30:d={dur}",
        "-f", "lavfi", "-i", f"sine=f=440:d={dur}",
        "-vf", f"noise=alls=60:allf=t,drawbox=x=0:y={y0}:w=iw:h={bh}:color=red@1:t=fill",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(out)], check=True)
    return y0 / h, (y0 + bh) / h


def _red_pixels(path: Path, w=640, h=360) -> int:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1",
                          "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(int)
    return int(((a[..., 0] > 200) & (a[..., 1] < 60) & (a[..., 2] < 60)).sum())


@pytest.mark.ffmpeg
def test_cut_band_removes_the_bar_from_the_base_video(tmp_path):
    from studio.media.layout_ffmpeg import base_video_args
    from studio.schema.layout import Layout

    src = tmp_path / "bar.mp4"
    y0, y1 = _clip_with_bar(src)
    L = Layout.model_validate({"type": "blurred_fill"})  # whole frame visible
    outs = {}
    for name, cl in (("raw", None),
                     ("clean", SourceCleanup.model_validate(
                         {"cut_band": {"y0": y0 - 0.01, "y1": y1 + 0.01}}))):
        out = tmp_path / f"{name}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, base_video_args(
            src, out, video_index=0, src_w=640, src_h=360, layout=L, fps=30, seek_ms=0,
            duration_ms=1000, encoder="libx264", cleanup=cl))], check=True)
        outs[name] = _red_pixels(out, 270, 480)
    assert outs["raw"] > 2000  # the bar shows without cleanup
    assert outs["clean"] < 50  # and is gone with it


@pytest.fixture
def client(storage, tmp_path, monkeypatch):
    clips = tmp_path / "clips"
    clips.mkdir()
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(clips))
    from studio.config import get_settings

    get_settings.cache_clear()
    from studio.api.main import create_app

    with TestClient(create_app()) as c:
        c.clips = clips
        yield c


@pytest.mark.ffmpeg
def test_scan_job_suggests_cutting_the_bar(client, tmp_path):
    from studio.worker.runner import run_once

    src = client.clips / "replay.mp4"
    y0, y1 = _clip_with_bar(src, dur=6)
    pid = client.post("/api/projects", json={"title": "scan"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    while run_once("w") is not None:
        pass
    j = client.post(f"/api/media/{m['id']}/cleanup-scan", json={}).json()
    while run_once("w") is not None:
        pass
    job = client.get(f"/api/jobs/{j['id']}").json()
    assert job["status"] == "succeeded", job["error"]
    band = job["result"]["cut_band"]
    assert band and band["y0"] <= y0 + 0.01 and band["y1"] >= y1 - 0.01
    assert band["y1"] - band["y0"] < 0.15
    assert job["result"]["trim"] == {"left": 0, "top": 0, "right": 0, "bottom": 0}
    # applying it is just a composition edit, validated like any other
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000}).json()
    c["sources"][0]["cleanup"]["cut_band"] = band
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200
    assert shutil.which("ffmpeg")


def test_band_must_be_a_sensible_strip():
    from pydantic import ValidationError

    from studio.schema.layout import Band

    assert Band(y0=0.77, y1=0.85).y1 == 0.85
    for y0, y1 in ((0.8, 0.8), (0.85, 0.77), (0.1, 0.9)):
        with pytest.raises(ValidationError):
            Band(y0=y0, y1=y1)

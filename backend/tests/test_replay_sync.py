"""Replay-clock POV sync (D-038): parsing, tick finding, the fit, and the job end to end."""

import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from studio import replay_sync as rs
from studio.ocr import OcrBox


def test_parse_clock():
    assert rs.parse_clock("00:14:29 / 00:29:07") == 14 * 60 + 29
    assert rs.parse_clock("00:14:3100:29:07") == 14 * 60 + 31  # OCR dropped the "/"
    assert rs.parse_clock("0.14.30") == 14 * 60 + 30
    assert rs.parse_clock("：14：25/00:2:07") is None  # hours lost: not a clock
    assert rs.parse_clock("1:02:03") == 3723
    assert rs.parse_clock("00:61:00") is None
    assert rs.parse_clock("9/18") is None
    assert rs.fmt_clock(3723) == "01:02:03"


def test_find_clock_prefers_current_slash_total():
    boxes = [OcrBox("ClientFPS:169", 0.8, 10, 10, 200, 30),
             OcrBox("00:14:26/00:29:07", 0.9, 470, 760, 640, 790),
             OcrBox("9/18", 0.99, 800, 760, 840, 790)]
    region, v = rs.find_clock(boxes, 1696, 956)
    assert v == 866
    assert 0.27 < region.x < 0.28 and 0.78 < region.y < 0.8
    assert rs.find_clock([OcrBox("Team:", 0.9, 0, 0, 5, 5)], 100, 100) is None


def _clock_frames(n=300, fps=30, first_tick=7, spike=None, seed=0):
    """Grey 14x80 crops: noise everywhere, a 'digit' block that changes on every tick."""
    rng = np.random.default_rng(seed)
    f = rng.integers(40, 46, size=(n, 14, 80)).astype(np.uint8)
    value = 0
    for i in range(n):
        if i >= first_tick and (i - first_tick) % fps == 0:
            value += 1
        f[i, 3:11, 50:56] = 60 + 40 * (value % 3)
    if spike is not None:
        f[spike, :, :] = 200  # a mouse pass: one big change, off the beat
    return f


def test_find_ticks_every_second_to_the_frame():
    f = _clock_frames(spike=100)
    assert rs.find_ticks(f, 30) == list(range(7, 300, 30))


def test_find_ticks_with_a_dropped_change():
    f = _clock_frames()
    f[127:157, 3:11, 50:56] = f[126, 3:11, 50:56]  # the tick at 127 didn't show (bar hidden)
    ticks = rs.find_ticks(f, 30)
    assert 127 not in ticks and set(ticks) == set(range(7, 300, 30)) - {127}


def test_fit_clock_majority_beats_a_ghost_misread():
    fm = 1000 / 30
    ticks = [567 + 1000 * k for k in range(13)]  # clock turns to the next second here
    true_first = 865  # 00:14:25 at 567 ms
    readings = [(t + 750, true_first + k) for k, t in enumerate(ticks) if k % 3 == 0]
    readings[0] = (readings[0][0], readings[0][1] + 1)  # compression ghost: "25" read as "26"
    fit = rs.fit_clock(ticks, readings, fm)
    assert fit.second == true_first and fit.votes == 4 and fit.readings == 5
    assert fit.c_ms == pytest.approx(865_000 - 567)
    assert fit.agree == 13 and fit.sure
    assert any("readings disagree" in n for n in fit.notes)


def test_fit_clock_flags_slow_replays_and_scrubs():
    fm = 1000 / 30
    slow = [100 + 2000 * k for k in range(6)]  # 0.5x: a tick every 2 s
    fit = rs.fit_clock(slow, [(t + 750, 500 + k) for k, t in enumerate(slow)], fm)
    assert not fit.sure and any("0.50x" in n for n in fit.notes)
    scrub = [100 + 1000 * k for k in range(6)] + [6400 + 1000 * k for k in range(4)]
    fit = rs.fit_clock(scrub, [(t + 750, 10 + k) for k, t in enumerate(scrub[:6])], fm)
    assert fit.agree == 6 and not fit.sure and any("ticks disagree" in n for n in fit.notes)
    with pytest.raises(ValueError, match="tick"):
        rs.fit_clock([100], [(850, 3)], fm)


def test_offset_sign():
    a = rs.ClockFit(864_433.3, [], 10, 33.3, 1.0, 865, 5, 5)
    b = rs.ClockFit(864_766.7, [], 10, 33.3, 1.0, 865, 5, 5)
    # their clock is ahead, so a given match moment comes earlier in their file
    assert rs.offset_from_fits(a, b) == -333


def test_reading_times_are_late_in_the_second():
    assert rs.reading_times([100, 1100, 2100, 3100, 4100]) == [850, 1850, 2850, 3850, 4850]
    assert rs.reading_times([]) == []


# ---------- end to end: synthetic replay recordings + the real OCR engine ----------


def _replay_clip(out: Path, tmp: Path, first_second: int, phase_ms: int, dur_s: int = 8):
    """Moving noise + a replay bar whose clock shows first_second + floor((t + phase) / 1 s)."""
    from PIL import Image, ImageDraw, ImageFont

    w, bar_h = 640, 40
    font = ImageFont.load_default(size=22)
    lines = []
    for k in range(dur_s + 2):
        img = Image.new("RGB", (w, bar_h), (18, 20, 24))
        text = f"{rs.fmt_clock(first_second + k)} / 00:29:07"
        ImageDraw.Draw(img).text((150, 8), text, fill=(200, 200, 200), font=font)
        ImageDraw.Draw(img).text((420, 8), "9 / 18    1.0x", fill=(200, 200, 200), font=font)
        png = tmp / f"{out.stem}_{k}.png"
        img.save(png)
        lines += [f"file '{png}'", f"duration {(1000 - phase_ms) / 1000 if k == 0 else 1}"]
    lines.append(f"file '{png}'")
    lst = tmp / f"{out.stem}.txt"
    lst.write_text("\n".join(lines) + "\n")
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
        "-f", "lavfi", "-i", f"color=c=0x707070:s={w}x360:r=30:d={dur_s}",
        "-f", "lavfi", "-i", f"sine=f=330:d={dur_s}",
        "-filter_complex",
        "[1]noise=alls=50:allf=t[bg];[0]fps=30,format=yuv420p[bar];"
        "[bg][bar]overlay=0:280:eof_action=repeat[v]",
        "-map", "[v]", "-map", "2:a", "-t", str(dur_s), "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)], check=True)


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


def _run_all():
    from studio.worker.runner import run_once

    while run_once("w") is not None:
        pass


@pytest.mark.ffmpeg
def test_replay_clock_job_syncs_two_povs(client, tmp_path):
    pytest.importorskip("rapidocr_onnxruntime")
    from studio import ocr

    ocr.set_engine(None)
    mine, theirs = client.clips / "mine.mp4", client.clips / "theirs.mp4"
    # mine: 00:14:24 until 0.6 s, then a tick every second -> match = t + 864.4 s
    _replay_clip(mine, tmp_path, 864, 400)
    # theirs: 00:14:22 until 0.25 s -> match = t + 862.75 s; the same moment is ~1.65 s later
    _replay_clip(theirs, tmp_path, 862, 750)

    pid = client.post("/api/projects", json={"title": "clock"}).json()["id"]
    m1 = client.post(f"/api/projects/{pid}/media/local", json={"path": str(mine)}).json()
    m2 = client.post(f"/api/projects/{pid}/media/local", json={"path": str(theirs)}).json()
    _run_all()
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m1["id"], "in_ms": 0, "out_ms": 6000}).json()
    other = {**c["sources"][0], "id": "pov_theirs", "media_id": m2["id"], "sync_offset_ms": 0}
    c["sources"].append(other)
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200

    bad = client.post(f"/api/projects/{pid}/sync-suggest",
                      json={"track_id": "x", "method": "replay_clock"})
    assert bad.status_code == 422
    j = client.post(f"/api/projects/{pid}/sync-suggest",
                    json={"source_id": "pov_theirs", "method": "replay_clock"}).json()
    _run_all()
    job = client.get(f"/api/jobs/{j['id']}").json()
    assert job["status"] == "succeeded", job["error"]
    r = job["result"]
    # exact: frame 18 (0.6 s) vs frame 8 (0.267 s) -> 864400 - 862733 = 1667 ms
    assert abs(r["offset_ms"] - 1667) <= 34, r
    assert r["sure"] and r["confidence"] >= 1.5 and r["method"] == "replay_clock"
    assert r["source_id"] == "pov_theirs" and "00:14:24" in r["evidence"]
    from studio.config import get_settings

    work = get_settings().project_dir(pid) / "work"
    assert not list(work.glob("clock-*"))  # temp frames cleaned up

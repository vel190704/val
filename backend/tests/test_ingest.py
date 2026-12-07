import json
import shutil
import subprocess
from pathlib import Path

import pytest

from studio.media.normalize import ExtractWindow, extract_args, extract_window
from studio.media.probe import probe
from studio.storage import InsufficientDiskSpace, ensure_free_space


def test_extract_window_pads_and_clamps():
    assert extract_window(12000, 33000, 60000, 2000) == ExtractWindow(10000, 35000)
    assert extract_window(500, 3000, 3500, 2000) == ExtractWindow(0, 3500)
    w = ExtractWindow(10000, 35000)
    assert w.duration_ms == 25000 and w.contains(12000, 33000) and not w.contains(9000, 33000)
    assert w.to_extract_ms(12000) == 2000


@pytest.mark.parametrize("bad", [(-1, 10), (10, 10), (20, 10), (70000, 80000)])
def test_extract_window_rejects_bad_ranges(bad):
    with pytest.raises(ValueError):
        extract_window(*bad, 60000, 2000)


def test_free_space_guard(tmp_path):
    free = shutil.disk_usage(tmp_path).free
    assert ensure_free_space(tmp_path, 0, min_free=0) == free
    with pytest.raises(InsufficientDiskSpace, match="Not enough disk space"):
        ensure_free_space(tmp_path, needed_bytes=free, min_free=1)
    # non-existent dir resolves to nearest existing parent
    ensure_free_space(tmp_path / "a" / "b", 0, min_free=0)


@pytest.mark.ffmpeg
def test_extract_args_keep_all_audio(fixture_path):
    src = fixture_path("cfr_720p30_2a.mkv")
    args = [str(a) for a in extract_args(src, Path("o.mkv"), probe(src),
                                          ExtractWindow(1000, 3000), "libx264")]
    assert args[:2] == ["-ss", "1.000"] and args[args.index("-t") + 1] == "2.000"
    assert [args[i + 1] for i, a in enumerate(args) if a == "-map"] == ["0:0", "0:1", "0:2"]
    assert "pcm_s16le" in args and args[args.index("-r") + 1] == "30"


def _streams(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,width,height,r_frame_rate:format=duration",
         "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_ingest_obs_mkv(storage, fixture_path):
    from studio.media.ingest import ingest_file

    stages = []
    res = ingest_file(fixture_path("cfr_720p30_2a.mkv"), "p1", mode="copy",
                      on_progress=lambda f, s: stages.append(s))
    src, proxy, sheet = Path(res.source_path), Path(res.proxy_path), Path(res.contact_sheet_path)
    assert src.parent == storage / "projects" / "p1" / "source"
    assert src.name == f"{res.asset_id}.mkv"
    assert [a.title for a in res.probe.audio] == ["game", "voice_chat"]
    assert "copy" in stages and stages[-1] == "done"
    assert res.source_mode == "copy" and res.source.path == str(src)

    info = _streams(proxy)
    v = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    a = [s for s in info["streams"] if s["codec_type"] == "audio"]
    assert (v["codec_name"], v["width"], v["height"]) == ("h264", 960, 540)
    assert len(a) == 2 and all(s["codec_name"] == "aac" for s in a)
    assert proxy.read_bytes()[4:8] == b"ftyp"
    assert b"moov" in proxy.read_bytes()[:4096], "faststart: moov atom must be near the start"
    assert sheet.stat().st_size > 1000 and sheet.read_bytes()[:2] == b"\xff\xd8"


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_extract_vfr_becomes_cfr(storage, fixture_path):
    from studio.media.ingest import extract_range

    src = fixture_path("vfr_720p_2a.mkv")
    res = extract_range(src, "p1", "asset1", in_ms=1500, out_ms=2500)
    assert res.start_ms == 0  # 1500 - 2000 pad clamps to 0
    out = probe(res.path)
    assert out.video.is_vfr is False and out.video.cfr_fps == 60
    assert len(out.audio) == 2 and all(a.codec == "pcm_s16le" for a in out.audio)
    # the window end may round up to a whole frame (fixture is 4021 ms; 60 fps frame = 16.7 ms)
    assert abs(out.duration_ms - (res.end_ms - res.start_ms)) <= 17
    assert _start_time(res.path) == 0.0


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_extract_window_offsets(storage, fixture_path):
    from studio.media.ingest import extract_range

    res = extract_range(fixture_path("cfr_1080p60_2a.mp4"), "p1", "a2", in_ms=2500, out_ms=3000)
    assert (res.start_ms, res.end_ms) == (500, 4000)
    assert Path(res.path).name == "a2.500-4000.mkv"
    assert abs(probe(res.path).duration_ms - 3500) <= 17
    assert _start_time(res.path) == 0.0, "extract t=0 must equal window.start_ms"


def _start_time(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=start_time", "-of", "csv=p=0",
         str(path)], capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def test_thumb_times_are_slice_centres():
    from studio.media.contact_sheet import thumb_times_ms

    assert thumb_times_ms(16000, 16) == [500 + 1000 * i for i in range(16)]
    assert thumb_times_ms(4000, 4) == [500, 1500, 2500, 3500]

import pytest

from studio.media.probe import detect_vfr, parse_rate, probe, snap_fps


@pytest.mark.parametrize(
    "rate,expected",
    [("30/1", 30.0), ("30000/1001", 29.97), ("0/0", 0.0), (None, 0.0), ("bad", 0.0)],
)
def test_parse_rate(rate, expected):
    assert parse_rate(rate) == pytest.approx(expected, abs=1e-3)


def test_snap_fps():
    assert snap_fps(59.9401) == 59.94
    assert snap_fps(30.2) == 30
    assert snap_fps(37.0) == 37.0
    assert snap_fps(0) == 0.0


def test_detect_vfr_cfr_with_ms_rounding():
    # MKV 60 fps: timestamps rounded to whole ms -> 16/17 ms gaps; must stay CFR
    pts = [round(i / 60, 3) for i in range(600)]
    is_vfr, reason, measured = detect_vfr(pts, 60)
    assert not is_vfr and reason is None
    assert measured == pytest.approx(60, rel=0.05)


def test_detect_vfr_tolerates_a_few_drops():
    pts = [i / 30 for i in range(300) if i not in (100, 200)]
    assert detect_vfr(pts, 30)[0] is False


def test_detect_vfr_mixed_rates():
    pts = [i / 30 for i in range(60)] + [2 + i / 60 for i in range(120)]
    is_vfr, reason, _ = detect_vfr(pts, 60)
    assert is_vfr and "deviate" in reason


def test_detect_vfr_unordered_input():
    pts = [i / 30 for i in range(90)]
    assert detect_vfr(list(reversed(pts)), 30)[0] is False


@pytest.mark.ffmpeg
@pytest.mark.parametrize(
    "name,w,h,fps,vfr",
    [
        ("cfr_720p30_2a.mkv", 1280, 720, 30, False),
        ("cfr_1080p60_2a.mp4", 1920, 1080, 60, False),
        ("vfr_720p_2a.mkv", 1280, 720, 60, True),
    ],
)
def test_probe_fixtures(fixture_path, name, w, h, fps, vfr):
    r = probe(fixture_path(name))
    assert r.video is not None
    assert (r.video.width, r.video.height) == (w, h)
    assert r.video.cfr_fps == fps
    assert r.video.is_vfr is vfr
    assert 3900 <= r.duration_ms <= 4100
    assert [a.audio_index for a in r.audio] == [0, 1]
    assert [a.index for a in r.audio] == [1, 2]
    assert all(a.sample_rate == 48000 for a in r.audio)


@pytest.mark.ffmpeg
def test_probe_keeps_obs_track_titles(fixture_path):
    r = probe(fixture_path("cfr_720p30_2a.mkv"))
    assert [a.title for a in r.audio] == ["game", "voice_chat"]

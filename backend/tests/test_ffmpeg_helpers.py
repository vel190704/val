import pytest

from studio.media.encoder import detect_h264_encoder, h264_args
from studio.media.ffmpeg import FFmpegError, parse_progress_line, run_ffmpeg


def test_parse_progress_line():
    assert parse_progress_line("out_time_us=2000000", 4000) == 0.5
    assert parse_progress_line("out_time_us=9000000", 4000) == 1.0
    assert parse_progress_line("out_time_us=N/A", 4000) is None
    assert parse_progress_line("frame=12", 4000) is None
    assert parse_progress_line("out_time_us=1", None) is None


def test_h264_args():
    nv = h264_args("h264_nvenc", 19)
    assert nv[:2] == ["-c:v", "h264_nvenc"] and "-cq" in nv and "19" in nv
    x = h264_args("libx264", 23, "fast")
    assert x[:2] == ["-c:v", "libx264"] and x[x.index("-crf") + 1] == "23"
    assert "veryfast" in x


def test_force_encoder(monkeypatch):
    detect_h264_encoder.cache_clear()
    monkeypatch.setenv("STUDIO_FORCE_ENCODER", "libx264")
    assert detect_h264_encoder() == "libx264"
    detect_h264_encoder.cache_clear()


@pytest.mark.ffmpeg
def test_run_ffmpeg_surfaces_stderr(tmp_path):
    with pytest.raises(FFmpegError) as ei:
        run_ffmpeg(["-i", tmp_path / "nope.mkv", "-f", "null", "-"])
    assert "nope.mkv" in str(ei.value)
    assert ei.value.argv[0] == "ffmpeg"


@pytest.mark.ffmpeg
def test_run_ffmpeg_reports_progress(tmp_path):
    seen = []
    run_ffmpeg(
        ["-f", "lavfi", "-i", "testsrc2=size=64x64:rate=10:duration=1", tmp_path / "o.mkv"],
        duration_ms=1000,
        on_progress=seen.append,
    )
    assert seen and seen[-1] == 1.0
    assert (tmp_path / "o.mkv").stat().st_size > 0

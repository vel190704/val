"""D-069A: NVENC failing *at encode time* (sessions held by OBS / Discord / a game, VRAM full,
driver gone) falls back to libx264 for that step and the render report says why. The physical
GPU case can't be produced here: these tests use real ffmpeg messages and, on a machine without
NVENC, a real failed NVENC encode. GPU behaviour itself is D-069B's manual checklist."""

import pytest

from studio.media.encoder import nvenc_failure, run_encode
from studio.media.ffmpeg import FFmpegError


@pytest.mark.parametrize("line,nvenc", [
    ("[h264_nvenc @ 0x5] Cannot load libcuda.so.1", True),  # no driver (this container)
    ("[h264_nvenc @ 0x5] OpenEncodeSessionEx failed: out of memory (10): (no details)", True),
    ("[h264_nvenc @ 0x5] OpenEncodeSessionEx failed: incompatible client key (21)", True),
    ("[h264_nvenc @ 0x5] No capable devices found", True),
    ("[vost#0:0/h264_nvenc @ 0x5] Error while opening encoder - maybe incorrect parameters", True),
    ("[h264_nvenc @ 0x5] CUDA_ERROR_OUT_OF_MEMORY", True),
    ("[matroska,webm @ 0x5] Invalid data found when processing input", False),
    ("/clips/nvenc test.mkv: No such file or directory", False),
    ("Error opening input file /clips/x.mkv.", False),
])
def test_what_counts_as_nvenc_failing(line, nvenc):
    assert (nvenc_failure(f"some line\n{line}\nlast") is not None) is nvenc


def test_only_an_nvenc_failure_is_retried_and_never_a_cancel(monkeypatch):
    import studio.media.ffmpeg as ff

    calls = []

    def fake(args, **kw):
        calls.append(args[0])
        if args[0] == "h264_nvenc":
            raise FFmpegError(["ffmpeg"], 1, "[h264_nvenc @ 0x1] OpenEncodeSessionEx failed: "
                                             "out of memory (10)")
    monkeypatch.setattr(ff, "run_ffmpeg", fake)
    assert run_encode(lambda e: [e], "h264_nvenc") == (
        "libx264", "[h264_nvenc @ 0x1] OpenEncodeSessionEx failed: out of memory (10)")
    assert calls == ["h264_nvenc", "libx264"]

    def bad_input(args, **kw):
        calls.append(args[0])
        raise FFmpegError(["ffmpeg"], 1, "x.mkv: Invalid data found when processing input")
    calls.clear()
    monkeypatch.setattr(ff, "run_ffmpeg", bad_input)
    with pytest.raises(FFmpegError):
        run_encode(lambda e: [e], "h264_nvenc")
    assert calls == ["h264_nvenc"]  # the CPU wouldn't fix a broken input

    class Cancel(BaseException):
        pass

    def cancelled(args, **kw):
        calls.append(args[0])
        raise Cancel()
    calls.clear()
    monkeypatch.setattr(ff, "run_ffmpeg", cancelled)
    with pytest.raises(Cancel):
        run_encode(lambda e: [e], "h264_nvenc")
    assert calls == ["h264_nvenc"]
    with pytest.raises(Cancel):  # libx264 failing is never "retried" either
        run_encode(lambda e: [e], "libx264")


@pytest.mark.ffmpeg
def test_a_render_falls_back_and_reports_it_when_nvenc_cannot_run(storage, tmp_path,
                                                                    monkeypatch):
    from pathlib import Path

    from studio.media import encoder
    from studio.render import pipeline

    if encoder.nvenc_failure(_try_nvenc()) is None:
        pytest.skip("NVENC works on this machine: the fallback can't be provoked here")
    monkeypatch.setattr(pipeline, "detect_h264_encoder", lambda: "h264_nvenc")
    monkeypatch.setattr(encoder, "detect_h264_encoder", lambda: "h264_nvenc")
    proj = Path(__file__).parent / "fixtures" / "project_m1.json"
    c = pipeline.load_composition(proj)
    rep = pipeline.render_composition(c, tmp_path / "r.mp4",
                                      pipeline.FileResolver(proj.parent, tmp_path),
                                      tmp_path / "render")
    assert rep.ok and rep.encoder == "libx264"
    assert "libcuda" in rep.encoder_fallback or "encoder" in rep.encoder_fallback
    assert rep.extract["encoder"] == "libx264"  # the extract fell back too


def _try_nvenc() -> str:
    import subprocess

    return subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-f",
                           "lavfi", "-i", "color=black:s=256x256:d=0.1", "-c:v", "h264_nvenc",
                           "-f", "null", "-"], capture_output=True, text=True).stderr

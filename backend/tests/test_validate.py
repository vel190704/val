import pytest

from studio.render.validate import validate_output


def test_missing_file_is_invalid(tmp_path):
    rep = validate_output(tmp_path / "nope.mp4", width=1080, height=1920, fps=30,
                          duration_ms=1000)
    assert not rep.ok and rep.checks[0].name == "exists"


@pytest.mark.ffmpeg
def test_wrong_output_fails_specific_checks(fixture_path):
    """A 1920x1080@60 file validated as a 1080x1920@30 Short must fail dims/fps/duration."""
    rep = validate_output(fixture_path("cfr_1080p60_2a.mp4"), width=1080, height=1920, fps=30,
                          duration_ms=10000, target_lufs=-14)
    by = {c.name: c for c in rep.checks}
    assert not rep.ok
    assert not by["dimensions"].ok and not by["fps"].ok and not by["duration"].ok
    assert by["has_audio"].ok and by["full_decode"].ok and by["codec"].ok
    assert not by["loudness"].ok  # sine test tone is nowhere near -14 LUFS


@pytest.mark.ffmpeg
def test_matching_file_passes_without_loudness(fixture_path):
    rep = validate_output(fixture_path("cfr_1080p60_2a.mp4"), width=1920, height=1080, fps=60,
                          duration_ms=4000, target_lufs=None)
    assert rep.ok, [c for c in rep.checks if not c.ok]
    assert {c.name for c in rep.checks} >= {"dimensions", "fps", "duration", "full_decode"}


@pytest.mark.ffmpeg
def test_silent_audio_is_a_warning_not_a_failure(tmp_path, fixture_path):
    """A render whose audio stream is pure silence (every track muted) must be flagged."""
    import subprocess

    silent = tmp_path / "silent.mp4"
    subprocess.run(["ffmpeg", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=black:s=320x240:r=30:d=1",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "1", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(silent)], check=True)
    rep = validate_output(silent, width=320, height=240, fps=30, duration_ms=1000,
                          target_lufs=None)
    by = {c.name: c for c in rep.checks}
    assert by["has_audio"].ok
    assert not by["audible"].ok and by["audible"].warning and by["audible"].actual == "silent"
    assert rep.ok  # a warning: shown to the creator, the render still succeeds

    loud = validate_output(fixture_path("cfr_1080p60_2a.mp4"), width=1920, height=1080, fps=60,
                           duration_ms=4000, target_lufs=None)
    assert {c.name: c for c in loud.checks}["audible"].ok

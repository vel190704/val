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

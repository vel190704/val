import numpy as np
import pytest

from studio.sync import best_lag, onset_envelope, suggest_offset


def _clicks(times_ms, total_ms, sr=8000):
    x = np.random.default_rng(0).normal(0, 0.002, total_ms * sr // 1000).astype(np.float32)
    for t in times_ms:
        i = t * sr // 1000
        x[i:i + 400] += np.hanning(400).astype(np.float32) * 0.8
    return x


def test_best_lag_finds_shift():
    events = [500, 1300, 2100, 2600, 4200, 5100, 7300]
    a = onset_envelope(_clicks(events, 9000))
    b = onset_envelope(_clicks([t + 1730 for t in events], 12000))
    lag, conf = best_lag(a, b, max_lag=500)
    assert lag == 173 and conf > 1.5


@pytest.mark.ffmpeg
def test_suggest_offset_between_files(tmp_path):
    from studio.media.ffmpeg import run_ffmpeg

    # same irregular click pattern; B starts 2.37 s earlier, so events are 2.37 s later in B
    expr = r"0.8*between(mod(t*7.13\,3.1)\,0\,0.05)*sin(2*PI*900*t)"
    run_ffmpeg(["-f", "lavfi", "-i", f"aevalsrc={expr}:s=8000:d=20", tmp_path / "a.wav"])
    run_ffmpeg(["-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono:d=2.37", "-f", "lavfi", "-i",
                f"aevalsrc={expr}:s=8000:d=20", "-filter_complex", "[0][1]concat=n=2:v=0:a=1",
                tmp_path / "b.wav"])
    sug = suggest_offset(tmp_path / "a.wav", 0, tmp_path / "b.wav", 0, tmp_path / "w",
                         a_start_ms=4000, a_dur_ms=8000, max_offset_ms=10_000)
    assert abs(sug.offset_ms - 2370) <= 20, sug

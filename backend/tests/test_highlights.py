"""M5 highlight signals: pure detectors on synthetic data + one generated clip end to end."""

import numpy as np
import pytest

from studio import highlights as hl


def test_levels_db_is_chunk_boundary_safe():
    x = (np.sin(np.arange(hl.SR) * 0.1) * 16000).astype("<i2").tobytes()  # 1 s
    whole = hl.levels_db([x])
    parts = hl.levels_db([x[:333], x[333:5001], x[5001:]])
    assert len(whole) == 10 and np.allclose(whole, parts)


def test_comms_spikes_needs_rise_duration_and_loudness():
    db = np.full(600, -50.0, dtype=np.float32)  # 60 s at 100 ms
    db[200:206] = -20  # 600 ms shout at 20 s: +30 dB
    db[400:402] = -20  # 200 ms click: too short
    sig = hl.comms_spikes(db)
    assert [s.t_ms for s in sig] == [20000]
    assert sig[0].kind == "comms_spike" and "30 dB" in sig[0].evidence
    quiet = np.full(600, -70.0, dtype=np.float32)
    quiet[200:210] = -45  # big rise but still below -40 dBFS
    assert hl.comms_spikes(quiet) == []


def test_frame_diffs_and_killfeed_events():
    size = hl.KF_W * hl.KF_H
    frames = [np.full(size, 20, np.uint8) for _ in range(40)]
    for f in frames[20:]:
        f[: size // 4] = 200  # a new line appears at frame 20 (5 s at 4 fps)
    raw = b"".join(f.tobytes() for f in frames)
    d = hl.frame_diffs([raw[:1000], raw[1000:]])
    assert len(d) == 40 and d[20] > 40 and d[21] == 0
    ev = hl.killfeed_events(d)
    assert [e.t_ms for e in ev] == [5000]
    assert "killfeed" in ev[0].evidence and "kill" not in ev[0].evidence.replace("killfeed", "")


def test_laughter_from_transcript():
    sig = hl.laughter([(1000, "bro what hahaha"), (2000, "rotate B"), (3000, "[laughter]"),
                       (4000, "LMAOOO no way"), (5000, "philosophy")])
    assert [s.t_ms for s in sig] == [1000, 3000, 4000]


def test_rank_moments_merges_and_rewards_agreement():
    S = hl.Signal
    ms = hl.rank_moments([S(30000, "killfeed", 1.2, "k"), S(31500, "comms_spike", 2.0, "c"),
                          S(90000, "comms_spike", 2.5, "c")], duration_ms=100_000)
    assert [m.t_ms for m in ms] == [31500, 90000]  # two kinds agreeing beat one strong spike
    assert ms[0].start_ms == 20000 and ms[0].end_ms == 36500
    assert ms[1].end_ms == 95000
    assert len(ms[0].signals) == 2


@pytest.mark.ffmpeg
def test_analyse_generated_clip(tmp_path):
    from studio.media.ffmpeg import run_ffmpeg

    src = tmp_path / "match.mkv"
    burst = r"if(between(t\,3\,3.8)\,0.6*sin(2*PI*300*t)\,0.005*sin(2*PI*200*t))"
    run_ffmpeg([
        "-f", "lavfi", "-i", "color=c=0x202020:s=640x360:r=30:d=8",
        "-f", "lavfi", "-i", "sine=frequency=100:sample_rate=48000:duration=8",
        "-f", "lavfi", "-i", f"aevalsrc={burst}:s=48000:d=8",
        "-filter_complex", "[0:v]drawbox=x=500:y=40:w=120:h=20:color=white:t=fill:"
                           "enable='gte(t,5)'[v]",
        "-map", "[v]", "-map", "1:a", "-map", "2:a", "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac", src])
    ms = hl.analyse(src, 8000, comms_streams=[2], transcript=[(6000, "hahaha")])
    kinds = {(s.kind, round(s.t_ms / 1000)) for m in ms for s in m.signals}
    assert ("comms_spike", 3) in kinds or ("comms_spike", 4) in kinds
    assert ("killfeed", 5) in kinds
    assert ("laughter", 6) in kinds
    assert all(0 <= m.start_ms < m.end_ms <= 8000 for m in ms)

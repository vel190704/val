import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # golden_util

COMP_DIR = Path(__file__).resolve().parents[2] / "packages" / "composition"
needs_remotion = pytest.mark.skipif(not (COMP_DIR / "node_modules").exists(),
                                    reason="pnpm install not run")


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.remotion
@needs_remotion
def test_headless_render_project_m1(storage, fixture_path, tmp_path):
    from studio.render.pipeline import FileResolver, load_composition, render_composition

    pj = fixture_path("project_m1.json")
    fixture_path("speech_720p30_3a.mkv")
    fixture_path("music_loop.m4a")
    c = load_composition(pj)
    out = tmp_path / "m1.mp4"
    stages = []
    rep = render_composition(c, out, FileResolver(pj.parent, tmp_path / "root"),
                             tmp_path / "work", on_progress=lambda f, s: stages.append((s, f)))
    assert rep.ok, [ch for ch in rep.validation.checks if not ch.ok]
    assert {ch.name for ch in rep.validation.checks} >= {
        "dimensions", "fps", "duration", "has_audio", "loudness", "true_peak", "full_decode"}
    assert [s for s, _ in stages][0] == "extract" and stages[-1][1] == pytest.approx(1.0)
    report = json.loads(out.with_suffix(".report.json").read_text())
    assert report["ok"] and report["validation"]["width"] == 1080
    # second render reuses the extract
    rep2 = render_composition(c, tmp_path / "m1b.mp4", FileResolver(pj.parent, tmp_path / "root"),
                              tmp_path / "work2")
    assert rep2.extract["encoder"] == "cached"


@pytest.mark.slow
@pytest.mark.remotion
@needs_remotion
@pytest.mark.parametrize("preset", ["gold_omen_clean", "purple_outline_bold"])
def test_caption_preset_golden(storage, tmp_path, preset):
    """Still of each caption preset over a flat grey background (no video) vs. golden."""
    from golden_util import assert_matches_golden

    from studio.media.ffmpeg import run_ffmpeg
    from studio.render.remotion_bridge import run_remotion
    from studio.schema import Composition

    c = Composition.model_validate({
        "project": {"id": "g"}, "sources": [{"id": "s", "path": "x.mkv"}],
        "clip": {"source_id": "s", "in_ms": 0, "out_ms": 2000},
        "captions": {"style_preset": preset, "segments": [{
            "id": "c1", "start_ms": 0, "end_ms": 2000, "text": "bro what are you doing",
            "words": [{"w": "bro", "s": 0, "e": 200, "emph": True},
                      {"w": "what", "s": 210, "e": 400}, {"w": "are", "s": 410, "e": 500},
                      {"w": "you", "s": 510, "e": 600}, {"w": "doing", "s": 610, "e": 900}]}]},
    })
    run_ffmpeg(["-f", "lavfi", "-i", "color=c=0x555555:s=1080x1920:r=30:d=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", tmp_path / "base.mp4"])
    still = tmp_path / "still.png"
    run_remotion({"composition": c.model_dump(mode="json"), "mode": "render",
                  "baseVideoSrc": "asset:base.mp4"}, still, tmp_path, still_frame=30)
    small = tmp_path / "small.png"
    run_ffmpeg(["-i", still, "-vf", "scale=270:480:flags=area", small])
    assert_matches_golden(small, f"caption_{preset}", min_ssim=0.97)


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.remotion
@needs_remotion
def test_headless_render_project_m2_hooks(storage, fixture_path, tmp_path):
    """HUD remix + cold open + freeze + replay + speed ramp + loop ending + memes + sfx."""
    from studio.media.audio_mix import measure_loudness
    from studio.render.pipeline import FileResolver, load_composition, render_composition
    from studio.render.validate import extract_frame

    pj = fixture_path("project_m2.json")
    for f in ("speech_720p30_3a.mkv", "music_loop.m4a", "meme.png", "meme_clip.mp4"):
        fixture_path(f)
    c = load_composition(pj)
    out = tmp_path / "m2.mp4"
    rep = render_composition(c, out, FileResolver(pj.parent, tmp_path / "root"), tmp_path / "w")
    assert rep.ok, [ch for ch in rep.validation.checks if not ch.ok]
    assert rep.duration_ms == 12300  # 1.5 teaser + 8 clip + 0.8 freeze + 3 replay - 1 (2x ramp)
    # the freeze piece (5.1–5.9 s) holds one picture
    a = extract_frame(out, 5500, tmp_path / "a.png")  # label spring has settled
    b = extract_frame(out, 5850, tmp_path / "b.png")
    from studio.render.validate import ssim
    assert ssim(a, b) > 0.98
    # source audio is silent during the freeze, so loudness there is far below the mix
    assert measure_loudness(out)["integrated_lufs"] == pytest.approx(-14, abs=1.5)


def _speaker_file(fixture_path, dst, lead_s=1.0):
    """voice_chat of the speech fixture with `lead_s` of silence: file time = main time + lead."""
    from studio.media.ffmpeg import run_ffmpeg

    run_ffmpeg(["-i", fixture_path("speech_720p30_3a.mkv"), "-map", "0:3",
                "-af", f"adelay={int(lead_s * 1000)}:all=1", "-c:a", "aac", dst])
    return dst


def test_speaker_and_teammate_track_alignment(tmp_path):
    """Pure arithmetic: where each clip-timeline track is read from."""
    from studio.render.pipeline import SyncedSource, _mix_tracks
    from studio.schema import Composition
    from studio.timeline import build_edit_list

    c = Composition.model_validate({
        "project": {"id": "p"},
        "sources": [{"id": "a", "path": "a.mkv"},
                    {"id": "b", "path": "b.mkv", "role": "teammate_pov", "sync_offset_ms": -800}],
        "clip": {"source_id": "a", "in_ms": 500, "out_ms": 5500},
        "roster": {"players": [{"player_id": "p1", "username": "JettMain#123",
                                "agent_id": "jett"}]},
        "audio": {"tracks": [
            {"id": "tb", "source_id": "b", "stream_index": 1},
            {"id": "sp", "kind": "speaker", "path": "s.m4a", "label": "player:p1",
             "sync_offset_ms": -1200},
            {"id": "sp2", "kind": "speaker", "path": "s.m4a", "sync_offset_ms": 300}]}})

    class R:
        def asset(self, aid, path):
            return tmp_path / path

    class Info:
        audio = [type("A", (), {"index": 1})()]
    rs_b = type("RS", (), {"info": Info})()
    ex_b = type("EX", (), {"path": str(tmp_path / "b.mkv")})()
    synced = {"b": SyncedSource(rs=rs_b, ex=ex_b, seek_ms=0, lead_ms=300)}
    tracks, _ = _mix_tracks(c, synced, R(), build_edit_list(c))
    by = {t.id: t for t in tracks}
    assert (by["tb"].seek_ms, by["tb"].start_ms) == (0, 300)  # b starts 300 ms into the clip
    assert (by["sp"].seek_ms, by["sp"].start_ms) == (0, 700)  # file starts 0.7 s in
    assert (by["sp2"].seek_ms, by["sp2"].start_ms) == (800, 0)
    assert by["sp"].kind == "speaker"


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.remotion
@needs_remotion
def test_headless_render_dual_pov_with_speaker(storage, fixture_path, tmp_path):
    from studio.render.pipeline import FileResolver, render_composition
    from studio.schema import Composition

    d = fixture_path("speech_720p30_3a.mkv").parent
    fixture_path("cfr_720p30_2a.mkv")
    spk = _speaker_file(fixture_path, tmp_path / "jett.m4a")
    c = Composition.model_validate({
        "project": {"id": "dual"},
        "sources": [{"id": "me", "path": "speech_720p30_3a.mkv"},
                    {"id": "mate", "path": "cfr_720p30_2a.mkv", "role": "teammate_pov",
                     "sync_offset_ms": -300}],
        "clip": {"source_id": "me", "in_ms": 500, "out_ms": 4500},
        "layout": {"type": "dual_pov", "dual": {"second_source_id": "mate",
                                                "arrangement": "pip"}},
        "roster": {"players": [{"player_id": "p1", "username": "JettMain#123",
                                "agent_id": "jett"}]},
        "audio": {"tracks": [
            {"id": "g", "source_id": "me", "stream_index": 1, "label": "game", "gain_db": -8},
            {"id": "mg", "source_id": "mate", "stream_index": 1, "gain_db": -20},
            {"id": "sp", "kind": "speaker", "path": str(spk), "label": "player:p1",
             "sync_offset_ms": 1000}]},
        "captions": {"segments": [{"id": "c1", "start_ms": 300, "end_ms": 1700,
                                   "text": "bro what are you doing",
                                   "speaker_player_id": "p1"}]},
        "hooks": {"replays": [{"id": "r", "from_ms": 300, "to_ms": 1700}]},
    })
    rep = render_composition(c, tmp_path / "dual.mp4", FileResolver(d, tmp_path / "root"),
                             tmp_path / "w")
    assert rep.ok, [ch for ch in rep.validation.checks if not ch.ok]
    assert rep.duration_ms == 4000 + 2800


def _gray(png, w=270, h=480):
    import numpy as np

    from studio.media.ffmpeg import run_ffmpeg

    raw = png.with_suffix(".gray")
    run_ffmpeg(["-i", png, "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "gray", raw])
    return np.frombuffer(raw.read_bytes(), dtype=np.uint8).reshape(h, w).astype(float)


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.remotion
@needs_remotion
def test_headless_render_chat_cards_and_blur_box(storage, fixture_path, tmp_path):
    """M4: chat cards render, and a blur_box really blurs the gameplay under it (CSS
    backdrop-filter must survive Remotion's headless capture)."""
    from studio.render.pipeline import FileResolver, render_composition
    from studio.render.validate import extract_frame
    from studio.schema import Composition

    d = fixture_path("cfr_720p30_2a.mkv").parent
    c = Composition.model_validate({
        "project": {"id": "chat"},
        "sources": [{"id": "s", "path": "cfr_720p30_2a.mkv"}],
        "clip": {"source_id": "s", "in_ms": 0, "out_ms": 2000},
        "roster": {"players": [{"player_id": "p1", "username": "JettMain#123",
                                "agent_id": "jett"}]},
        "privacy": {"hide_non_friends": True},
        "overlays": [
            {"id": "c1", "type": "chat_card", "start_ms": 0, "end_ms": 2000,
             "sender_username": "JettMain", "sender_player_id": "p1", "message": "one shot B",
             "position": "bottom"},
            {"id": "c2", "type": "chat_card", "start_ms": 0, "end_ms": 2000,
             "sender_username": "stranger", "message": "ez", "channel": "all",
             "position": "bottom"},
            {"id": "b", "type": "blur_box", "start_ms": 0, "end_ms": 2000,
             "x": 0, "y": 0, "w": 1, "h": 0.25, "strength": 40}],
    })
    out = tmp_path / "chat.mp4"
    rep = render_composition(c, out, FileResolver(d, tmp_path / "root"), tmp_path / "w")
    assert rep.ok, [ch for ch in rep.validation.checks if not ch.ok]
    g = _gray(extract_frame(out, 1500, tmp_path / "f.png"))
    # the sharpest step per row: bar edges are hard in the gameplay, soft under the blur
    edges = lambda a: float(abs(a[:, 1:] - a[:, :-1]).max(axis=1).mean())  # noqa: E731
    blurred, sharp = g[10:100], g[130:220]  # inside the box vs the gameplay below it
    assert edges(blurred) < 0.5 * edges(sharp)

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

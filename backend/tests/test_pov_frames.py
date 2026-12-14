"""E3: the preview shows a teammate POV exactly as the render does, including black before the
recording starts and its last frame held after it ends. Both are rendered from one composition
(the render through FFmpeg + Remotion, the preview as Remotion stills of the proxies) and
compared frame by frame. Every frame of the test clips has its own flat colour, so a one-frame
offset shows up as a large colour difference."""

from pathlib import Path

import pytest

from tests.test_render import needs_remotion

W, H, FPS = 320, 180, 30


def _clip(path: Path, seconds: float, r: str, g: str, b: str) -> None:
    from studio.media.ffmpeg import run_ffmpeg

    run_ffmpeg(["-f", "lavfi", "-i", f"color=black:s={W}x{H}:r={FPS}:d={seconds}",
                "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={seconds}",
                "-vf", f"geq=r='{r}':g='{g}':b='{b}'", "-shortest", "-c:v", "libx264",
                "-pix_fmt", "yuv420p", "-g", "1", "-crf", "8", "-c:a", "aac", path])


def _frame_rgb(path: Path, frame: int | None, out: Path) -> "object":
    import numpy as np

    from studio.media.ffmpeg import run_ffmpeg

    args = ["-i", path]
    if frame is not None:
        args += ["-vf", f"select=eq(n\\,{frame}),scale=108:192", "-frames:v", "1"]
    else:
        args += ["-vf", "scale=108:192"]
    run_ffmpeg([*args, "-f", "rawvideo", "-pix_fmt", "rgb24", out])
    return np.frombuffer(out.read_bytes(), dtype=np.uint8).reshape(192, 108, 3).astype(float)


def _bands(img) -> list:  # noqa: ANN001
    """Mean colour of the middle of the top and bottom halves (away from the seam)."""
    return [img[30:66, 30:78].mean(axis=(0, 1)), img[126:162, 30:78].mean(axis=(0, 1))]


CASES = {
    # teammate starts 500 ms into the clip and ends at 2.5 s (clip 0-4 s): black, video, held
    "starts_after_ends_before": (-500, 0, 4000, [6, 45, 105]),
    # teammate covers the clip, positive offset
    "covers_positive_offset": (700, 0, 1200, [3, 15, 30]),
}


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.remotion
@needs_remotion
@pytest.mark.parametrize("name", list(CASES))
def test_preview_matches_render_for_teammate_pov(storage, tmp_path, name):
    from studio.render.pipeline import FileResolver, render_composition
    from studio.render.remotion_bridge import run_remotion
    from studio.schema import Composition

    off, i, o, frames = CASES[name]
    media = tmp_path / "media"
    media.mkdir()
    _clip(media / "main.mp4", 4.2, "mod(N*37,200)+30", "60", "200")
    _clip(media / "mate.mp4", 2.0, "mod(N*53,200)+30", "60", "60")
    c = Composition.model_validate({
        "project": {"id": name},
        "sources": [{"id": "me", "path": "main.mp4"},
                    {"id": "mate", "path": "mate.mp4", "role": "teammate_pov",
                     "sync_offset_ms": off}],
        "clip": {"source_id": "me", "in_ms": i, "out_ms": o},
        "output": {"fps": FPS},
        "layout": {"type": "dual_pov", "dual": {"second_source_id": "mate",
                                                "arrangement": "top_bottom"}},
        "audio": {"tracks": [{"id": "g", "source_id": "me", "stream_index": 1}]},
    })
    out = tmp_path / "short.mp4"
    rep = render_composition(c, out, FileResolver(media, tmp_path / "root"), tmp_path / "w")
    assert rep.ok, [ch for ch in rep.validation.checks if not ch.ok]

    props = {"composition": c.model_dump(mode="json"), "mode": "preview", "showSafeZone": False,
             "preview": {"proxySrc": "asset:main.mp4", "sourceWidth": W, "sourceHeight": H,
                         "audio": [], "second": {"proxySrc": "asset:mate.mp4",
                                                 "sourceWidth": W, "sourceHeight": H,
                                                 "offsetMs": off, "durationMs": 2000}}}
    for f in frames:
        rend = _bands(_frame_rgb(out, f, tmp_path / f"r{f}.rgb"))
        # The preview uses HTML <Video> (as the browser Player does). In a headless still it
        # can be captured before the element finished seeking (seen once in CI: the teammate
        # half showed its frame 0). A real offset is the same on every try, so retake the still
        # up to twice before failing.
        for attempt in range(3):
            still = tmp_path / f"preview_{f}_{attempt}.png"
            run_remotion(props, still, media, still_frame=f)
            prev = _bands(_frame_rgb(still, None, tmp_path / f"p{f}.rgb"))
            # one frame apart = 37+ levels of red; colour conversion differs by < 20
            bad = [f"frame {f} {band}: preview {a.round()} render {b.round()}"
                   for band, (a, b) in zip(("top", "bottom"), zip(prev, rend, strict=True),
                                           strict=True) if abs(a - b).max() >= 22]
            if not bad:
                break
        assert not bad, bad
    if name == "starts_after_ends_before":
        _check_every_frame(out, tmp_path)


def _check_every_frame(out: Path, tmp_path: Path) -> None:
    """The render, frame by frame: your POV advances one frame per frame (no repeats/drops);
    the teammate's band is black for 500 ms, plays, then holds its last frame (file frame 59)."""
    import numpy as np

    from studio.media.ffmpeg import run_ffmpeg

    raw = tmp_path / "all.rgb"
    run_ffmpeg(["-i", out, "-vf", "scale=108:192", "-f", "rawvideo", "-pix_fmt", "rgb24", raw])
    frames = np.frombuffer(raw.read_bytes(), dtype=np.uint8).reshape(-1, 192, 108, 3)
    assert len(frames) == 120
    # which nearby source frame (±3) each band shows: frames within 3 of each other differ by
    # 37+ levels of red, more than the YUV conversions' colour differences

    def near(cands, want, c):  # noqa: ANN001, ANN202
        ks = [k for k in range(want - 3, want + 4) if 0 <= k < len(cands)]
        return ks[int(np.abs(cands[ks] - c).sum(axis=1).argmin())]
    main_c = np.array([[(k * 37) % 200 + 30, 60, 200] for k in range(126)], float)
    mate_c = np.array([[(k * 53) % 200 + 30, 60, 60] for k in range(60)], float)
    bad = []
    for n, img in enumerate(frames.astype(float)):
        top, bot = _bands(img)
        k = near(main_c, n, top)
        if k != n:
            bad.append((n, "main shows", k))
        if n < 15:
            if bot.max() > 12:
                bad.append((n, "teammate not black", bot.round().tolist()))
        else:
            k = near(mate_c, min(n - 15, 59), bot)
            if k != min(n - 15, 59):
                bad.append((n, "teammate shows", k, "want", min(n - 15, 59)))
    assert not bad, bad[:10]

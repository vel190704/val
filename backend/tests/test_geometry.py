"""E5: the QA boxes (packages/composition/src/geometry.ts) match what the overlay components draw.
Each case renders one overlay over a flat gray picture as a Remotion still, finds the drawn
pixels and compares their bounding box with the box geometry.ts computes for it. Text widths are
estimates (no font measuring), so widths get a looser tolerance than edges the layout fixes."""

import json
import subprocess
from pathlib import Path

import pytest

from tests.test_render import COMP_DIR, needs_remotion

FPS = 30
GRAY = 128
MEME = (400, 200)

# name: (overlays / settings merged into the composition, still frame)
CASES: dict[str, tuple[dict, int]] = {
    "caption_lower": ({"captions": {"enabled": True, "segments": [
        {"id": "c1", "start_ms": 0, "end_ms": 2000, "text": "nice shot that was so clean"}]}}, 20),
    "caption_center": ({"captions": {"enabled": True, "style_overrides": {"position": "center",
                                                                          "y_offset_px": 120},
                                     "segments": [{"id": "c1", "start_ms": 0, "end_ms": 2000,
                                                   "text": "wait what just happened there"}]}}, 20),
    "caption_upper": ({"captions": {"enabled": True, "style_overrides": {"position": "upper_third"},
                                    "segments": [{"id": "c1", "start_ms": 0, "end_ms": 2000,
                                                  "text": "one tap"}]}}, 20),
    "chat_card": ({"overlays": [{"type": "chat_card", "id": "k1", "start_ms": 0, "end_ms": 2000,
                                 "sender_username": "Someone", "message": "gg ez",
                                 "position": "top"}]}, 24),
    "chat_stack": ({"overlays": [
        {"type": "chat_card", "id": "k1", "start_ms": 0, "end_ms": 2000, "sender_username": "Ana",
         "message": "push B now", "position": "bottom"},
        {"type": "chat_card", "id": "k2", "start_ms": 0, "end_ms": 2000, "sender_username": "Bo",
         "message": "no wait they are rotating through mid, hold the long angle please",
         "position": "bottom", "channel": "all"}]}, 24),
    "dialogue": ({"roster": {"players": [{"player_id": "p1", "username": "Friend",
                                          "agent_id": "jett"}]},
                  "overlays": [{"type": "player_dialogue", "id": "d1", "start_ms": 0,
                                "end_ms": 2000, "player_id": "p1", "position": "middle",
                                "text": "I told you they were coming through the vents"}]}, 24),
    "title": ({"title_bar": {"text": "the cleanest ace of the season"}}, 10),
    "handle": ({"branding": {"handle": "@somechannel", "position": "bottom_left"}}, 10),
    "meme": ({"overlays": [{"type": "meme", "id": "m1", "start_ms": 0, "end_ms": 2000,
                            "path": "meme.png", "x": 0.45, "y": 0.4, "scale": 0.5,
                            "enter": "none"}]}, 10),
    "hook_label": ({"hooks": {"freeze_frames": [{"id": "f1", "at_ms": 500, "hold_ms": 2000}]}},
                   39),
    "replay_label": ({"hooks": {"replays": [{"id": "r1", "from_ms": 0, "to_ms": 1000}]}}, 45),
}

BOX_JS = """
import { pathToFileURL } from "node:url";
const g = await import(pathToFileURL(process.argv[1] + "/src/geometry.ts").href);
const presets = pathToFileURL(process.argv[1] + "/src/captions/presets.ts").href;
const { resolveCaptionStyle } = await import(presets);
const cases = JSON.parse(process.argv[2]);
const out = {};
for (const [name, c] of Object.entries(cases)) {
  const ov = c.overlays ?? [];
  if (c.captions.segments.length) {
    const st = resolveCaptionStyle(c.captions.style_preset, c.captions.style_overrides);
    out[name] = g.captionBox(c.captions.segments[0].text, st);
  } else if (ov[0]?.type === "chat_card") out[name] = g.chatStackBox(ov, ov[0].position);
  else if (ov[0]?.type === "player_dialogue") out[name] = g.dialogueBox(ov[0].text, ov[0].position);
  else if (ov[0]?.type === "meme") out[name] = g.memeBox(ov[0], c.memeAspect);
  else if (c.title_bar.text) out[name] = g.titleBox(c.title_bar.text);
  else if (c.branding.handle) out[name] = g.logoBox(c.branding, false);
  else if (c.hooks.freeze_frames.length)
    out[name] = g.hookLabelBox(c.hooks.freeze_frames[0].label, false);
  else out[name] = g.hookLabelBox(c.hooks.replays[0].label, true);
}
console.log(JSON.stringify(out));
"""


def _ts_boxes(comps: dict[str, dict]) -> dict[str, dict]:
    from studio.render.remotion_bridge import node_bin

    r = subprocess.run([node_bin(), "--experimental-strip-types", "--no-warnings",
                        "--input-type=module", "-e", BOX_JS, str(COMP_DIR), json.dumps(comps)],
                       capture_output=True, text=True, check=True, cwd=COMP_DIR)
    return json.loads(r.stdout)


def _drawn_box(png: Path, tmp: Path) -> tuple[int, int, int, int]:
    import numpy as np

    from studio.media.ffmpeg import run_ffmpeg

    raw = tmp / (png.stem + ".rgb")
    run_ffmpeg(["-i", png, "-f", "rawvideo", "-pix_fmt", "rgb24", raw])
    img = np.frombuffer(raw.read_bytes(), dtype=np.uint8).reshape(1920, 1080, 3).astype(int)
    ys, xs = np.nonzero(np.abs(img - GRAY).max(axis=2) > 30)
    assert len(xs), f"{png.name}: nothing drawn"
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.remotion
@needs_remotion
def test_qa_boxes_match_rendered_overlays(storage, tmp_path):
    from studio.media.ffmpeg import run_ffmpeg
    from studio.render.remotion_bridge import run_remotion
    from studio.schema import Composition

    run_ffmpeg(["-f", "lavfi", "-i", f"color=0x808080:s=320x180:r={FPS}:d=3", "-c:v", "libx264",
                "-pix_fmt", "yuv444p", "-crf", "0", tmp_path / "gray.mp4"])
    run_ffmpeg(["-f", "lavfi", "-i", f"color=red:s={MEME[0]}x{MEME[1]}", "-frames:v", "1",
                tmp_path / "meme.png"])
    comps = {}
    for name, (extra, _) in CASES.items():
        c = Composition.model_validate({
            "project": {"id": name}, "sources": [{"id": "me", "path": "gray.mp4"}],
            "clip": {"source_id": "me", "in_ms": 0, "out_ms": 2500}, "output": {"fps": FPS},
            **extra})
        comps[name] = c.model_dump(mode="json")
    boxes = _ts_boxes({k: {**v, "memeAspect": MEME[0] / MEME[1]} for k, v in comps.items()})

    bad = []
    for name, (_, frame) in CASES.items():
        props = {"composition": comps[name], "mode": "preview", "showSafeZone": False,
                 "preview": {"proxySrc": "asset:gray.mp4", "sourceWidth": 320,
                             "sourceHeight": 180, "audio": []},
                 "assets": {"meme.png": {"src": "asset:meme.png", "video": False}}}
        still = tmp_path / f"{name}.png"
        run_remotion(props, still, tmp_path, still_frame=frame)
        x0, y0, x1, y1 = _drawn_box(still, tmp_path)
        b = boxes[name]
        ex0, ey0, ex1, ey1 = b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]
        # vertical extent: tight (shadows / outlines spill a little); widths: text estimates
        dx = max(abs(x0 - ex0), abs(x1 - ex1))
        dy = max(abs(y0 - ey0), abs(y1 - ey1))
        line = (f"{name}: drawn x {x0}-{x1} y {y0}-{y1}, "
                f"geometry x {ex0:.0f}-{ex1:.0f} y {ey0:.0f}-{ey1:.0f}")
        print(line)
        if dy > 24 or dx > max(30, 0.15 * b["w"]):
            bad.append(line)
    assert not bad, "\n".join(bad)

"""Generate `speech_720p30_3a.mkv`: a synthetic gameplay clip with OBS-style tracks
(game / my_mic / voice_chat) where voice_chat carries offline-TTS comms lines at known times.
A sidecar `speech_720p30_3a.json` records the lines and their start times for assertions.

    uv --directory backend run python -m studio.devtools.speech_fixture tests/fixtures
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from studio.media.ffmpeg import run_ffmpeg
from studio.speech.tts.espeak_provider import EspeakProvider, espeak_available

NAME = "speech_720p30_3a"
# fixed: an unseeded noise source made a different game track on every generation, and the
# AAC true peak of the mix (test_encode_peak_safe_single_pass_when_fine) moved with it
NOISE_SEED = 7
DURATION_MS = 12000
LINES = [  # (start_ms, text) — short comms-style lines with clear pauses between them
    (800, "bro what are you doing"),
    (4200, "he is one shot, push him now"),
    (8200, "nice one, that was so clean"),
]


def build(out_dir: Path, force: bool = False) -> Path | None:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{NAME}.mkv"
    if out.exists() and not force:
        return out
    if not espeak_available():
        print("espeak-ng not available; skipping speech fixture", file=sys.stderr)
        return None
    tts = EspeakProvider()
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        meta = []
        inputs: list = []
        delays = []
        for i, (start, text) in enumerate(LINES):
            wav = tdp / f"l{i}.wav"
            r = tts.synthesize(text, "en-us", "-5%", wav)
            meta.append({"start_ms": start, "end_ms": start + r.duration_ms, "text": text})
            inputs += ["-i", wav]
            delays.append(start)
        n = len(LINES)
        dur_s = DURATION_MS / 1000
        # input 0: video; 1..n: speech lines; then game + mic beds via lavfi
        graph = ";".join(
            [f"[{i + 1}:a]adelay={d}:all=1,apad[l{i}]" for i, d in enumerate(delays)]
            + ["".join(f"[l{i}]" for i in range(n))
               + f"amix=inputs={n}:normalize=0,atrim=0:{dur_s},volume=1.6[vc]",
               f"[{n + 1}:a]volume=0.08,atrim=0:{dur_s}[game]",
               f"[{n + 2}:a]volume=0.0,atrim=0:{dur_s}[mic]"]
        )
        run_ffmpeg([
            "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={dur_s}",
            *inputs,
            "-f", "lavfi", "-i",
            f"anoisesrc=color=brown:sample_rate=48000:duration={dur_s}:seed={NOISE_SEED}",
            "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=mono:d={dur_s}",
            "-filter_complex", graph,
            "-map", "0:v", "-map", "[game]", "-map", "[mic]", "-map", "[vc]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "36", "-pix_fmt", "yuv420p",
            "-g", "30", "-c:a", "aac", "-b:a", "96k", "-ac", "2",
            "-metadata:s:a:0", "title=game", "-metadata:s:a:1", "title=my_mic",
            "-metadata:s:a:2", "title=voice_chat", "-t", str(dur_s), out,
        ])
    (out_dir / f"{NAME}.json").write_text(json.dumps(
        {"duration_ms": DURATION_MS, "voice_chat_stream_index": 3, "lines": meta}, indent=2))
    return out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "-f"]
    p = build(Path(args[0] if args else "tests/fixtures"), force="-f" in sys.argv)
    print(f"wrote {p}" if p else "skipped")

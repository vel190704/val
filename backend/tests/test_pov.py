"""E3: another recording lined up with the clip (teammate POV / voice file). The cases file is
shared with packages/composition/src/pov.ts; regenerate with STUDIO_UPDATE_GOLDENS=1."""

import json
import os
from dataclasses import asdict
from pathlib import Path

from studio.timeline import pov_window

CASES = Path(__file__).resolve().parents[2] / "packages/composition/src/pov.cases.json"

# (name, clip in, clip out, offset, recording length)
CASES_IN = [
    ("starts_after_clip_negative_offset", 0, 14549, -333, 14528),   # the first real project
    ("starts_after_clip_fixed_start", 367, 14549, -333, 14528),     # ... after the E2 fix
    ("starts_before_ends_after", 1000, 5000, 700, 20000),           # positive offset, covers
    ("starts_before_ends_before", 1000, 9000, 500, 6000),           # ends 3.5 s early
    ("starts_after_ends_before", 0, 8000, -1500, 4000),             # both ends missing
    ("exact", 2000, 6000, 0, 6000),
]


def compute() -> list[dict]:
    return [{"name": n, "in_ms": i, "out_ms": o, "offset_ms": off, "duration_ms": dur,
             "expect": asdict(pov_window(i, o, off, dur))} for n, i, o, off, dur in CASES_IN]


def test_cases_file_matches():
    got = compute()
    if os.environ.get("STUDIO_UPDATE_GOLDENS"):
        CASES.write_text(json.dumps(got, indent=1) + "\n")
    assert json.loads(CASES.read_text()) == got, "run with STUDIO_UPDATE_GOLDENS=1 and review"


def test_window_semantics():
    w = pov_window(0, 14549, -333, 14528)
    assert (w.lo, w.lead_ms) == (0, 333)  # 333 ms of black before the teammate starts
    assert w.hi == 14216
    assert pov_window(367, 14549, -333, 14528).lead_ms == 0  # the E2 clip fix removes it
    w = pov_window(1000, 9000, 500, 6000)
    assert (w.lo, w.hi, w.lead_ms) == (1500, 6000, 0)  # ends 3.5 s before the clip: held

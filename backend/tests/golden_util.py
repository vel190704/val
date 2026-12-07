"""Golden-frame helper. Set STUDIO_UPDATE_GOLDENS=1 to (re)write reference PNGs."""

import os
import shutil
from pathlib import Path

from studio.render.validate import ssim

GOLDEN = Path(__file__).parent / "golden"


def assert_matches_golden(png: Path, name: str, min_ssim: float = 0.95) -> float:
    ref = GOLDEN / f"{name}.png"
    if os.environ.get("STUDIO_UPDATE_GOLDENS") == "1" or not ref.exists():
        GOLDEN.mkdir(exist_ok=True)
        shutil.copyfile(png, ref)
        if os.environ.get("STUDIO_UPDATE_GOLDENS") != "1":
            raise AssertionError(f"golden {ref.name} was missing and has been written; "
                                 "review it, commit it, and re-run")
        return 1.0
    score = ssim(png, ref)
    assert score >= min_ssim, f"{name}: SSIM {score:.4f} < {min_ssim} vs {ref}"
    return score

import shutil
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def pytest_collection_modifyitems(config, items):
    skip = pytest.mark.skip(reason="ffmpeg/ffprobe not on PATH")
    for item in items:
        if "ffmpeg" in item.keywords and not HAVE_FFMPEG:
            item.add_marker(skip)


@pytest.fixture
def fixture_path():
    def _get(name: str) -> Path:
        p = FIXTURES / name
        if not p.exists():
            pytest.skip(f"fixture {name} missing — run `make fixtures`")
        return p

    return _get

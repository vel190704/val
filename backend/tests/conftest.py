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


@pytest.fixture
def storage(tmp_path, monkeypatch):
    """Isolated storage dir + fresh settings; low min-free so tests never depend on disk."""
    from studio.config import get_settings
    from studio.db.session import dispose_engines

    monkeypatch.setenv("STUDIO_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("STUDIO_MIN_FREE_BYTES", str(64 * 1024**2))
    get_settings.cache_clear()
    dispose_engines()
    yield tmp_path / "storage"
    dispose_engines()
    get_settings.cache_clear()

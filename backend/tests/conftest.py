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


@pytest.fixture(autouse=True)
def _never_the_real_storage(tmp_path_factory, monkeypatch):
    """D-069A: every test starts on a throwaway storage, database and export folder, with no API
    key, whatever the developer's shell or `.env` says (on the dev laptop those point at the
    real projects; a test that forgets the `storage` fixture must never touch them). Process
    env wins over `.env` in pydantic-settings, so empty values here also mask `.env` entries.
    Tests that need storage still use `storage` (a fresh one per test)."""
    from studio.config import get_settings

    base = tmp_path_factory.getbasetemp() / "default-storage"
    monkeypatch.setenv("STUDIO_STORAGE_DIR", str(base))
    monkeypatch.setenv("STUDIO_DATABASE_URL", "")
    monkeypatch.setenv("STUDIO_EXPORT_DIR", str(base / "exports"))
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", "")  # = home; tests that browse set their own
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")  # no real Claude calls from a test
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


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
    # the default (<storage>/exports); the autouse guard pinned it to its own storage
    monkeypatch.setenv("STUDIO_EXPORT_DIR", str(tmp_path / "storage" / "exports"))
    monkeypatch.setenv("STUDIO_MIN_FREE_BYTES", str(64 * 1024**2))
    get_settings.cache_clear()
    dispose_engines()
    yield tmp_path / "storage"
    dispose_engines()
    get_settings.cache_clear()

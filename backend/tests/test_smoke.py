from typer.testing import CliRunner

from studio.cli import app
from studio.config import Settings


def test_cli_version():
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == "0.1.0"


def test_settings_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_STORAGE_DIR", str(tmp_path))
    s = Settings()
    assert s.storage_dir == tmp_path
    assert s.db_url == f"sqlite:///{tmp_path / 'studio.db'}"
    assert s.project_dir("abc") == tmp_path / "projects" / "abc"
    assert s.min_free_bytes == 2 * 1024**3

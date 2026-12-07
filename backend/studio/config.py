"""Runtime configuration. Every value can be overridden with a STUDIO_* environment variable."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="STUDIO_", env_file=REPO_ROOT / ".env", extra="ignore"
    )

    storage_dir: Path = REPO_ROOT / "storage"
    database_url: str = ""  # empty -> sqlite file inside storage_dir
    min_free_bytes: int = 2 * 1024**3  # jobs refuse to start below this
    extract_pad_ms: int = 2000  # padding around clip in/out for the CFR extract
    proxy_height: int = 540
    worker_poll_s: float = 1.0

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.storage_dir / 'studio.db'}"

    def project_dir(self, project_id: str) -> Path:
        return self.storage_dir / "projects" / project_id


@lru_cache
def get_settings() -> Settings:
    return Settings()

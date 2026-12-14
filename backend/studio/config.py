"""Runtime configuration. Every value can be overridden with a STUDIO_* environment variable."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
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
    # Folders the API may read originals from (reference mode) and browse in the file picker.
    # os.pathsep-separated (":" on Linux/macOS, ";" on Windows). Empty = home directory.
    # In Docker this is the mounted CLIPS_DIR (/clips).
    source_roots: str = ""
    max_upload_bytes: int = 20 * 1024**3
    # faster-whisper: model size (tiny/base/small/medium/large-v3, or *.en), device auto|cuda|cpu
    whisper_model: str = "small"
    # edit-by-chat assistant (M5): Claude model + effort (low/medium/high/xhigh/max)
    llm_model: str = "claude-opus-5-5"
    # Optional: an API key in .env (the SDK itself only reads the process environment).
    # Empty = the SDK's own lookup (ANTHROPIC_API_KEY env var or the `ant auth login` profile).
    anthropic_api_key: SecretStr = Field(SecretStr(""), validation_alias="ANTHROPIC_API_KEY")
    llm_effort: str = "high"
    whisper_device: str = "auto"
    models_dir: Path | None = None  # default: <storage_dir>/models
    export_dir: Path | None = None  # H1 exports; default: <storage_dir>/exports
    # H2: where Google sends the browser back after sign-in (this API's own address; loopback)
    youtube_redirect_base: str = "http://127.0.0.1:8000"
    youtube_daily_quota: int = 10000  # the API project's daily units (YouTube's default)
    tts_provider: str = "edge"  # edge (online, en-IN/ta-IN voices) | espeak (offline)
    tts_voice: str = "en-IN-PrabhatNeural"
    # path to the Remotion package (renderer); default: <repo>/packages/composition
    composition_dir: Path = REPO_ROOT / "packages" / "composition"
    render_concurrency: int = 0  # Remotion browser tabs; 0 = auto (half the CPU cores)
    force_encoder: str = ""  # h264_nvenc | libx264; empty = detect (NVENC test encode)
    node_bin: str = ""  # empty = node on PATH

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.storage_dir / 'studio.db'}"

    @property
    def source_root_paths(self) -> list[Path]:
        import os

        roots = [Path(r).expanduser() for r in self.source_roots.split(os.pathsep) if r.strip()]
        return [r.resolve() for r in (roots or [Path.home()])]

    @property
    def models_path(self) -> Path:
        return self.models_dir or (self.storage_dir / "models")

    @property
    def export_path(self) -> Path:
        return (self.export_dir or (self.storage_dir / "exports")).expanduser()

    def project_dir(self, project_id: str) -> Path:
        return self.storage_dir / "projects" / project_id


@lru_cache
def get_settings() -> Settings:
    return Settings()

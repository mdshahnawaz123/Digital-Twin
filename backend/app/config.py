import os
from pathlib import Path
from typing import Optional


def get_repo_root() -> Path:
    """Return the absolute path to the repository root directory."""
    # backend/app/config.py -> app -> backend -> repo root
    return Path(__file__).resolve().parent.parent.parent


class Settings:
    @property
    def data_dir(self) -> Path:
        raw = os.getenv("MT_DATA_DIR")
        if raw and raw.strip():
            return Path(raw).resolve()
        return (get_repo_root() / "data").resolve()

    @property
    def db_dir(self) -> Path:
        return self.data_dir / "db"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def frags_dir(self) -> Path:
        return self.data_dir / "frags"

    @property
    def database_file(self) -> Path:
        return self.db_dir / "masterplan.sqlite"

    @property
    def database_path(self) -> Path:
        return self.database_file

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def database_url(self) -> str:
        """SQLite file by default (the in-house install). MT_DATABASE_URL selects another database, e.g.
        postgresql+psycopg://user@host/db for the platform. Never logged (it may hold a password)."""
        raw = os.getenv("MT_DATABASE_URL")
        if raw and raw.strip():
            return raw.strip()
        return f"sqlite:///{self.database_file.as_posix()}"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def max_upload_mb_hosted(self) -> int:
        raw = os.getenv("MT_MAX_UPLOAD_MB")
        if raw and raw.strip():
            try:
                return max(1, int(raw.strip()))
            except ValueError:
                pass
        return 150

    @property
    def hosted_upload_limit_message(self) -> str:
        return (
            f"This model is larger than the web version allows ({self.max_upload_mb_hosted} MB). "
            "Use the desktop version for big models."
        )

    @property
    def max_upload_size_bytes(self) -> int:
        if os.getenv("MT_HOSTED") == "1":
            return self.max_upload_mb_hosted * 1024 * 1024
        raw = os.getenv("MT_MAX_UPLOAD_SIZE_BYTES")
        if raw and raw.strip():
            return int(raw)
        return 2 * 1024 * 1024 * 1024  # 2 GB default

    @property
    def llm_provider(self) -> str:
        return os.getenv("MT_LLM_PROVIDER", "anthropic").strip().lower()

    @property
    def anthropic_model(self) -> str:
        return os.getenv("MT_LLM_MODEL", "claude-sonnet-5-5").strip()

    @property
    def openai_model(self) -> str:
        model = os.getenv("MT_LLM_MODEL", "").strip()
        if not model and (self.llm_provider in ("local", "ollama") or self.openai_base_url):
            return "qwen2.5-coder"
        return model

    @property
    def google_model(self) -> str:
        return os.getenv("MT_LLM_MODEL", "").strip()

    @property
    def current_llm_model(self) -> str:
        if self.llm_provider in ("openai", "local", "ollama"):
            return self.openai_model
        if self.llm_provider == "google":
            return self.google_model
        return self.anthropic_model

    @property
    def llm_timeout_seconds(self) -> float:
        raw = os.getenv("MT_LLM_TIMEOUT_SECONDS")
        if raw and raw.strip():
            return float(raw)
        if self.llm_provider == "google":
            return 60.0
        return 30.0

    @property
    def google_json_mode(self) -> str:
        # auto | structured | plain
        return os.getenv("MT_GOOGLE_JSON_MODE", "auto").strip().lower()

    @property
    def llm_max_tokens(self) -> int:
        raw = os.getenv("MT_LLM_MAX_TOKENS")
        if raw and raw.strip():
            return int(raw)
        return 1000

    @property
    def anthropic_api_key(self) -> Optional[str]:
        return os.getenv("MT_ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_API_KEY")

    @property
    def openai_api_key(self) -> Optional[str]:
        return os.getenv("MT_OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")

    @property
    def openai_base_url(self) -> Optional[str]:
        return os.getenv("MT_OPENAI_BASE_URL") or os.getenv("OPENAI_BASE_URL")

    @property
    def google_api_key(self) -> Optional[str]:
        return os.getenv("MT_GOOGLE_API_KEY")

    @property
    def llm_daily_request_limit(self) -> int:
        raw = os.getenv("MT_LLM_DAILY_REQUEST_LIMIT")
        if raw and raw.strip():
            return int(raw)
        return 300

    @property
    def llm_send_values(self) -> bool:
        raw = os.getenv("MT_LLM_SEND_VALUES", "true").strip().lower()
        return raw in ("true", "1", "yes")

    @property
    def is_llm_configured(self) -> bool:
        if self.llm_provider == "anthropic":
            return bool(self.anthropic_api_key)
        if self.llm_provider in ("openai", "local", "ollama"):
            if self.openai_base_url or self.llm_provider in ("local", "ollama"):
                return bool(self.openai_model)
            return bool(self.openai_api_key and self.openai_model)
        if self.llm_provider == "google":
            return bool(self.google_api_key and self.google_model)
        return False


    @property
    def design_studio_url(self) -> str:
        """Base URL of the optional REA Spacio design-options studio (env-only, never user supplied)."""
        hosted = os.getenv("MT_HOSTED", "").strip() == "1"     # on a server, 127.0.0.1 would be the visitor's own computer
        raw = os.getenv("MT_DESIGN_STUDIO_URL", "" if hosted else "http://127.0.0.1:8777/").strip()
        if not raw:
            return ""
        return raw if raw.endswith("/") else raw + "/"

    @property
    def design_studio_timeout_seconds(self) -> float:
        raw = os.getenv("MT_DESIGN_STUDIO_TIMEOUT_SECONDS", "1.5").strip()
        try:
            return max(0.2, min(float(raw), 10.0))
        except ValueError:
            return 1.5

    @property
    def design_studio_allow_remote(self) -> bool:
        """Allow remote/cloud hosts for REA Spacio design studio integration."""
        return os.getenv("MT_ALLOW_REMOTE_STUDIO", "").strip().lower() in ("1", "true", "yes")

    def ensure_directories(self) -> None:
        self.db_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.frags_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "backups").mkdir(parents=True, exist_ok=True)


settings = Settings()

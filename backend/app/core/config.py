from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ENV_FILE = _REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE if _ENV_FILE.exists() else None,
        extra="ignore",
    )

    app_name: str = "AutoDash"
    environment: str = "development"
    secret_key: SecretStr
    credential_encryption_key: SecretStr
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    database_url: SecretStr
    migration_database_url: SecretStr | None = None
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    storage_path: str = "storage"
    max_upload_bytes: int = 10 * 1024 * 1024
    task_eager: bool = False
    stale_run_minutes: int = 15
    orphan_run_minutes: int = 2
    entra_client_id: str = ""
    entra_client_secret: SecretStr = SecretStr("")
    entra_tenant: str = "common"
    entra_redirect_uri: str = "http://localhost:8000/api/connections/microsoft/callback"
    frontend_url: str = "http://localhost:5173"
    public_app_url: str = "http://localhost:8000"
    graph_scopes: str = "offline_access User.Read Mail.Read"

    @field_validator("secret_key")
    @classmethod
    def secret_key_is_real(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if len(raw) < 32 or raw.startswith("replace-with"):
            raise ValueError("Set SECRET_KEY to a random string of at least 32 characters")
        return value

    @field_validator("credential_encryption_key")
    @classmethod
    def encryption_key_is_fernet(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if raw.startswith("replace-with"):
            raise ValueError("Set CREDENTIAL_ENCRYPTION_KEY to a Fernet key")
        try:
            Fernet(raw.encode("utf-8"))
        except Exception as exc:
            raise ValueError("CREDENTIAL_ENCRYPTION_KEY must be a valid Fernet key") from exc
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def graph_scope_list(self) -> list[str]:
        return [item for item in self.graph_scopes.split(" ") if item]

    @property
    def storage_dir(self) -> Path:
        path = Path(self.storage_path)
        if not path.is_absolute():
            path = _REPO_ROOT / path
        return path


@lru_cache
def get_settings() -> Settings:
    return Settings()

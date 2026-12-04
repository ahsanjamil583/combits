from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, AnyHttpUrl, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RELIEFOPS_", env_file=ROOT / ".env", extra="ignore", populate_by_name=True
    )

    api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("RELIEFOPS_API_KEY", "GROQ_API_KEY")
    )
    model: str = Field(default="openai/gpt-oss-120b", min_length=1)
    api_base_url: AnyHttpUrl = AnyHttpUrl("https://api.groq.com/openai/v1")
    reasoning_effort: Literal["low", "medium", "high", "none"] = "low"
    json_mode: Literal["json_schema", "json_object"] = "json_schema"
    request_timeout: float = Field(default=40, gt=0, le=120)
    output_path: Path = ROOT / "runtime/output"
    database_path: Path = ROOT / "runtime/data/reliefops.sqlite3"
    initial_deadline: float = Field(default=120, gt=0, le=120)
    update_deadline: float = Field(default=60, gt=0, le=60)
    update_max_calls: int = Field(default=5, ge=1, le=5)
    model_retries: int = Field(default=1, ge=0, le=4)
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @field_validator("database_path", "output_path")
    @classmethod
    def resolve_database_path(cls, path: Path) -> Path:
        return ROOT / path

    @property
    def has_model_access(self) -> bool:
        return bool(self.api_key and self.api_key.get_secret_value()) or self.api_base_url.host in {
            "localhost", "127.0.0.1", "[::1]"
        }

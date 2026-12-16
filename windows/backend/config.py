import os
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr
    worker_database_url: SecretStr
    qdrant_url: str
    qdrant_api_key: SecretStr = Field(min_length=32)
    jwt_secret: SecretStr = Field(min_length=32)
    offline_mode: bool = False
    upload_dir: Path
    model_cache_dir: Path
    app_origin: str
    llm_provider: Literal["ollama", "openai"] = "ollama"
    ollama_model: str = ""
    openai_model: str = ""
    llm_model: str = ""
    ollama_base_url: str = "http://localhost:11434"
    openai_api_key: SecretStr = SecretStr("")
    tavily_api_key: SecretStr = SecretStr("")

    @field_validator("qdrant_url", "app_origin", "ollama_base_url")
    @classmethod
    def local_http(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            url.scheme != "http"
            or url.hostname not in {"127.0.0.1", "localhost"}
            or url.username
            or url.password
            or url.path not in ("", "/")
            or url.query
            or url.fragment
        ):
            raise ValueError("Expected a loopback HTTP origin")
        return value.rstrip("/")

    @field_validator("database_url", "worker_database_url")
    @classmethod
    def local_postgres(cls, value: SecretStr) -> SecretStr:
        url = make_url(value.get_secret_value())
        if (
            url.drivername != "postgresql+psycopg"
            or url.host not in {"127.0.0.1", "localhost"}
            or url.query
            or not url.password
        ):
            raise ValueError("Expected a credentialed local PostgreSQL DSN")
        return value

    def provider_states(self) -> dict[str, str]:
        return {
            "OpenAI": "configured_unprobed"
            if self.openai_api_key.get_secret_value()
            else "missing_key",
            "Tavily": "configured_unprobed"
            if self.tavily_api_key.get_secret_value()
            else "missing_key",
            "Ollama": "configured_unprobed"
            if self.ollama_model or (self.llm_provider == "ollama" and self.llm_model)
            else "model_unset",
        }


@lru_cache
def settings() -> Settings:
    return Settings(
        _env_file=os.getenv("NEXUS_ENV_FILE", ".env"), _env_file_encoding="utf-8"
    )

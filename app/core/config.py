"""Application settings, read from environment variables and an optional `.env`."""

from enum import StrEnum
from typing import Literal

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_core import ErrorDetails
from pydantic_settings import BaseSettings, SettingsConfigDict

from app import __version__

ENV_PREFIX = "EVERWOOD_"


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class Settings(BaseSettings):
    """Validated, immutable configuration. Variables use the `EVERWOOD_` prefix."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_file=".env",
        # Tolerates the byte-order mark that some Windows editors add.
        env_file_encoding="utf-8-sig",
        extra="ignore",
        frozen=True,
        str_strip_whitespace=True,
        # Keeps rejected values, which may be secrets, out of error output.
        hide_input_in_errors=True,
    )

    app_name: str = Field(default="Everwood AI", min_length=1)
    app_version: str = Field(default=__version__, min_length=1)
    environment: Environment = Environment.DEVELOPMENT
    log_level: LogLevel = LogLevel.INFO
    host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=8000, ge=1, le=65535)
    database_url: SecretStr | None = None
    gemini_key: SecretStr | None = None
    groq_key: SecretStr | None = None
    embedding_provider: Literal["gemini", "ollama"] = "gemini"
    embedding_model: str = "gemini-embedding-2"
    embedding_revision: str = "alias-1"
    dimensions: int = Field(default=768, ge=1, le=16000)
    generation_provider: Literal["groq", "ollama"] = "groq"
    groq_model: str = "openai/gpt-oss-120b"
    embedding_rpm: int = Field(default=8, ge=1)
    generation_rpm: int = Field(default=8, ge=1)
    batch_size: int = Field(default=8, ge=1, le=32)
    hosted_synthetic: bool = False
    request_rpm: int = Field(default=120, ge=1)
    storage_url: str | None = Field(default=None, pattern=r"^https://[a-zA-Z0-9.-]+$")
    storage_key: SecretStr | None = None
    storage_jwt: SecretStr | None = None
    search_mode: Literal["semantic", "keyword", "hybrid"] = "semantic"
    early_clarification: bool = False
    single_flight: bool = False
    chat_deadline_seconds: float = Field(default=50, gt=0, le=180)
    cache_mode: Literal["off", "embedding", "retrieval", "answer"] = "off"
    cache_ttl_seconds: int = Field(default=60, ge=1, le=300)
    cache_entries: int = Field(default=128, ge=1, le=4096)
    cache_bytes: int = Field(default=1048576, ge=1024, le=67108864)
    generation_revision: str = Field(default="alias-1", min_length=1, max_length=100)
    candidates: int = Field(default=12, ge=1, le=100)
    rrf: int = Field(default=60, ge=1, le=1000)
    top_k: int = Field(default=4, ge=1, le=20)
    chunk_chars: int = Field(default=800, ge=100, le=3000)
    overlap_chars: int = Field(default=100, ge=0, le=500)
    upload_bytes: int = Field(default=5242880, ge=1024, le=10485760)
    ollama_base_url: str = Field(
        default="http://localhost:11434",
        min_length=1,
    )
    ollama_model: str = Field(
        default="qwen3.6:latest",
        min_length=1,
    )
    ollama_timeout: float = Field(
        default=120,
        gt=0,
    )
    ollama_num_ctx: int = Field(
        default=4096,
        gt=0,
    )
    ollama_num_predict: int = Field(
        default=512,
        gt=0,
    )
    ollama_keep_alive: str = Field(
        default="30m",
        min_length=1,
    )
    ollama_think: bool = Field(
        default=False,
    )

    @field_validator("log_level", mode="before")
    @classmethod
    def _uppercase_log_level(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


class ConfigurationError(RuntimeError):
    """Raised when the environment holds invalid configuration."""


def load_settings() -> Settings:
    """Load settings, reporting every invalid variable by name, never its value."""
    try:
        try:
            return Settings()
        except ValidationError as error:
            problems = "\n".join(
                f"  {_variable(item)}: {_describe(item)}" for item in error.errors()
            )
            raise ConfigurationError(f"Invalid configuration:\n{problems}") from None
    except ConfigurationError:
        raise
    except Exception as error:
        # The environment is not known yet, so details are always withheld.
        raise ConfigurationError(
            f"Configuration could not be read ({type(error).__name__}). "
            "Check that .env is a readable UTF-8 file."
        ) from None


def _variable(error: ErrorDetails) -> str:
    # Model-level validators have no location: they concern several settings.
    location = error["loc"]
    return f"{ENV_PREFIX}{str(location[0]).upper()}" if location else "Settings"


def _describe(error: ErrorDetails) -> str:
    # Messages raised by custom validators are free text that may quote the value.
    if error["type"] in {"value_error", "assertion_error"}:
        return "Value is not valid"
    return error["msg"]

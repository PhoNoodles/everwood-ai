import tomllib
import traceback
from pathlib import Path

import pytest
from pydantic import ValidationError, field_validator, model_validator

from app import __version__
from app.__main__ import main
from app.core.config import (
    ConfigurationError,
    Environment,
    LogLevel,
    Settings,
    load_settings,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_defaults_are_safe_for_development() -> None:
    settings = load_settings()

    assert settings.app_name == "Everwood AI"
    assert settings.app_version == __version__
    assert settings.environment is Environment.DEVELOPMENT
    assert settings.log_level is LogLevel.INFO
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000


def test_environment_variables_override_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EVERWOOD_ENVIRONMENT", "production")
    monkeypatch.setenv("EVERWOOD_LOG_LEVEL", "debug")
    monkeypatch.setenv("EVERWOOD_PORT", "9100")

    settings = load_settings()

    assert settings.environment is Environment.PRODUCTION
    assert settings.log_level is LogLevel.DEBUG
    assert settings.port == 9100


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_dotenv_file_is_read_with_or_without_a_byte_order_mark(encoding: str) -> None:
    Path(".env").write_text("EVERWOOD_PORT=9100\n", encoding=encoding)

    assert load_settings().port == 9100


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("EVERWOOD_ENVIRONMENT", "staging-typo"),
        ("EVERWOOD_LOG_LEVEL", "verbose"),
        ("EVERWOOD_PORT", "0"),
        ("EVERWOOD_PORT", "65536"),
        ("EVERWOOD_PORT", "eighty"),
        ("EVERWOOD_APP_NAME", "   "),
        ("EVERWOOD_APP_VERSION", ""),
        ("EVERWOOD_HOST", ""),
    ],
)
def test_invalid_values_are_reported_by_variable_name(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)

    with pytest.raises(ConfigurationError, match=variable):
        load_settings()


def test_rejected_values_are_not_repeated_in_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EVERWOOD_PORT", "pasted-secret-value")

    with pytest.raises(ConfigurationError) as raised:
        load_settings()

    assert "pasted-secret-value" not in str(raised.value)


def test_custom_validator_messages_are_not_repeated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Strict(Settings):
        @field_validator("host")
        @classmethod
        def reject(cls, value: str) -> str:
            raise ValueError(f"bad host {value}")

    monkeypatch.setattr("app.core.config.Settings", Strict)
    monkeypatch.setenv("EVERWOOD_HOST", "private-host.internal")

    with pytest.raises(ConfigurationError, match="EVERWOOD_HOST") as raised:
        load_settings()

    assert "private-host.internal" not in str(raised.value)


def test_model_level_validator_messages_are_not_repeated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Strict(Settings):
        @model_validator(mode="after")
        def reject(self) -> Strict:
            raise ValueError(f"cannot combine {self.host}")

    monkeypatch.setattr("app.core.config.Settings", Strict)
    monkeypatch.setenv("EVERWOOD_HOST", "private-host.internal")

    with pytest.raises(ConfigurationError, match="Settings") as raised:
        load_settings()

    assert "private-host.internal" not in "".join(
        traceback.format_exception(raised.value)
    )


def test_unreadable_dotenv_file_fails_without_a_traceback_chain() -> None:
    Path(".env").write_bytes(b"EVERWOOD_APP_NAME=\xff\xfe")

    with pytest.raises(ConfigurationError, match="UnicodeDecodeError") as raised:
        load_settings()

    assert raised.value.__suppress_context__


def test_settings_cannot_be_changed_after_loading() -> None:
    settings = Settings()

    with pytest.raises(ValidationError):
        settings.port = 9100  # type: ignore[misc]  # the mistake under test


def test_server_entry_point_exits_clearly_on_invalid_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EVERWOOD_PORT", "eighty")

    with pytest.raises(SystemExit, match="EVERWOOD_PORT"):
        main()


def test_application_version_matches_project_metadata() -> None:
    pyproject = tomllib.loads(
        (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )

    assert pyproject["project"]["version"] == __version__

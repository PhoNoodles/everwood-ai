import asyncio
import contextlib
import traceback
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import Message

from app.core.config import ConfigurationError, Environment, Settings
from app.main import StartupError, create_app

# Joined at runtime so the value never appears in a traceback's source lines.
SECRET = "".join(["postgresql", "://user:", "hunter2", "@db.invalid/app"])


def _lifespan_messages(app: FastAPI) -> list[Message]:
    """Drive the ASGI lifespan as a server would and collect what the app sends."""
    incoming = iter([{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}])
    sent: list[Message] = []

    async def receive() -> Message:
        return next(incoming)

    async def send(message: Message) -> None:
        sent.append(message)

    with contextlib.suppress(Exception):
        asyncio.run(app({"type": "lifespan", "state": {}}, receive, send))
    return sent


@pytest.mark.parametrize("stage", ["startup", "shutdown"])
@pytest.mark.parametrize("environment", [Environment.PRODUCTION, Environment.TEST])
def test_lifespan_failure_details_are_withheld_in_production(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stage: str,
    environment: Environment,
) -> None:
    @asynccontextmanager
    async def failing(_: FastAPI) -> AsyncGenerator[None]:
        if stage == "startup":
            raise RuntimeError(SECRET)
        yield
        raise RuntimeError(SECRET)

    monkeypatch.setattr("app.main._lifespan", failing)

    sent = _lifespan_messages(create_app(Settings(environment=environment)))

    failure = sent[-1]
    assert failure["type"] == f"lifespan.{stage}.failed"
    exposed = failure["message"] + capsys.readouterr().out
    assert "RuntimeError" in exposed
    assert (SECRET in exposed) is (environment is not Environment.PRODUCTION)


@pytest.mark.parametrize(
    "failure",
    [SystemExit(SECRET), BaseExceptionGroup(SECRET, [KeyboardInterrupt(SECRET)])],
    ids=["system-exit", "base-exception-group"],
)
def test_non_exception_failures_are_also_withheld(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: BaseException,
) -> None:
    def fail() -> None:
        raise failure

    @asynccontextmanager
    async def failing(_: FastAPI) -> AsyncGenerator[None]:
        fail()
        yield

    monkeypatch.setattr("app.main._lifespan", failing)

    sent = _lifespan_messages(create_app(Settings(environment=Environment.PRODUCTION)))

    assert sent[-1]["type"] == "lifespan.startup.failed"
    assert SECRET not in sent[-1]["message"] + capsys.readouterr().out


def test_construction_failure_details_are_withheld_in_production(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(_: FastAPI) -> None:
        raise TypeError(SECRET)

    monkeypatch.setattr("app.main.register_error_handlers", fail)

    with pytest.raises(StartupError, match="TypeError") as raised:
        create_app(Settings(environment=Environment.PRODUCTION))

    exposed = "".join(traceback.format_exception(raised.value))
    assert SECRET not in exposed + capsys.readouterr().out


def test_factory_applies_settings() -> None:
    app = create_app(Settings(app_name="Custom Name", app_version="9.9.9"))

    assert app.title == "Custom Name"
    assert app.version == "9.9.9"


def test_factory_reads_the_environment_when_settings_are_omitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EVERWOOD_APP_NAME", "From Environment")

    assert create_app().title == "From Environment"


def test_factory_fails_on_invalid_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EVERWOOD_PORT", "-1")

    with pytest.raises(ConfigurationError):
        create_app()


def test_each_application_is_independent() -> None:
    first = create_app(Settings(environment=Environment.TEST))
    second = create_app(Settings(environment=Environment.TEST))

    with TestClient(first):
        assert first.state.ready is True
        assert second.state.ready is False


def test_openapi_document_describes_the_health_endpoints(client: TestClient) -> None:
    document = client.get("/openapi.json").json()

    assert {
        "/health/live",
        "/health/ready",
    }.issubset(set(document["paths"]))
    unavailable = document["paths"]["/health/ready"]["get"]["responses"]["503"]
    schema = unavailable["content"]["application/json"]["schema"]
    assert schema["$ref"].endswith("/ErrorResponse")


def test_interactive_documentation_is_served(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200


def test_shutdown_marks_the_application_not_ready(app: FastAPI) -> None:
    with TestClient(app):
        assert app.state.ready is True

    assert app.state.ready is False

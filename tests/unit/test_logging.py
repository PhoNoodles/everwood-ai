import json
import logging
import threading
import warnings
from datetime import datetime

import pytest

from app.core.config import LogLevel
from app.core.logging import JsonFormatter, configure_logging


def _last_entry(output: str) -> dict[str, str]:
    entry: dict[str, str] = json.loads(output.strip().splitlines()[-1])
    return entry


def test_records_are_written_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(LogLevel.INFO, include_exception_messages=True)

    logging.getLogger("everwood.test").info("hello %s", "world")

    entry = _last_entry(capsys.readouterr().out)
    assert entry["level"] == "INFO"
    assert entry["logger"] == "everwood.test"
    assert entry["message"] == "hello world"
    assert datetime.fromisoformat(entry["timestamp"]).tzinfo is not None


def test_log_level_is_applied(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(LogLevel.WARNING, include_exception_messages=True)

    logging.getLogger("everwood.test").info("hidden")

    assert capsys.readouterr().out == ""


def test_configuring_twice_does_not_duplicate_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(LogLevel.INFO, include_exception_messages=True)
    configure_logging(LogLevel.INFO, include_exception_messages=True)

    logging.getLogger("everwood.test").info("once")

    assert len(capsys.readouterr().out.splitlines()) == 1
    root_handlers = logging.getLogger().handlers
    assert sum(isinstance(h.formatter, JsonFormatter) for h in root_handlers) == 1


@pytest.mark.parametrize("include_messages", [True, False])
def test_exception_messages_can_be_withheld(
    capsys: pytest.CaptureFixture[str], include_messages: bool
) -> None:
    configure_logging(LogLevel.INFO, include_exception_messages=include_messages)

    try:
        raise ValueError("customer-data")
    except ValueError:
        logging.getLogger("everwood.test").exception("failed")

    trace = _last_entry(capsys.readouterr().out)["exception"]
    assert "ValueError" in trace
    # The source line containing the literal also appears in the frames, so the
    # formatted "Type: message" pair is what distinguishes the two modes.
    assert ("ValueError: customer-data" in trace) is include_messages


@pytest.mark.parametrize(
    ("logger_name", "message", "arguments"),
    [
        ("uvicorn.error", RuntimeError("hunter2"), ()),
        ("uvicorn.error", "Error loading app: %s", (TypeError("hunter2"),)),
        ("asyncio", "Task exception was never retrieved\nfuture: hunter2", ()),
        ("library", "failed %(error)s", ({"error": OSError("hunter2")},)),
        ("library", "failed %s", ([OSError("hunter2")],)),
        ("library", "code %d", (OSError("hunter2"),)),
    ],
)
def test_exceptions_passed_as_text_are_redacted(
    capsys: pytest.CaptureFixture[str],
    logger_name: str,
    message: object,
    arguments: tuple[object, ...],
) -> None:
    configure_logging(LogLevel.INFO, include_exception_messages=False)

    logging.getLogger(logger_name).error(message, *arguments)

    assert "hunter2" not in capsys.readouterr().out


def test_thread_crashes_and_warnings_are_redacted(
    capsys: pytest.CaptureFixture[str],
) -> None:
    secret = "".join(["hunter", "2"])

    def crash() -> None:
        raise RuntimeError(secret)

    with warnings.catch_warnings():
        warnings.simplefilter("always")
        configure_logging(LogLevel.INFO, include_exception_messages=False)
        thread = threading.Thread(target=crash)
        thread.start()
        thread.join()
        warnings.warn(secret, stacklevel=1)

    captured = capsys.readouterr()
    assert "RuntimeError" in captured.out
    assert "UserWarning" in captured.out
    assert secret not in captured.out + captured.err


def test_other_root_handlers_are_removed_when_redacting() -> None:
    other = logging.StreamHandler()
    logging.getLogger().addHandler(other)

    configure_logging(LogLevel.INFO, include_exception_messages=False)

    assert other not in logging.getLogger().handlers


def test_access_log_omits_client_address_and_query_string(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(LogLevel.INFO, include_exception_messages=True)

    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d',
        "203.0.113.7:51000",
        "GET",
        "/health/live?token=secret",
        "1.1",
        200,
    )

    message = _last_entry(capsys.readouterr().out)["message"]
    assert message == '- - "GET /health/live HTTP/1.1" 200'


def test_access_records_with_an_unknown_layout_are_dropped(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(LogLevel.INFO, include_exception_messages=True)

    logging.getLogger("uvicorn.access").info("GET /?token=%s", "secret")

    assert capsys.readouterr().out == ""

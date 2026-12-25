"""JSON-lines logging to stdout, built on the standard library."""

import json
import logging
import sys
import threading
import traceback
import warnings
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, TextIO

from app.core.config import LogLevel

_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


def _without_exception_text(value: Any) -> Any:
    if isinstance(value, BaseException):
        return type(value).__name__
    if isinstance(value, dict):
        return {key: _without_exception_text(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return tuple(_without_exception_text(item) for item in value)
    if isinstance(value, list | set | frozenset):
        return [_without_exception_text(item) for item in value]
    return value


def _log_uncaught(
    exc_type: type[BaseException],
    exc: BaseException | None,
    trace: TracebackType | None,
) -> None:
    logging.getLogger(__name__).critical(
        "Uncaught exception",
        # Python may supply no instance, and not every type can be constructed.
        exc_info=(exc_type, exc if exc is not None else Exception(), trace),
    )


def _log_thread_failure(args: threading.ExceptHookArgs) -> None:
    if args.exc_type is not SystemExit:
        _log_uncaught(args.exc_type, args.exc_value, args.exc_traceback)


def _log_unraisable(args: sys.UnraisableHookArgs) -> None:
    _log_uncaught(args.exc_type, args.exc_value, args.exc_traceback)


def _log_warning(
    message: Warning | str,
    category: type[Warning],
    filename: str,
    lineno: int,
    file: TextIO | None = None,
    line: str | None = None,
) -> None:
    logging.getLogger("py.warnings").warning(
        "%s at %s:%d", category.__name__, filename, lineno
    )


def _redact_interpreter_output() -> None:
    """Route what Python would print itself to stderr through the formatter."""
    sys.excepthook = _log_uncaught
    sys.unraisablehook = _log_unraisable
    threading.excepthook = _log_thread_failure
    warnings.showwarning = _log_warning
    logging.raiseExceptions = False


class JsonFormatter(logging.Formatter):
    """Render each record as one JSON object per line."""

    def __init__(self, *, include_exception_messages: bool) -> None:
        super().__init__()
        self._include_exception_messages = include_exception_messages

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": self._message(record),
        }
        if record.name == "app.api.limits" and record.msg == "API request":
            for key in ("request_id", "route", "status", "elapsed_ms", "refusal"):
                entry[key] = getattr(record, key, None)
        if record.exc_info and record.exc_info[0] is not None:
            exc_type, exc, trace = record.exc_info
            entry["exception"] = self._format_traceback(exc_type, exc, trace)
        return json.dumps(entry)

    def _message(self, record: logging.LogRecord) -> str:
        if self._include_exception_messages:
            return record.getMessage()
        if record.name == "asyncio":
            # asyncio puts reprs of callbacks, tasks and exceptions in the text.
            return "asyncio reported an error; details withheld"
        # Libraries, Uvicorn included, also log exceptions as the message or as
        # arguments to it. Reduce those to their type names.
        message = str(_without_exception_text(record.msg))
        if not record.args:
            return message
        try:
            return str(message % _without_exception_text(record.args))
        except Exception:
            # logging would report this failure by printing the raw arguments.
            return message

    def _format_traceback(
        self,
        exc_type: type[BaseException],
        exc: BaseException | None,
        trace: TracebackType | None,
    ) -> str:
        if self._include_exception_messages:
            return "".join(traceback.format_exception(exc_type, exc, trace))
        # Exception messages often quote the data being processed, so only the
        # type and the code locations are logged.
        frames = "".join(traceback.format_tb(trace))
        return f"{frames}{exc_type.__name__}"


class RedactAccessLogFilter(logging.Filter):
    """Drop client addresses and query strings from Uvicorn access records."""

    def filter(self, record: logging.LogRecord) -> bool:
        # Uvicorn's arguments: client address, method, path, HTTP version, status.
        match record.args:
            case (_, method, str(path), version, status):
                record.args = ("-", method, path.partition("?")[0], version, status)
                return True
            case _:
                # An unknown layout cannot be redacted safely, so it is not logged.
                return False


def configure_logging(level: LogLevel, *, include_exception_messages: bool) -> None:
    """Send application and Uvicorn logs through one handler. Safe to call twice."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        JsonFormatter(include_exception_messages=include_exception_messages)
    )

    root = logging.getLogger()
    for existing in list(root.handlers):
        # When redacting, any other handler would print what this one withholds.
        if not include_exception_messages or isinstance(
            existing.formatter, JsonFormatter
        ):
            root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level.value)
    for name in ("httpx", "httpx2", "httpcore", "psycopg", "psycopg.pool", "pypdf"):
        logging.getLogger(name).setLevel(logging.CRITICAL + 1)

    for name in _UVICORN_LOGGERS:
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.setLevel(logging.NOTSET)
        logger.propagate = True

    access = logging.getLogger("uvicorn.access")
    access.filters = [
        f for f in access.filters if not isinstance(f, RedactAccessLogFilter)
    ]
    access.addFilter(RedactAccessLogFilter())

    if not include_exception_messages:
        _redact_interpreter_output()

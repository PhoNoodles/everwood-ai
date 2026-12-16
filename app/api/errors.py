"""One error envelope for every non-successful API response."""

from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.utils import is_body_allowed_for_status_code
from psycopg import OperationalError
from psycopg_pool import PoolTimeout
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.responses import Response

from app.providers.models import ModelError

# Validation error types whose messages can quote the submitted value.
_MESSAGES_QUOTING_INPUT = frozenset(
    {"assertion_error", "union_tag_invalid", "uuid_parsing", "value_error"}
)


class ErrorDetail(BaseModel):
    field: str
    message: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


def _error_response(
    status_code: int,
    message: str | None = None,
    *,
    code: str | None = None,
    details: list[ErrorDetail] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    try:
        status = HTTPStatus(status_code)
        default_code, default_message = status.name.lower(), status.phrase
    except ValueError:
        default_code, default_message = "error", "Error"

    body = ErrorResponse(
        error=ErrorBody(
            code=code or default_code,
            message=message or default_message,
            details=details,
        )
    )
    return JSONResponse(
        body.model_dump(mode="json"), status_code=status_code, headers=headers
    )


async def _handle_http_error(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)  # noqa: S101 - narrows the type for mypy
    headers = dict(exc.headers) if exc.headers else None
    if not is_body_allowed_for_status_code(exc.status_code):
        return Response(status_code=exc.status_code, headers=headers)
    # FastAPI allows any JSON value as `detail`; only text fits the envelope.
    detail: object = exc.detail
    message = detail if isinstance(detail, str) else None
    return _error_response(exc.status_code, message, headers=headers)


async def _handle_validation_error(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    # Submitted values are not echoed back. Field names, including unknown keys
    # chosen by the client, do appear in `field`.
    details = [
        ErrorDetail(
            field=".".join(str(part) for part in item["loc"]),
            message="Value is not valid"
            if item["type"] in _MESSAGES_QUOTING_INPUT
            else item["msg"],
        )
        for item in exc.errors()
    ]
    return _error_response(
        422, "Request validation failed", code="validation_error", details=details
    )


async def _handle_unexpected_error(_: Request, __: Exception) -> Response:
    # Starlette re-raises after this response, so the server logs the traceback.
    return _error_response(500)


async def _unavailable(_: Request, __: Exception) -> Response:
    return _error_response(503, "Service temporarily unavailable. Please try again.")


def register_error_handlers(app: FastAPI) -> None:
    for error in (ModelError, OperationalError, PoolTimeout):
        app.add_exception_handler(error, _unavailable)
    app.add_exception_handler(HTTPException, _handle_http_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(Exception, _handle_unexpected_error)

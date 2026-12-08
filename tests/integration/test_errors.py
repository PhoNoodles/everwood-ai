"""The error envelope, exercised through routes that exist only in these tests."""

from collections.abc import Iterator
from uuid import UUID

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient


@pytest.fixture
def error_client(app: FastAPI) -> Iterator[TestClient]:
    @app.get("/test/items/{item_id}")
    async def read_item(item_id: int) -> int:
        return item_id

    @app.get("/test/uuid/{item_id}")
    async def read_uuid(item_id: UUID) -> str:
        return str(item_id)

    @app.get("/test/status/{status_code}")
    async def raise_status(status_code: int) -> None:
        raise HTTPException(status_code, headers={"X-Test": "kept"})

    @app.get("/test/unknown-status")
    async def unknown_status() -> None:
        # Starlette needs an explicit detail for codes it does not know.
        raise HTTPException(599, detail="Upstream timeout")

    @app.get("/test/structured-detail")
    async def structured_detail() -> None:
        raise HTTPException(409, detail={"internal": "value"})

    @app.get("/test/crash")
    async def crash() -> None:
        raise RuntimeError("internal-secret")

    # Let the 500 response reach the test instead of re-raising the exception.
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_unknown_route(client: TestClient) -> None:
    response = client.get("/missing")

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Not Found", "details": None}
    }


def test_wrong_method_keeps_the_allow_header(client: TestClient) -> None:
    response = client.post("/health/live")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
    assert response.headers["allow"] == "GET"


def test_validation_error_does_not_echo_input(error_client: TestClient) -> None:
    response = error_client.get("/test/items/private-value")

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["message"] == "Request validation failed"
    assert [detail["field"] for detail in error["details"]] == ["path.item_id"]
    assert "private-value" not in response.text


def test_messages_that_quote_input_are_replaced(error_client: TestClient) -> None:
    response = error_client.get("/test/uuid/private-value")

    assert response.status_code == 422
    assert response.json()["error"]["details"] == [
        {"field": "path.item_id", "message": "Value is not valid"}
    ]


def test_http_exception_headers_are_preserved(error_client: TestClient) -> None:
    response = error_client.get("/test/status/403")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    assert response.headers["x-test"] == "kept"


def test_non_standard_status_code(error_client: TestClient) -> None:
    response = error_client.get("/test/unknown-status")

    assert response.status_code == 599
    assert response.json()["error"] == {
        "code": "error",
        "message": "Upstream timeout",
        "details": None,
    }


def test_bodyless_status_has_no_body(error_client: TestClient) -> None:
    response = error_client.get("/test/status/304")

    assert response.status_code == 304
    assert response.content == b""


def test_non_text_detail_is_not_exposed(error_client: TestClient) -> None:
    response = error_client.get("/test/structured-detail")

    assert response.json()["error"]["message"] == "Conflict"
    assert "internal" not in response.text


def test_unexpected_error_is_generic(error_client: TestClient) -> None:
    response = error_client.get("/test/crash")

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "internal_server_error",
            "message": "Internal Server Error",
            "details": None,
        }
    }
    assert "internal-secret" not in response.text

import asyncio
import json
from collections.abc import Callable

import httpx
import pytest

from app.providers.ollama import (
    OllamaClient,
    OllamaResponseError,
    OllamaTimeoutError,
    OllamaUnavailableError,
)


def create_ollama_client(client: httpx.AsyncClient) -> OllamaClient:
    return OllamaClient(
        base_url="http://localhost:11434",
        model="test-model",
        client=client,
        num_ctx=4096,
        num_predict=512,
        keep_alive="30m",
        think=False,
    )


def mock_status_error(
    request: httpx.Request,
) -> httpx.Response:
    return httpx.Response(
        status_code=404,
        json={"error": "Model not found"},
    )


def mock_timeout_error(
    request: httpx.Request,
) -> httpx.Response:
    raise httpx.ReadTimeout(
        "Program took too long",
        request=request,
    )


def mock_connection_error(
    request: httpx.Request,
) -> httpx.Response:
    raise httpx.ConnectError(
        "Connection refused",
        request=request,
    )


def mock_handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        status_code=200,
        json={
            "model": "test-model",
            "message": {
                "role": "assistant",
                "content": "Hello from the test",
            },
            "done": True,
        },
    )


def test_generate_answer_success() -> None:
    async def run() -> None:
        transport = httpx.MockTransport(mock_handler)

        async with httpx.AsyncClient(transport=transport) as client:
            ollama_client = create_ollama_client(client)

            answer = await ollama_client.generate_answer("Hello")

            assert answer == "Hello from the test"

    asyncio.run(run())


def mock_invalid_handler(
    request: httpx.Request,
) -> httpx.Response:
    return httpx.Response(
        status_code=200,
        json={
            "model": "test-model",
            "done": True,
        },
    )


@pytest.mark.parametrize(
    ("handler", "expected_error", "expected_message"),
    [
        (
            mock_connection_error,
            OllamaUnavailableError,
            "Ollama is unavailable",
        ),
        (
            mock_timeout_error,
            OllamaTimeoutError,
            "Ollama request timed out",
        ),
        (
            mock_status_error,
            OllamaResponseError,
            "Ollama returned HTTP 404",
        ),
        (
            mock_invalid_handler,
            OllamaResponseError,
            "Ollama returned an invalid response",
        ),
    ],
)
def test_generate_answer_errors(
    handler: Callable[[httpx.Request], httpx.Response],
    expected_error: type[Exception],
    expected_message: str,
) -> None:
    async def run() -> None:
        transport = httpx.MockTransport(handler)

        async with httpx.AsyncClient(transport=transport) as client:
            ollama_client = create_ollama_client(client)

            with pytest.raises(
                expected_error,
                match=expected_message,
            ):
                await ollama_client.generate_answer("Hello")

    asyncio.run(run())


@pytest.mark.parametrize(
    ("system", "expected"),
    [("Answer from sources.", 0), ("", None)],
)
def test_only_grounded_answers_use_a_fixed_temperature(
    system: str, expected: int | None
) -> None:
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["options"])
        return mock_handler(request)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            await create_ollama_client(client).generate_answer("Hello", system=system)

    asyncio.run(run())
    assert sent[0].get("temperature") == expected
    assert sent[0]["num_ctx"] == 4096

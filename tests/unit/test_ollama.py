import asyncio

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


def test_generate_answer_status_error() -> None:
    async def run() -> None:
        transport = httpx.MockTransport(mock_status_error)

        async with httpx.AsyncClient(transport=transport) as client:
            ollama_client = create_ollama_client(client)

            with pytest.raises(OllamaResponseError, match="Ollama returned HTTP 404"):
                await ollama_client.generate_answer("Hello")

    asyncio.run(run())


def mock_timeout_error(
    request: httpx.Request,
) -> httpx.Response:
    raise httpx.ReadTimeout(
        "Program took too long",
        request=request,
    )


def test_generate_answer_timeout() -> None:
    async def run() -> None:
        transport = httpx.MockTransport(mock_timeout_error)

        async with httpx.AsyncClient(transport=transport) as client:
            ollama_client = create_ollama_client(client)

            with pytest.raises(OllamaTimeoutError):
                await ollama_client.generate_answer("Hello")

    asyncio.run(run())


def mock_connection_error(
    request: httpx.Request,
) -> httpx.Response:
    raise httpx.ConnectError(
        "Connection refused",
        request=request,
    )


def test_generate_answer_connection_error() -> None:
    async def run() -> None:
        transport = httpx.MockTransport(mock_connection_error)

        async with httpx.AsyncClient(transport=transport) as client:
            ollama_client = create_ollama_client(client)

            with pytest.raises(OllamaUnavailableError):
                await ollama_client.generate_answer("Hello")

    asyncio.run(run())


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


def test_generate_answer_invalid_response() -> None:
    async def run() -> None:
        transport = httpx.MockTransport(mock_invalid_handler)

        async with httpx.AsyncClient(transport=transport) as client:
            ollama_client = create_ollama_client(client)

            with pytest.raises(OllamaResponseError):
                await ollama_client.generate_answer("Hello")

    asyncio.run(run())

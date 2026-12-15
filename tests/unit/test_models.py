import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.providers.models import ModelError, Models, Space


@pytest.mark.parametrize("invalid", [True, False])
def test_embedding_contract(invalid: bool) -> None:
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(json.loads(req.content))
        if len(calls) == 1:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(
            200, json={"embeddings": [{"values": [1] * (1 if invalid else 768)}]}
        )

    async def run() -> None:
        s = Settings(
            hosted_synthetic=True, gemini_key=SecretStr("test"), embedding_rpm=6000
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            encoder = Models(s, client).encoder(Space.configured(s))
            if invalid:
                with pytest.raises(ModelError):
                    await encoder.embed_query("example")
            else:
                assert len(await encoder.embed_query("example")) == 768
                await encoder.embed_documents(["example"])
                assert "title: none" in str(calls[-1])
            assert "question answering" in str(calls[1])

    asyncio.run(run())


def test_groq_contract() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path.endswith("/chat/completions")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 6, "completion_tokens": 1},
            },
        )

    async def run() -> None:
        s = Settings(hosted_synthetic=True, groq_key=SecretStr("test"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            models = Models(s, client)
            assert await models.answer("json", "question") == "{}"
            assert models.generation.metrics["input_tokens"] == 6

    asyncio.run(run())

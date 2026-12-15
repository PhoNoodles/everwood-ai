"""Real tenant boundaries, mocked provider transports, one reused HTTP client."""

import asyncio
import hashlib
import json

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.main import create_app
from app.providers.models import Models
from app.providers.ollama import OllamaClient
from checks.setup_db import dsn
from checks.test_workflow import business, create, drain, fake, settings, upload


@pytest.mark.parametrize("provider", ["ollama", "groq"])
def test_independent_requests(provider):
    admin, customer = business()
    s = settings().model_copy(
        update={
            "generation_provider": provider,
            "generation_rpm": 60000,
            "hosted_synthetic": True,
            "groq_key": SecretStr("mock"),
        }
    )
    questions = []
    prompts = []

    def respond(request):
        body = json.loads(request.content)
        if request.url.path == "/api/embed":
            questions.append(body["input"])
            return fake(request)
        messages = body["messages"]
        assert [m["role"] for m in messages] == ["system", "user"]
        prompts.append(json.loads(messages[1]["content"]))
        text = prompts[-1]["sources"][0]["text"]
        message = {
            "role": "assistant",
            "content": json.dumps(
                {
                    "answer": text,
                    "status": "answered",
                    "evidence": [{"source": 1, "quote": text}],
                }
            ),
        }
        if provider == "groq":
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": message, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 4},
                },
            )
        return httpx.Response(
            200, json={"done": True, "model": "mock", "message": message}
        )

    with TestClient(
        create_app(s), backend_options={"loop_factory": asyncio.SelectorEventLoop}
    ) as api:
        transport = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        local = OllamaClient(
            "http://localhost", "mock", transport, 4096, 512, "1m", False
        )
        api.app.state.models = Models(s, transport, local)
        first, second = create(api, admin), create(api, admin)
        for base, source in [
            (first, "Returns take five days."),
            (second, "Pickup is free."),
        ]:
            item = upload(api, base, admin, source.encode(), {"publish": True}).json()
            drain(item["version_id"])

        for field in (
            "messages",
            "history",
            "conversation_id",
            "session_id",
            "summary",
            "previous_response_id",
        ):
            r = api.post(
                first + "/chat",
                headers=customer,
                json={"question": "Returns?", field: "old"},
            )
            assert r.status_code == 422
        assert not questions
        assert not prompts

        def ask(base, question):
            r = api.post(base + "/chat", headers=customer, json={"question": question})
            assert r.status_code == 200
            assert "no-store" in r.headers["cache-control"]
            return r.json()

        initial = "How long do returns take?"
        current = "How much is pickup?"
        fragment = "How long does it take?"
        assert ask(first, initial)["sources"][0]["quote"] == "Returns take five days."
        result = ask(first, fragment)
        assert result["status"] == "insufficient"
        assert not result["sources"]
        assert "restate" in result["answer"]
        assert ask(second, current)["sources"][0]["quote"] == "Pickup is free."
        assert questions == [[initial], [fragment], [current]]
        assert len(prompts) == 2
        assert prompts[-1] == {
            "question": current,
            "sources": [{"source": 1, "text": "Pickup is free."}],
        }

        digest = hashlib.sha256(
            customer["Authorization"].split()[1].encode()
        ).hexdigest()
        with psycopg.connect(dsn()) as db:
            db.execute(
                "update rag.credentials set revoked=true where digest=%s", (digest,)
            )
        for question in (fragment, current):
            r = api.post(
                second + "/chat", headers=customer, json={"question": question}
            )
            assert r.status_code == 403
        assert len(questions) == 3
        assert len(prompts) == 2
        api.portal.call(transport.aclose)

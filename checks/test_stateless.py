"""Real tenant boundaries, mocked provider transports, one reused HTTP client."""

import asyncio
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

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


def test_early_clarification_still_checks_access(monkeypatch):
    s = settings().model_copy(update={"early_clarification": True})
    admin, customer = business()

    async def unexpected(*args):
        pytest.fail("Clarification should skip ranking")

    monkeypatch.setattr("app.api.v1.search.retrieve", unexpected)
    with TestClient(
        create_app(s), backend_options={"loop_factory": asyncio.SelectorEventLoop}
    ) as api:
        public = create(api, admin)
        private = create(api, admin, "internal")
        foreign = create(api, business()[0])
        body = {"question": "How long does it take?"}
        for base in (private, foreign):
            assert (
                api.post(base + "/chat", headers=customer, json=body).status_code == 404
            )
        assert api.post(public + "/chat", json=body).status_code == 401
        result = api.post(public + "/chat", headers=customer, json=body)
        assert "restate" in result.json()["answer"]
        rows = api.get("/api/v1/usage", headers=admin).json()["usage"]
        assert not any(r["kind"] == "inference" for r in rows)
        assert any(r["operation"] == "chat" and r["state"] == "ok" for r in rows)


def test_concurrent_withdrawal_is_scoped():
    s = settings().model_copy(update={"generation_rpm": 60000})
    both_started = Event()
    release = asyncio.Event()
    seen = {}
    facts = {"Alder": "Alder closes at 5 PM.", "Birch": "Birch closes at 9 PM."}

    async def respond(request):
        if request.url.path == "/api/embed":
            return fake(request)
        messages = json.loads(request.content)["messages"]
        prompt = json.loads(messages[-1]["content"])
        text = prompt["sources"][0]["text"]
        seen[prompt["question"]] = prompt["sources"]
        if len(seen) == 2:
            both_started.set()
        await asyncio.wait_for(release.wait(), timeout=15)
        draft = {
            "status": "answered",
            "answer": text,
            "evidence": [{"source": 1, "quote": text}],
        }
        return httpx.Response(
            200,
            json={
                "done": True,
                "model": "mock",
                "message": {"role": "assistant", "content": json.dumps(draft)},
                "prompt_eval_count": 12,
                "eval_count": 4 if text == facts["Alder"] else 6,
            },
        )

    with TestClient(
        create_app(s), backend_options={"loop_factory": asyncio.SelectorEventLoop}
    ) as api:
        transport = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        local = OllamaClient(
            "http://localhost", "mock", transport, 4096, 512, "1m", False
        )
        api.app.state.models = Models(s, transport, local)
        businesses = {}
        for name, text in facts.items():
            admin, customer = business()
            base = create(api, admin)
            item = upload(api, base, admin, text.encode(), {"publish": True}).json()
            drain(item["version_id"])
            businesses[name] = (admin, customer, base, item["document_id"])

        def ask(name):
            _, customer, base, _ = businesses[name]
            return api.post(
                base + "/chat",
                headers=customer,
                json={"question": f"When does {name} close?"},
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            alder, birch = [pool.submit(ask, name) for name in facts]
            try:
                assert both_started.wait(timeout=10)
                admin, _, base, doc = businesses["Alder"]
                assert api.delete(base + "/documents/" + doc, headers=admin).is_success
            finally:
                api.portal.call(release.set)
            withdrawn = alder.result()
            retained = birch.result()
        api.portal.call(transport.aclose)
        assert seen == {
            f"When does {name} close?": [{"source": 1, "text": text}]
            for name, text in facts.items()
        }
        assert withdrawn.status_code == 200
        assert withdrawn.json()["status"] == "insufficient"
        assert withdrawn.json()["sources"] == []
        assert "5 PM" not in withdrawn.text
        assert retained.status_code == 200
        assert retained.json()["answer"] == facts["Birch"]
        assert retained.json()["sources"][0]["document"] == businesses["Birch"][3]
        for name, expected in (("Alder", 4), ("Birch", 6)):
            report = api.get("/api/v1/usage", headers=businesses[name][0]).json()[
                "usage"
            ]
            assert [
                r["measured_output_tokens"]
                for r in report
                if r["operation"] == "generate"
            ] == [expected]

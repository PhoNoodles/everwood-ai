"""Exact reuse with real SQL and deterministic provider responses."""

import asyncio
import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.models import Models
from app.providers.ollama import OllamaClient
from checks.setup_db import dsn
from checks.test_workflow import business, create, drain, fake, settings, upload

QUESTION = "What is the pickup fee?"
MODES = ("embedding", "retrieval", "answer")


@pytest.fixture
def rig(request):
    with replica(request.param) as instance:
        yield instance


@contextmanager
def replica(mode, *, generation_delay=0, **overrides):
    config = settings().model_copy(
        update={"generation_rpm": 60000, "cache_mode": mode, **overrides}
    )
    calls = Counter()
    started = Event()
    release = asyncio.Event()
    pause = []

    async def handler(req):
        route = req.url.path
        calls[route] += 1
        if route in pause:
            started.set()
            await asyncio.wait_for(release.wait(), timeout=15)
        if route == "/api/embed":
            return fake(req)
        if generation_delay:
            await asyncio.sleep(generation_delay)
        payload = json.loads(json.loads(req.content)["messages"][-1]["content"])
        text = payload["sources"][0]["text"]
        draft = {
            "status": "answered",
            "answer": text,
            "evidence": [{"source": 1, "quote": text}],
        }
        return httpx.Response(
            200,
            json={
                "model": "test",
                "done": True,
                "message": {"role": "assistant", "content": json.dumps(draft)},
            },
        )

    with TestClient(
        create_app(config), backend_options={"loop_factory": asyncio.SelectorEventLoop}
    ) as api:
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        local = OllamaClient("http://localhost", "test", http, 4096, 512, "1m", False)
        api.app.state.models = Models(config, http, local)
        yield api, calls, pause, started, release
        api.portal.call(http.aclose)
    assert not api.app.state.cache.entries


def publish(api, base, admin, price, doc=None):
    params = {"document": doc} if doc else {"publish": True}
    row = upload(api, base, admin, f"Pickup costs ${price}.".encode(), params).json()
    drain(row["version_id"])
    return row


def ask(api, base, key, **kwargs):
    r = api.post(base + "/chat", headers=key, json={"question": QUESTION, **kwargs})
    assert r.status_code == 200
    return r.json()


def revision(base):
    with psycopg.connect(dsn()) as db:
        return db.execute(
            "select revision from knowledge_bases where id=%s", (base.split("/")[-1],)
        ).fetchone()[0]


def test_independent_replicas_see_committed_changes():
    admin, user = business()
    with replica("answer") as left, replica("answer") as right:
        writer, reader = left[0], right[0]
        assert writer.app.state.pool is not reader.app.state.pool
        base = create(writer, admin)
        doc = publish(writer, base, admin, 5)["document_id"]
        for api in (writer, reader):
            for _ in range(2):
                assert ask(api, base, user)["answer"] == "Pickup costs $5."
            assert api.app.state.cache.hits == 1
        assert left[1]["/api/chat"] == right[1]["/api/chat"] == 1
        updated = publish(writer, base, admin, 8, doc)
        for api in (reader, writer):
            answer = ask(api, base, user)
            assert answer["answer"] == "Pickup costs $8."
            assert answer["sources"][0]["version"] == updated["version_id"]
            assert api.app.state.cache.hits == 1
        assert writer.patch(base + "?active=false", headers=admin).is_success
        blocked = reader.post(base + "/chat", headers=user, json={"question": QUESTION})
        assert blocked.status_code == 404
        assert writer.patch(base + "?active=true", headers=admin).is_success
        assert ask(reader, base, user)["answer"] == "Pickup costs $8."
        assert right[1]["/api/chat"] == 3
        assert writer.delete(base + "/documents/" + doc, headers=admin).is_success
        assert ask(reader, base, user)["sources"] == []
        assert right[1]["/api/chat"] == 3
    with replica("answer") as restarted:
        assert restarted[0].app.state.cache.size == 0
        assert ask(restarted[0], base, user)["sources"] == []
        assert restarted[1]["/api/chat"] == 0


@pytest.mark.parametrize("rig", ["retrieval", "answer"], indirect=True)
def test_revision_rollback_configuration_and_revocation(rig):
    api, _, *_ = rig
    admin, user = business()
    base = create(api, admin)
    publish(api, base, admin, 5)
    answer = ask(api, base, user)
    initial = revision(base)
    with psycopg.connect(dsn()) as db:
        db.execute(
            "update knowledge_bases set is_active=false where id=%s",
            (base.split("/")[-1],),
        )
        assert revision(base) == initial
        db.rollback()
    assert revision(base) == initial
    assert ask(api, base, user) == answer
    assert api.app.state.cache.hits == 1
    assert api.put(base + "/retrieval", headers=admin, json={"k": 1}).is_success
    assert revision(base) > initial
    assert ask(api, base, user) == answer
    assert api.app.state.cache.hits == 1
    digest = hashlib.sha256(user["Authorization"].split()[1].encode()).hexdigest()
    with psycopg.connect(dsn()) as db:
        db.execute("update rag.credentials set revoked=true where digest=%s", (digest,))
    assert (
        api.post(base + "/chat", headers=user, json={"question": QUESTION}).status_code
        == 403
    )
    assert api.app.state.cache.hits == 1


@pytest.mark.parametrize("rig", MODES, indirect=True)
def test_boundaries_and_lifecycle(rig):
    api, calls, *_ = rig
    cache = api.app.state.cache
    admin, user = business()
    other, foreign = business()
    a, b, c = create(api, admin), create(api, other), create(api, admin)
    original = publish(api, a, admin, 5)
    doc = original["document_id"]
    publish(api, b, other, 7)
    publish(api, c, admin, 9)
    first = ask(api, a, user)
    assert first["answer"] == "Pickup costs $5."
    assert ask(api, a, user) == first
    assert cache.hits == 1
    assert calls["/api/embed"] == 1
    assert calls["/api/chat"] == (1 if cache.mode == "answer" else 2)
    assert ask(api, b, foreign)["answer"] == "Pickup costs $7."
    assert ask(api, c, user)["answer"] == "Pickup costs $9."
    assert ask(api, a, admin) == first
    assert cache.hits == 1
    assert (
        api.post(a + "/chat", headers=foreign, json={"question": QUESTION}).status_code
        == 404
    )
    assert ask(api, a, user, k=1) == first
    assert cache.hits == (2 if cache.mode == "embedding" else 1)
    assert ask(api, a, user, question=QUESTION.lower()) == first
    assert calls["/api/embed"] == (5 if cache.mode == "embedding" else 6)
    old = revision(a)
    updated = publish(api, a, admin, 11, doc)
    assert revision(a) > old
    assert ask(api, a, user)["sources"][0]["version"] == updated["version_id"]
    url = a + "/documents/" + doc
    assert api.patch(url + "?published=false", headers=admin).is_success
    assert ask(api, a, user)["sources"] == []
    assert api.patch(url + "?published=true", headers=admin).is_success
    assert ask(api, a, user)["answer"] == "Pickup costs $11."
    assert api.delete(url, headers=admin).is_success
    assert ask(api, a, user)["sources"] == []
    assert ask(api, a, user)["status"] == "insufficient"
    assert api.post(url + "/restore", headers=admin).is_success
    assert ask(api, a, user)["sources"] == []
    assert ask(api, b, foreign)["answer"] == "Pickup costs $7."


@pytest.mark.parametrize("rig", MODES, indirect=True)
def test_warm_request_charged_and_private(rig):
    api, _, *_ = rig
    admin, user = business()
    base = create(api, admin)
    publish(api, base, admin, 5)
    assert ask(api, base, user)["status"] == "answered"
    cache = api.app.state.cache
    for key, entry in cache.entries.items():
        assert len(key) == 32
        assert QUESTION.encode() not in key + entry.data
        assert user["Authorization"].encode() not in key + entry.data
        if cache.mode != "answer":
            assert b"Pickup costs" not in entry.data
    with psycopg.connect(dsn()) as db:
        db.execute(
            """update rag.limits set api_daily=1 where tenant_id=(
            select tenant_id from knowledge_bases where id=%s)""",
            (base.split("/")[-1],),
        )
    limited = api.post(base + "/chat", headers=user, json={"question": QUESTION})
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) > 0
    assert cache.hits == 0


@pytest.mark.parametrize("rig", ["answer"], indirect=True)
def test_never_reuse_clarifications_or_empty_results(rig):
    api, _, *_ = rig
    admin, user = business()
    base = create(api, admin)
    assert ask(api, base, user)["status"] == "insufficient"
    publish(api, base, admin, 5)
    assert "restate" in ask(api, base, user, question="How much is it?")["answer"]
    assert not api.app.state.cache.entries
    assert ask(api, base, user)["status"] == "answered"
    assert len(api.app.state.cache.entries) == 1


@pytest.mark.parametrize("rig", MODES, indirect=True)
def test_cutover_and_rollback(rig):
    api, calls, *_ = rig
    admin, user = business()
    base = create(api, admin)
    item = publish(api, base, admin, 5)
    first = ask(api, base, user)
    before = revision(base)
    url = base + "/migration"
    target = {
        "provider": "ollama",
        "model": "fixture",
        "dimensions": 3,
        "revision": "a",
    }
    model = api.post(url, headers=admin, json=target).json()["target_id"]
    drain(item["version_id"])
    assert revision(base) == before
    assert ask(api, base, user) == first
    body = {
        "expected": model,
        "probes": [{"question": QUESTION, "document": item["document_id"]}],
    }
    for rollback in (False, True):
        result = api.post(url + "/switch", headers=admin, json=body)
        assert result.status_code == 200
        assert revision(base) > before
        before = revision(base)
        count = calls["/api/embed"]
        assert ask(api, base, user) == first
        reuse = rollback and api.app.state.cache.mode == "embedding"
        assert calls["/api/embed"] == count + int(not reuse)
        body.update(expected=result.json()["previous_id"], rollback=True)


@pytest.mark.parametrize(
    ("rig", "stage"),
    [("retrieval", "/api/embed"), ("answer", "/api/chat")],
    indirect=["rig"],
)
def test_publication_during_request(rig, stage):
    api, _, pause, started, release = rig
    admin, user = business()
    base = create(api, admin)
    publish(api, base, admin, 5)
    pause.append(stage)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(ask, api, base, user)
        try:
            assert started.wait(timeout=10)
            # Publish a second document. The original citation is still authorized.
            publish(api, base, admin, 1)
        finally:
            api.portal.call(release.set)
        assert pending.result()["sources"] == []
    assert api.app.state.cache.stats()["entries"] == 0
    assert ask(api, base, user)["answer"] == "Pickup costs $1."


@pytest.mark.parametrize("rig", ["answer", "retrieval"], indirect=True)
def test_hit_rechecks_visibility(rig, monkeypatch):
    api, _, *_ = rig
    admin, user = business()
    base = create(api, admin)
    doc = publish(api, base, admin, 5)["document_id"]
    assert ask(api, base, user)["sources"]
    from app.api.v1 import search

    original = search.resolve
    started = Event()
    release = asyncio.Event()

    async def delayed(*args):
        snapshot = await original(*args)
        started.set()
        await asyncio.wait_for(release.wait(), timeout=15)
        return snapshot

    monkeypatch.setattr(search, "resolve", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(ask, api, base, user)
        try:
            assert started.wait(timeout=10)
            assert api.delete(base + "/documents/" + doc, headers=admin).is_success
        finally:
            api.portal.call(release.set)
        assert pending.result()["sources"] == []
    assert api.app.state.cache.hits == 0
    assert not api.app.state.cache.entries

import asyncio
import hashlib
from secrets import token_hex
from uuid import uuid4

import psycopg
import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app
from checks.setup_db import dsn


def settings(role="everwood_api"):
    return Settings(
        storage_url=None,
        storage_key=None,
        storage_jwt=None,
        hosted_synthetic=False,
        database_url=SecretStr(dotenv_values(".env.mvp-test")[role]),
        embedding_provider="ollama",
        embedding_model="all-minilm:latest",
        dimensions=384,
        generation_provider="ollama",
        embedding_rpm=600000,
    )


def business():
    with psycopg.connect(dsn()) as db:
        tenant = uuid4()
        db.execute("insert into tenants(id,name) values(%s,'Synthetic')", (tenant,))
        keys = []
        for admin in (True, False):
            key = token_hex(32)
            db.execute(
                "insert into rag.credentials(digest,tenant_id,admin) values(%s,%s,%s)",
                (hashlib.sha256(key.encode()).hexdigest(), tenant, admin),
            )
            keys.append({"Authorization": "Bearer " + key})
        return keys


@pytest.fixture
def api():
    with TestClient(
        create_app(settings()),
        backend_options={"loop_factory": asyncio.SelectorEventLoop},
    ) as client:
        yield client


def create(api, admin, audience="customer"):
    result = api.post(
        "/api/v1/bases",
        headers=admin,
        json={"name": str(uuid4()), "audience": audience},
    )
    assert result.status_code == 201
    return "/api/v1/bases/" + result.json()["id"]


def test_isolation(api):
    admin, customer = business()
    other, _ = business()
    create(api, admin)
    internal = create(api, admin, "internal")
    url = "/api/v1/bases"
    assert len(api.get(url, headers=admin).json()) == 2
    assert len(api.get(url, headers=customer).json()) == 1
    assert api.get(url, headers=other).json() == []
    assert api.patch(internal + "?active=false", headers=other).status_code == 404
    assert api.patch(internal + "?active=false", headers=customer).status_code == 403
    assert api.get(url).status_code == 401


def upload(api, base, admin, data=b"Refund in five days", params=None):
    return api.post(
        base + "/documents",
        headers={**admin, "Content-Type": "text/plain", "X-Filename": "test.txt"},
        content=data,
        params=params,
    )


def test_upload(api):
    admin, customer = business()
    base = create(api, admin)
    assert upload(api, base, customer).status_code == 403
    assert upload(api, base, business()[0]).status_code == 404
    assert upload(api, base, admin, b"\x00").status_code == 415
    first = upload(api, base, admin)
    assert first.status_code == 202
    assert upload(api, base, admin).json()["duplicate"]
    assert api.get(base + "/documents", headers=admin).json()[0]["state"] == "queued"


def fake(request):
    import json

    import httpx

    body = json.loads(request.content)
    return httpx.Response(
        200,
        json={
            "embeddings": [
                [1.0] + [0.0] * (body["dimensions"] - 1) for _ in body["input"]
            ]
        },
    )


async def process(version, recover=False, handler=fake):
    import httpx

    from app.providers.models import Models
    from app.repositories.database import database
    from app.worker import LostLease, Worker

    s = settings("everwood_worker")
    async with (
        database(s, "everwood_worker") as pool,
        httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client,
    ):
        worker = Worker(pool, Models(s, client))
        if recover:
            jobs = await asyncio.gather(worker.claim(version), worker.claim(version))
            assert jobs.count(None) == 1
            old = next(j for j in jobs if j)
            async with pool.connection() as db:
                await db.execute(
                    "update rag.jobs set available_at=now() where id=%s", (old["id"],)
                )
            assert await worker.step(version)
            with pytest.raises(LostLease):
                await worker.fail(old)
        for _ in range(10):
            if not await worker.step(version):
                return
        pytest.fail("Work did not converge")


def drain(version, recover=False):
    asyncio.run(process(version, recover), loop_factory=asyncio.SelectorEventLoop)


def test_lease(api):
    admin, _ = business()
    base = create(api, admin)
    first = upload(api, base, admin, b"x " * 4000, {"publish": True}).json()
    drain(first["version_id"], True)
    result = api.get(base + "/documents", headers=admin).json()[0]
    assert result["completed"] == result["total"] > 8
    assert result["is_published"]
    new = upload(
        api, base, admin, b"Changed", {"document": first["document_id"]}
    ).json()
    assert (
        api.get(base + "/documents", headers=admin).json()[0]["active_version_id"]
        == first["version_id"]
    )
    drain(new["version_id"])
    assert (
        api.get(base + "/documents", headers=admin).json()[0]["active_version_id"]
        == new["version_id"]
    )


def test_retrieval(api):
    import httpx

    from app.providers.models import Models

    admin, customer = business()
    other, _ = business()
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return fake(request)

    async def inject():
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        api.app.state.models = Models(settings(), client)

    api.portal.call(inject)
    for audience in ("customer", "internal"):
        base = create(api, admin, audience)
        url = base + "/search"
        q = {"question": "refund", "k": 1}
        uploaded = upload(api, base, admin, params={"publish": True}).json()
        drain(uploaded["version_id"])
        before = len(calls)
        assert api.post(url, headers=other, json=q).status_code == 404
        assert len(calls) == before
        result = api.post(url, headers=customer, json=q)
        if audience == "internal":
            assert result.status_code == 404
            assert len(calls) == before
        else:
            assert result.json()[0]["version"] == uploaded["version_id"]
        assert (
            api.post(url, headers=admin, json=q).json()[0]["body"]
            == "Refund in five days"
        )
        api.patch(
            base + "/documents/" + uploaded["document_id"] + "?published=false",
            headers=admin,
        )
        assert api.post(url, headers=admin, json=q).json() == []


def test_grounded_pdf(api):
    import json

    import httpx

    from app.grounding import verify
    from app.providers.models import Models
    from app.providers.ollama import OllamaClient
    from app.repositories.retrieval import Hit
    from checks.pdf import example_pdf

    admin, customer = business()
    base = create(api, admin)
    result = api.post(
        base + "/documents?publish=true",
        content=example_pdf(),
        headers={
            **admin,
            "Content-Type": "application/pdf",
            "X-Filename": "manual.pdf",
        },
    )
    drain(result.json()["version_id"])

    def handler(request):
        if request.url.path == "/api/embed":
            return fake(request)
        assert "Refund in five days" in request.content.decode()
        return httpx.Response(
            200,
            json={
                "model": "test",
                "done": True,
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "status": "answered",
                            "answer": "Five days.",
                            "evidence": [{"source": 1, "quote": "Refund in five days"}],
                        }
                    ),
                },
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    local = OllamaClient("http://localhost", "test", client, 4096, 512, "1m", False)
    api.app.state.models = Models(settings(), client, local)
    q = {"question": "When will the refund arrive?"}
    answer = api.post(base + "/chat", headers=customer, json=q).json()
    assert answer["status"] == "answered"
    assert answer["sources"][0]["page"] == 1
    assert api.post(base + "/chat", headers=business()[1], json=q).status_code == 404
    hits = [
        Hit.model_validate(r)
        for r in api.post(base + "/search", headers=customer, json=q).json()
    ]
    for source, quote, claim in [
        (2, "Refund", "ok"),
        (1, "fake", "ok"),
        (1, "Refund", "$100"),
    ]:
        raw = json.dumps(
            {
                "status": "answered",
                "answer": claim,
                "evidence": [{"source": source, "quote": quote}],
            }
        )
        assert verify(raw, hits).status == "insufficient"


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
def test_rank(api, mode):
    import httpx

    from app.providers.models import Models

    admin, customer = business()
    api.app.state.models = Models(
        settings(), httpx.AsyncClient(transport=httpx.MockTransport(fake))
    )
    base = create(api, admin)
    for text in (b"Use XR-102 for replacement", b"Basic refund"):
        drain(upload(api, base, admin, text, {"publish": True}).json()["version_id"])
    assert (
        api.put(
            base + "/retrieval", headers=admin, json={"mode": mode, "rerank": True}
        ).status_code
        == 200
    )
    hits = api.post(
        base + "/search", headers=customer, json={"question": "XR-102"}
    ).json()
    assert "XR-102" in hits[0]["body"]
    assert len({h["chunk"] for h in hits}) == len(hits)
    if mode == "keyword":
        assert len(hits) == 1


def test_model_migration(api):
    import httpx

    from app.providers.models import Models

    admin, customer = business()
    api.app.state.models = Models(
        settings(), httpx.AsyncClient(transport=httpx.MockTransport(fake))
    )
    base = create(api, admin)
    url = base + "/migration"
    first = upload(api, base, admin, params={"publish": True}).json()
    drain(first["version_id"])
    target = {
        "provider": "ollama",
        "model": "synthetic",
        "dimensions": 3,
        "revision": "test",
    }
    assert api.post(url, headers=customer, json=target).status_code == 403
    assert api.post(url, headers=business()[0], json=target).status_code == 404
    model = api.post(url, headers=admin, json=target).json()["target_id"]
    body = {
        "expected": model,
        "probes": [{"question": "refund", "document": first["document_id"]}],
    }
    assert api.post(url + "/switch", headers=admin, json=body).status_code == 409
    assert api.post(
        base + "/search", headers=customer, json={"question": "refund"}
    ).json()
    drain(first["version_id"])
    update = upload(
        api, base, admin, b"Refund next week", {"document": first["document_id"]}
    ).json()
    assert api.post(url + "/switch", headers=admin, json=body).status_code == 409
    drain(update["version_id"])
    bad = {
        "expected": model,
        "probes": [{"question": "refund", "document": str(uuid4())}],
    }
    assert api.post(url + "/switch", headers=admin, json=bad).status_code == 409
    result = api.post(url + "/switch", headers=admin, json=body).json()
    assert result["model_id"] == model
    body.update(expected=result["previous_id"], rollback=True)
    assert (
        api.post(url + "/switch", headers=admin, json=body).json()["model_id"]
        == body["expected"]
    )


def test_security_controls(api):
    admin, customer = business()
    other, _ = business()
    base = create(api, admin)
    metrics = "/api/v1/metrics"
    assert api.get(metrics, headers=customer).status_code == 403
    assert (
        api.post(
            "/api/v1/chat", headers=customer, json={"request_message": "hi"}
        ).status_code
        == 403
    )
    assert api.get("/health/ready").status_code == 200
    item = upload(api, base, admin, params={"publish": True}).json()
    assert api.get(metrics, headers=other).json()["queued"] == 0
    assert api.get(metrics, headers=admin).json()["queued"] == 1
    drain(item["version_id"])
    assert api.get(metrics, headers=admin).json()["done"] == 1
    assert api.patch(base + "?active=false", headers=admin).status_code == 200
    assert (
        api.post(
            base + "/search", headers=customer, json={"question": "refund"}
        ).status_code
        == 404
    )
    with psycopg.connect(dsn()) as db:
        digest = hashlib.sha256(admin["Authorization"].split()[1].encode()).hexdigest()
        db.execute("update rag.credentials set revoked=true where digest=%s", (digest,))
    assert api.get(metrics, headers=admin).status_code == 403


def test_terminal_failure(api):
    import httpx

    admin, _ = business()
    base = create(api, admin)
    item = upload(api, base, admin, params={"publish": True}).json()

    def bad(request):
        return httpx.Response(200, json={"embeddings": []})

    for _ in range(4):
        with psycopg.connect(dsn()) as db:
            db.execute(
                "update rag.jobs set available_at=now() where version_id=%s",
                (item["version_id"],),
            )
        asyncio.run(
            process(item["version_id"], handler=bad),
            loop_factory=asyncio.SelectorEventLoop,
        )
    row = api.get(base + "/documents", headers=admin).json()[0]
    assert row["state"] == row["processing_status"] == "failed"
    assert row["attempts"] == 4
    assert not row["is_published"]


def test_retention(api):
    from uuid import UUID

    import httpx

    from app.providers.models import Models
    from app.repositories.database import database
    from app.retention import sweep

    admin, customer = business()
    other, _ = business()
    base = create(api, admin)
    item = upload(api, base, admin, params={"publish": True}).json()
    drain(item["version_id"])
    doc = item["document_id"]
    url = base + "/documents/" + doc
    assert api.delete(url, headers=other).status_code == 404
    assert api.delete(url, headers=customer).status_code == 403
    first = api.delete(url, headers=admin).json()
    assert (
        first["restore_until"] == api.delete(url, headers=admin).json()["restore_until"]
    )
    assert api.patch(url + "?published=true", headers=admin).status_code == 404
    api.app.state.models = Models(
        settings(), httpx.AsyncClient(transport=httpx.MockTransport(fake))
    )
    assert not api.post(
        base + "/search", headers=customer, json={"question": "refund"}
    ).json()

    async def purge():
        async with (
            database(settings("everwood_worker"), "everwood_worker") as pool,
            httpx.AsyncClient() as client,
        ):
            return await sweep(pool, settings("everwood_worker"), client, UUID(doc))

    assert not api.portal.call(purge)
    assert not api.post(url + "/restore", headers=admin).json()["is_published"]
    assert api.patch(url + "?published=true", headers=admin).json()["is_published"]
    assert api.delete(url, headers=admin).status_code == 200
    with psycopg.connect(dsn()) as db:
        db.execute(
            """update documents set withdrawn_at=now()-interval '31 days',
        purge_after=now() where id=%s""",
            (doc,),
        )
    assert api.post(url + "/restore", headers=admin).status_code == 404
    assert api.portal.call(purge)
    assert not api.portal.call(purge)
    assert api.get(url + "/history", headers=other).json() == []
    assert api.get(url + "/history", headers=admin).json()[-1]["event"] == "purged"
    with psycopg.connect(dsn()) as db:
        assert db.execute(
            """select count(*) from document_versions
            where document_id=%s""",
            (doc,),
        ).fetchone() == (0,)
        assert db.execute(
            """select count(*) from rag.originals
            where version_id=%s""",
            (item["version_id"],),
        ).fetchone() == (0,)


def test_withdraw_during_ingest(api):
    admin, _ = business()
    base = create(api, admin)
    item = upload(api, base, admin, params={"publish": True}).json()
    url = base + "/documents/" + item["document_id"]
    assert api.delete(url, headers=admin).status_code == 200
    drain(item["version_id"])
    assert api.get(base + "/documents", headers=admin).json()[0]["state"] == "queued"
    assert api.post(url + "/restore", headers=admin).status_code == 200
    drain(item["version_id"])
    row = api.get(base + "/documents", headers=admin).json()[0]
    assert row["state"] == "done"
    assert not row["is_published"]

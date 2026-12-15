import asyncio
import hashlib
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import psycopg
import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.models import Models, Transport
from app.repositories.database import Access
from app.repositories.usage import Limited, api_account
from checks.setup_db import dsn
from checks.test_workflow import business, create, drain, fake, settings, upload


def tenant(admin):
    digest = hashlib.sha256(admin["Authorization"].split()[1].encode()).hexdigest()
    with psycopg.connect(dsn()) as db:
        return db.execute(
            "select tenant_id from rag.credentials where digest=%s", (digest,)
        ).fetchone()[0]


@pytest.fixture
def client():
    with TestClient(
        create_app(settings()),
        backend_options={"loop_factory": asyncio.SelectorEventLoop},
    ) as api:
        yield api


def test_tenant_reporting(client):
    admin, customer = business()
    other, _ = business()
    base = create(client, admin)
    item = upload(client, base, admin, params={"publish": True}).json()
    drain(item["version_id"])

    def handler(request):
        if request.url.path == "/api/embed":
            return fake(request)
        return httpx.Response(
            200,
            json={
                "model": "synthetic",
                "done": True,
                "prompt_eval_count": 55,
                "eval_count": 7,
                "message": {"role": "assistant", "content": "response marker"},
            },
        )

    from app.providers.ollama import OllamaClient

    transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client.app.state.models = Models(settings(), transport)
    client.app.state.ollama_client = OllamaClient(
        "http://localhost", "synthetic", transport, 4096, 512, "1m", False
    )
    assert (
        client.post(
            base + "/search", headers=customer, json={"question": "query marker"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/chat", headers=admin, json={"request_message": "private marker"}
        ).status_code
        == 200
    )
    path = "/api/v1/usage?bucket=hour"
    assert client.get(path, headers=customer).status_code == 403
    assert client.get(path, headers=other).json()["usage"] == []
    result = client.get(path, headers=admin)
    assert result.status_code == 200
    rows = {r["operation"]: r for r in result.json()["usage"]}
    assert rows["generate"]["measured_input_tokens"] == 55
    assert rows["generate"]["measured_output_tokens"] == 7
    assert rows["embed_query"]["unknown_inputs"] == 1
    assert rows["embed_documents"]["background"]
    assert rows["ingest"]["events"] == 2
    assert "marker" not in result.text
    assert "Refund" not in result.text
    assert admin["Authorization"].split()[1] not in result.text


@pytest.mark.parametrize("revoke", [False, True])
def test_direct_access_lost_during_generation(client, revoke):
    from app.providers.ollama import OllamaClient

    admin, _ = business()
    t = tenant(admin)

    def handler(request):
        with psycopg.connect(dsn()) as db:
            db.execute(
                """update rag.credentials set admin=false, revoked=%s
                   where tenant_id=%s and admin""",
                (revoke, t),
            )
        return httpx.Response(
            200,
            json={
                "model": "synthetic",
                "done": True,
                "eval_count": 12,
                "message": {"role": "assistant", "content": "withheld marker"},
            },
        )

    transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client.app.state.ollama_client = OllamaClient(
        "http://localhost", "synthetic", transport, 4096, 512, "1m", False
    )
    result = client.post(
        "/api/v1/chat", headers=admin, json={"request_message": "test"}
    )
    assert result.status_code == 403
    assert "marker" not in result.text
    if not revoke:
        with psycopg.connect(dsn()) as db:
            assert db.execute(
                """select output_tokens from rag.usage_events
                   where tenant_id=%s and operation='generate'""",
                (t,),
            ).fetchone() == (12,)


def test_atomic_admission_and_expiry(client):
    admin, customer = business()
    t = tenant(admin)
    with psycopg.connect(dsn()) as db:
        db.execute(
            "insert into rag.limits(tenant_id,api_concurrent) values(%s,1)", (t,)
        )
    config = dotenv_values(".env.mvp-test")

    def claim(_):
        with psycopg.connect(config["everwood_api"]) as db:
            db.execute(
                "select set_config('rag.digest',%s,true)",
                (
                    hashlib.sha256(
                        admin["Authorization"].split()[1].encode()
                    ).hexdigest(),
                ),
            )
            return db.execute(
                "select * from rag.reserve_usage(%s,'search',null,null,false)", (t,)
            ).fetchone()

    with ThreadPoolExecutor(max_workers=8) as executor:
        rows = list(executor.map(claim, range(8)))
    assert sum(row[1] == 0 for row in rows) == 1
    assert sum(row[2] == "capacity" for row in rows) == 7
    assert client.get("/api/v1/bases", headers=customer).status_code == 429
    with psycopg.connect(dsn()) as db:
        db.execute("update rag.usage_events set expires=now() where tenant_id=%s", (t,))
    assert client.get("/api/v1/bases", headers=customer).status_code == 200
    assert any(
        row["state"] == "expired"
        for row in client.get("/api/v1/usage", headers=admin).json()["usage"]
    )


@pytest.mark.parametrize("daily", [True, False])
def test_budget_restart(client, daily):
    admin, customer = business()
    t = tenant(admin)
    with psycopg.connect(dsn()) as db:
        db.execute(
            """insert into rag.limits(tenant_id,api_daily,api_rpm)
                values(%s,%s,%s)""",
            (t, 1 if daily else 500, 50 if daily else 1),
        )
    assert client.get("/api/v1/bases", headers=customer).status_code == 200
    with TestClient(
        create_app(settings()),
        backend_options={"loop_factory": asyncio.SelectorEventLoop},
    ) as other:
        r = other.get("/api/v1/bases", headers=admin)
        assert r.status_code == 429
        assert int(r.headers["Retry-After"]) > 0
        assert other.get("/api/v1/bases", headers=business()[0]).status_code == 200


def test_retry_and_shared_cooldown(client):
    admin, _ = business()
    second, _ = business()
    provider = "synthetic" + uuid4().hex
    with psycopg.connect(dsn()) as db:
        db.execute(
            """insert into rag.provider_limits(provider,rpm,capacity,
                    worker_rpm,worker_capacity) values(%s,10,2,2,1)""",
            (provider,),
        )
    responses = [
        httpx.Response(500),
        httpx.Response(429, headers={"Retry-After": "35"}),
    ]

    async def attempt(auth):
        access = Access(client.app.state.pool, auth["Authorization"].split()[1])
        async with (
            api_account(access, "chat"),
            httpx.AsyncClient(
                transport=httpx.MockTransport(lambda r: responses.pop(0))
            ) as http,
        ):
            await Transport(http, 600).post(
                "https://example.invalid", {}, {}, provider=provider, model="fixture"
            )

    for auth in (admin, second):
        with pytest.raises(Limited) as error:
            client.portal.call(attempt, auth)
        assert error.value.status_code == 503
    rows = client.get("/api/v1/usage", headers=admin).json()["usage"]
    assert any(r["state"] == "throttled" and r["retries"] == 1 for r in rows)
    assert any(r["state"] == "failed" and r["kind"] == "inference" for r in rows)


def test_worker_defers_quota_without_burning_attempts(client):
    admin, _ = business()
    base = create(client, admin)
    with psycopg.connect(dsn()) as db:
        db.execute(
            "update rag.limits set job_daily=1 where tenant_id=%s", (tenant(admin),)
        )
    item = upload(client, base, admin).json()
    drain(item["version_id"])
    row = client.get(base + "/documents", headers=admin).json()[0]
    assert row["state"] == "queued"
    assert row["attempts"] == 0
    assert row["total"] == 1


def test_worker_cannot_consume_reserved_foreground_slots():
    admin, _ = business()
    t = tenant(admin)
    config = dotenv_values(".env.mvp-test")
    provider = "synthetic" + uuid4().hex
    with psycopg.connect(dsn()) as db:
        db.execute(
            """insert into rag.provider_limits(provider,rpm,capacity,
                    worker_rpm,worker_capacity) values(%s,10,2,2,1)""",
            (provider,),
        )

    def attempt(db):
        return db.execute(
            """select wait_seconds from rag.reserve_usage(
            %s,'embed_query',%s,'fixture',false)""",
            (t, provider),
        ).fetchone()[0]

    with psycopg.connect(config["everwood_worker"]) as worker:
        assert attempt(worker) == 0
        assert attempt(worker) > 0
    with psycopg.connect(config["everwood_api"]) as api:
        digest = hashlib.sha256(admin["Authorization"].split()[1].encode()).hexdigest()
        api.execute("select set_config('rag.digest',%s,true)", (digest,))
        assert attempt(api) == 0
        assert attempt(api) > 0


def test_direct_rls_denies_foreign_data(client):
    admin, customer = business()
    other, _ = business()
    shared = create(client, admin)
    private = create(client, admin, "internal")
    foreign = create(client, other)
    for base in (shared, private, foreign):
        item = upload(
            client, base, admin if base != foreign else other, params={"publish": True}
        ).json()
        drain(item["version_id"])
    with psycopg.connect(dotenv_values(".env.mvp-test")["everwood_api"]) as db:
        digest = hashlib.sha256(
            customer["Authorization"].split()[1].encode()
        ).hexdigest()
        db.execute("select set_config('rag.digest',%s,true)", (digest,))
        assert db.execute("select count(*) from rag.usage_events").fetchone() == (0,)
        assert db.execute("select count(*) from rag.originals").fetchone() == (0,)
        assert db.execute("select count(*) from rag.embeddings").fetchone() == (1,)
        assert db.execute("select count(*) from rag.chunks").fetchone() == (1,)
        db.commit()
        assert db.execute("select count(*) from rag.chunks").fetchone() == (0,)

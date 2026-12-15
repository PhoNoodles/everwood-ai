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

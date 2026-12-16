"""Exact cosine sanity check with independent synthetic vectors, no model traffic."""

import asyncio
import hashlib
import json
import math

import httpx
import psycopg
from dotenv import dotenv_values
from psycopg import sql

from app.repositories.retrieval import SEMANTIC_QUERY
from checks.experiment import percentiles
from checks.test_cache import replica
from checks.test_usage import tenant
from checks.test_workflow import business, create, process, upload


def point(i):
    angle = i / 50
    return [math.cos(angle), math.sin(angle)] + [0.0] * 382


def vectors(request):
    texts = json.loads(request.content)["input"]
    return httpx.Response(
        200, json={"embeddings": [point(int(t.split()[0])) for t in texts]}
    )


def run(count):
    with replica("off") as (api, *_):
        admin, customer = business()
        tenant_id = tenant(admin)
        base = create(api, admin)
        data = "".join(f"{i} sample ".ljust(700) for i in range(count))
        item = upload(api, base, admin, data.encode(), {"publish": True}).json()
        asyncio.run(
            process(item["version_id"], handler=vectors),
            loop_factory=asyncio.SelectorEventLoop,
        )
        model = api.get(base + "/documents", headers=admin).json()[0]["model_id"]
    digest = hashlib.sha256(customer["Authorization"].split()[1].encode()).hexdigest()
    with psycopg.connect(dotenv_values(".env.mvp-test")["everwood_api"]) as db:
        db.execute("select set_config('rag.digest',%s,true)", (digest,))
        db.execute("set local search_path=public,extensions")
        times = []
        hits = 0
        for n in range(20):
            probe = (n + 0.37) * count / 20
            expected = sorted(range(count), key=lambda i: abs(i - probe))[:4]
            args = (tenant_id, base.split("/")[-1], model, str(point(probe)), 4)
            rows = db.execute(SEMANTIC_QUERY, args).fetchall()
            hits += len({r[4] for r in rows} & set(expected))
            plan = db.execute(
                sql.SQL("explain (analyze,buffers,format json) ") + SEMANTIC_QUERY, args
            ).fetchone()[0][0]
            times.append(plan["Execution Time"])
        print(
            "PLAN",
            count,
            hits / 80,
            percentiles(times),
            plan["Plan"]["Shared Hit Blocks"],
        )


if __name__ == "__main__":
    for size in (8, 64):
        run(size)

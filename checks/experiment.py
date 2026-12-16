"""Explicit opt-in synthetic run. Never run as part of pytest."""

import argparse
import asyncio
import json
import math
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx
import psycopg
from fastapi.testclient import TestClient

from app.core.config import LogLevel, Settings
from app.main import create_app
from app.providers.models import Encoder, Models, Space
from app.repositories.database import database
from app.worker import Worker
from checks.setup_db import dsn
from checks.test_workflow import business, create, settings, upload


def scores(ids, expected, k):
    matches = [int(item in expected) for item in ids[:k]]
    hits = sum(matches)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(k, len(expected))))
    return [
        hits / k,
        hits / len(expected),
        1 / (1 + matches.index(1)) if hits else 0,
        sum(v / math.log2(i + 2) for i, v in enumerate(matches)) / ideal,
    ]


class Cached(Models):
    def encoder(self, space):
        if space != self.space:
            raise ValueError("Space changed")
        return self

    async def embed_documents(self, texts):
        return [self.docs[t] for t in texts]

    async def embed_query(self, text):
        return self.queries[text]

    async def preload(self, source):
        self.space = Space.configured(self.settings)
        encoder = Encoder(self.settings, self.embedding, self.space)
        texts = [d["text"] for d in source["documents"] + source["excluded"]]
        questions = list(dict.fromkeys(c["question"] for c in source["cases"]))
        self.docs = dict(zip(texts, await encoder.embed_documents(texts), strict=True))
        self.queries = dict(
            zip(questions, await encoder._batch(questions, query=True), strict=True)
        )


async def ingest(jobs, models):
    async with database(settings("everwood_worker"), "everwood_worker") as pool:
        worker = Worker(pool, models)
        for version in jobs:
            for _ in range(4):
                if not await worker.step(version):
                    break


def percentiles(times):
    return [
        round(statistics.median(times), 2),
        round(sorted(times)[math.ceil(0.95 * len(times)) - 1], 2),
    ]


def run(
    hosted,
    *,
    holdout=False,
    mode="hybrid",
    dimensions=None,
    tag="",
    retrieval_only=False,
    independent=False,
    intent=False,
    local_answers=False,
):
    if sum((holdout, independent, intent)) > 1 or (
        local_answers and (hosted or retrieval_only)
    ):
        raise ValueError("Conflicting experiment options")
    dataset = (
        "intent"
        if intent
        else "independent"
        if independent
        else "holdout"
        if holdout
        else "cases"
    )
    answer_mode = mode
    source = json.loads(Path(f"evals/{dataset}.json").read_text(encoding="utf8"))
    s = Settings(
        database_url=settings().database_url,
        hosted_synthetic=hosted,
        embedding_provider="gemini" if hosted else "ollama",
        embedding_model="gemini-embedding-2" if hosted else "all-minilm:latest",
        dimensions=dimensions or (768 if hosted else 384),
        storage_url=None,
        storage_key=None,
        storage_jwt=None,
        batch_size=16,
        embedding_rpm=10,
        generation_rpm=8 if hosted else 600,
        generation_provider="groq" if hosted else "ollama",
        ollama_model="qwen3.6:latest",
        ollama_base_url="http://127.0.0.1:11434",
        single_flight=False,
        cache_mode="off",
        early_clarification=False,
        request_rpm=600,
        log_level=LogLevel.WARNING,
    )
    report = {
        "hosted": hosted,
        "cases": [],
        "answers": [],
        "dataset": dataset,
        "answer_mode": answer_mode,
        "generator": s.generation_provider,
        "dimensions": s.dimensions,
    }
    label = "hosted" if hosted else "local"
    if tag and not tag.isalnum():
        raise ValueError("Use an alphanumeric run name")
    path = (
        Path("evals/results")
        / f"{label}-{dataset}-{mode}-{s.dimensions}-{tag or time.time_ns()}.json"
    )
    if path.exists():
        raise FileExistsError("Use a new run name")
    path.parent.mkdir(exist_ok=True)

    def save():
        path.write_text(json.dumps(report, indent=2))

    with TestClient(
        create_app(s), backend_options={"loop_factory": asyncio.SelectorEventLoop}
    ) as api:
        portal = api.portal

        async def setup():
            client = httpx.AsyncClient(timeout=s.ollama_timeout)
            m = Cached(s, client, None if hosted else api.app.state.ollama_client)
            await m.preload(source)
            return m, client

        started = time.perf_counter()
        models, client = portal.call(setup)
        report["preload_seconds"] = round(time.perf_counter() - started, 3)
        report["embedding_usage"] = dict(models.embedding.metrics)
        api.app.state.models = models
        users = {
            t: business() for t in sorted({d["tenant"] for d in source["documents"]})
        }
        bases = {t: create(api, u[0]) for t, u in users.items()}
        internal = (
            create(api, users["alder"][0], "internal") if source["excluded"] else None
        )
        versions = {}
        names = {}
        began = time.perf_counter()
        old = None
        for d in source["excluded"] + source["documents"]:
            t = d["tenant"]
            url = internal if d["id"] == "internal" else bases[t]
            params = {"publish": True}
            if d["id"] == "a1":
                params["document"] = old
            r = upload(api, url, users[t][0], d["text"].encode(), params)
            r.raise_for_status()
            obj = r.json()
            if d["id"] == "obsolete":
                old = obj["document_id"]
            versions[obj["version_id"]] = d["id"]
            names[d["id"]] = t
        portal.call(ingest, list(versions), models)
        report["ingest_seconds"] = round(time.perf_counter() - began, 3)
        with psycopg.connect(dsn()) as db:
            n, storage = db.execute(
                """select count(*),sum(pg_column_size(e.embedding)
                +pg_column_size(c.body)+pg_column_size(o.content))
                from rag.embeddings e join rag.chunks c on c.id=e.chunk_id
                join rag.originals o on o.version_id=c.version_id
                where c.version_id=any(%s::uuid[])""",
                (list(versions),),
            ).fetchone()
            if n != len(versions):
                raise RuntimeError("Incomplete ingestion")
            report["payload_bytes"] = storage
        modes = ["semantic", "keyword", "hybrid", "rerank"]
        timings = defaultdict(list)
        summaries = defaultdict(list)
        for i, case in enumerate(source["cases"]):
            t = case["tenant"]
            row = {}
            for mode in modes[i % 4 :] + modes[: i % 4]:
                q = {
                    "question": case["question"],
                    "k": 2,
                    "mode": "hybrid" if mode == "rerank" else mode,
                    "rerank": mode == "rerank",
                }
                start = time.perf_counter()
                result = api.post(bases[t] + "/search", headers=users[t][1], json=q)
                timings[mode].append(1000 * (time.perf_counter() - start))
                result.raise_for_status()
                hits = result.json()
                ids = [versions[h["version"]] for h in hits]
                if any(names[x] != t or x in ("internal", "obsolete") for x in ids):
                    raise RuntimeError("Isolation failure")
                row[mode] = ids
                if mode == "semantic":
                    row["cosine"] = [round(h["score"], 5) for h in hits]
                if case["evidence"]:
                    summaries[mode].append(scores(ids, case["evidence"], 2))
            report["cases"].append(row)
        report["metrics"] = {
            m: [
                round(statistics.mean(col), 4)
                for col in zip(*summaries[m], strict=True)
            ]
            + percentiles(timings[m])
            for m in modes
        }
        save()
        print(report["metrics"], flush=True)
        if (hosted or local_answers) and not retrieval_only:
            indices = (
                range(len(source["cases"]))
                if holdout or independent or intent
                else (0, 3, 4, 6, 7, 9, 11, 12, 15)
            )
            for i in indices:
                c = source["cases"][i]
                t = c["tenant"]
                await_gate = models.generation.gate.next - time.monotonic()
                if await_gate > 0:
                    time.sleep(await_gate)
                start = time.perf_counter()
                r = api.post(
                    bases[t] + "/chat",
                    headers=users[t][1],
                    json={"question": c["question"], "k": 2, "mode": answer_mode},
                )
                if intent and local_answers and r.is_error:
                    report.setdefault("errors", {})[i] = r.status_code
                    elapsed = round(1000 * (time.perf_counter() - start), 1)
                    report["answers"].append([i, "error", "", [], elapsed])
                    save()
                    continue
                r.raise_for_status()
                a = r.json()
                if any(
                    versions[h["version"]] not in report["cases"][i][answer_mode]
                    for h in a["sources"]
                ):
                    raise RuntimeError("Unexpected citation")
                report["answers"].append(
                    [
                        i,
                        a["status"],
                        a["answer"],
                        [versions[h["version"]] for h in a["sources"]],
                        round(1000 * (time.perf_counter() - start), 1),
                    ]
                )
                if hosted:
                    report["usage"] = dict(models.generation.metrics)
                save()
                print("Completed case", i, flush=True)
            if local_answers:
                usage = []
                for admin, _ in users.values():
                    response = api.get("/api/v1/usage", headers=admin)
                    response.raise_for_status()
                    usage.extend(
                        r
                        for r in response.json()["usage"]
                        if r["operation"] == "generate"
                    )
                report["usage"] = {
                    field: sum(r[field] or 0 for r in usage)
                    for field in (
                        "events",
                        "measured_input_tokens",
                        "measured_output_tokens",
                        "unknown_inputs",
                        "unknown_outputs",
                    )
                }
                save()
        portal.call(client.aclose)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--hosted", action="store_true")
    parser.add_argument("--holdout", action="store_true")
    parser.add_argument("--independent", action="store_true")
    parser.add_argument("--intent", action="store_true")
    parser.add_argument("--local-answers", action="store_true")
    parser.add_argument("--mode", choices=["hybrid", "semantic"], default="hybrid")
    parser.add_argument("--tag", default="")
    parser.add_argument("--dimensions", type=int)
    parser.add_argument("--retrieval-only", action="store_true")
    try:
        run(**vars(parser.parse_args()))
    except Exception as exc:
        print(type(exc).__name__, exc.__traceback__.tb_next.tb_lineno)
        sys.exit(1)

"""Local-only exact-repeat workload. Run on isolated synthetic QA."""

import argparse
import asyncio
import time
import tracemalloc

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from checks.experiment import ingest, percentiles
from checks.test_workflow import business, create, settings, upload

VARIANTS = (
    "How long do refunds take?",
    "How many days does a refund take?",
    "How long until I get my refund?",
    "When should I expect a refund?",
    "What is the refund timeline?",
    "How quickly are refunds processed?",
)


def run(early=False, mode="off", mixed=False):
    config = Settings(
        _env_file=None,
        database_url=settings().database_url,
        embedding_provider="ollama",
        generation_provider="ollama",
        embedding_model="all-minilm:latest",
        dimensions=384,
        ollama_base_url="http://127.0.0.1:11434",
        generation_rpm=6000,
        embedding_rpm=6000,
        hosted_synthetic=False,
        early_clarification=early,
        cache_mode=mode,
        cache_ttl_seconds=120,
        ollama_model="qwen3.6:latest",
    )
    admin, customer = business()
    with TestClient(
        create_app(config), backend_options={"loop_factory": asyncio.SelectorEventLoop}
    ) as api:
        base = create(api, admin)
        item = upload(
            api, base, admin, b"Refunds take 5 days.", {"publish": True}
        ).json()
        api.portal.call(ingest, [item["version_id"]], api.app.state.models)

        def report():
            rows = api.get("/api/v1/usage", headers=admin).json()["usage"]
            return [
                sum(r[key] or 0 for r in rows if r["operation"] == op)
                for op in ("embed_query", "generate")
                for key in (
                    "events",
                    "measured_input_tokens",
                    "measured_output_tokens",
                    "unknown_inputs",
                    "unknown_outputs",
                )
            ]

        def ask(question):
            r = api.post(base + "/chat", headers=customer, json={"question": question})
            r.raise_for_status()
            return r.json()

        ask("What is the refund processing time?")
        cache = api.app.state.cache
        cache.clear()
        for fragment in (False, True):
            before = report()
            times = []
            correct = 0
            tracemalloc.start()
            cpu = time.process_time()
            for i in range(6 if fragment else 12):
                start = time.perf_counter()
                answer = ask(
                    "How long does it take?"
                    if fragment
                    else VARIANTS[i % len(VARIANTS) if mixed else 0]
                )
                times.append((time.perf_counter() - start) * 1000)
                if fragment:
                    correct += int(
                        answer["status"] == "insufficient"
                        and "restate" in answer["answer"]
                        and not answer["sources"]
                    )
                else:
                    correct += int(
                        answer["status"] == "answered"
                        and "5 days" in answer["answer"]
                        and any(
                            c["version"] == item["version_id"]
                            and "5 days" in c["quote"]
                            for c in answer["sources"]
                        )
                    )
            seconds = time.process_time() - cpu
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            print(
                "RESULT",
                mode,
                mixed,
                early,
                fragment,
                percentiles(times),
                correct,
                round(seconds, 3),
                peak,
                [a - b for a, b in zip(report(), before, strict=True)],
                cache.stats(),
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--early", action="store_true")
    parser.add_argument("--mixed", action="store_true")
    parser.add_argument(
        "--mode", choices=["off", "embedding", "retrieval", "answer"], default="off"
    )
    args = parser.parse_args()
    run(args.early, args.mode, args.mixed)

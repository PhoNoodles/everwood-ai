"""Small isolated keyword-search concurrency test. No hosted calls."""

import asyncio
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import create_app
from checks.experiment import percentiles
from checks.test_workflow import business, create, drain, settings, upload


def main():
    with TestClient(
        create_app(settings()),
        backend_options={"loop_factory": asyncio.SelectorEventLoop},
    ) as api:
        admin, customer = business()
        base = create(api, admin)
        for i in range(6):
            result = upload(
                api,
                base,
                admin,
                f"Refund policy {i} applies to workshops.".encode(),
                {"publish": True},
            )
            drain(result.json()["version_id"])

        def search(_):
            started = time.perf_counter()
            result = api.post(
                base + "/search",
                headers=customer,
                json={"question": "Refund", "mode": "keyword", "k": 2},
            )
            if result.status_code != 200 or len(result.json()) != 2:
                raise RuntimeError(f"Unexpected query result {result.status_code}")
            return (time.perf_counter() - started) * 1000

        search(0)
        for n in [1, 4, 8]:
            tracemalloc.start()
            wall = time.perf_counter()
            cpu = time.process_time()
            with ThreadPoolExecutor(max_workers=n) as executor:
                durations = list(executor.map(search, range(24)))
            seconds = time.perf_counter() - wall
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            print(
                n,
                percentiles(durations),
                round(24 / seconds, 2),
                round(time.process_time() - cpu, 3),
                peak,
                flush=True,
            )


if __name__ == "__main__":
    main()

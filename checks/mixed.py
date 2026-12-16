"""Isolated QA mixed load. Real SQL, simulated generation latency."""

import time
from concurrent.futures import ThreadPoolExecutor

from checks.experiment import percentiles
from checks.test_cache import ask, publish, replica
from checks.test_workflow import business, create


def run(enabled):
    with replica(
        "off", single_flight=enabled, request_rpm=600, generation_delay=0.45
    ) as (api, calls, *_):
        clients = []
        for fee in (7, 9):
            admin, customer = business()
            base = create(api, admin)
            publish(api, base, admin, fee)
            clients.append((base, customer, fee))
        ingest_admin, _ = business()
        background = create(api, ingest_admin)

        def question(client):
            base, user, fee = client
            start = time.perf_counter()
            result = ask(api, base, user)
            if result["answer"] != f"Pickup costs ${fee}." or not result["sources"]:
                raise RuntimeError("Unexpected tenant answer")
            return 1000 * (time.perf_counter() - start)

        latencies = []
        start = time.perf_counter()
        cpu = time.process_time()
        with ThreadPoolExecutor(max_workers=5) as executor:
            for step in range(40):
                tasks = [executor.submit(question, client) for client in clients * 2]
                job = (
                    executor.submit(publish, api, background, ingest_admin, step + 1)
                    if step % 2 == 0
                    else None
                )
                latencies.extend(t.result() for t in tasks)
                if job:
                    job.result()
                time.sleep(max(0, start + (step + 1) * 2.2 - time.perf_counter()))
        seconds = time.perf_counter() - start
        rows = api.get(background + "/documents", headers=ingest_admin).json()
        published = sum(r["is_published"] and r["state"] == "done" for r in rows)
        if published != 20:
            raise RuntimeError("Missed publication")
        print(
            "MIXED",
            enabled,
            len(latencies),
            percentiles(latencies),
            published,
            round(seconds, 2),
            round(time.process_time() - cpu, 2),
            dict(calls),
            api.app.state.flights.joined,
            flush=True,
        )


if __name__ == "__main__":
    run(False)
    run(True)

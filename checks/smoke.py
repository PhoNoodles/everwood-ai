"""One synthetic PDF through actual hosted adapters. Explicit opt-in only."""

import argparse
import asyncio
import time

import httpx
from fastapi.testclient import TestClient

from app.core.config import LogLevel, Settings
from app.main import create_app
from app.providers.models import Models
from app.repositories.database import database
from app.worker import Worker
from checks.pdf import example_pdf
from checks.test_workflow import business, create, settings


def run():
    s = Settings(
        database_url=settings().database_url,
        hosted_synthetic=True,
        log_level=LogLevel.WARNING,
        embedding_rpm=8,
    )
    admin, customer = business()
    with TestClient(
        create_app(s), backend_options={"loop_factory": asyncio.SelectorEventLoop}
    ) as api:
        base = create(api, admin)
        start = time.perf_counter()
        result = api.post(
            base + "/documents?publish=true",
            content=example_pdf(),
            headers={
                **admin,
                "Content-Type": "application/pdf",
                "X-Filename": "refund.pdf",
            },
        )
        result.raise_for_status()
        version = result.json()["version_id"]

        async def process():
            async with (
                database(settings("everwood_worker"), "everwood_worker") as pool,
                httpx.AsyncClient() as client,
            ):
                worker = Worker(pool, Models(s, client))
                for _ in range(2):
                    await worker.step(version)

        api.portal.call(process)
        state = api.get(base + "/documents", headers=admin).json()[0]
        if state["active_version_id"] != version:
            raise RuntimeError("Version inactive")
        print("Ingest seconds", round(time.perf_counter() - start, 3))
        time.sleep(8)
        q = {"question": "When will I get my refund?"}
        start = time.perf_counter()
        response = api.post(base + "/chat", headers=customer, json=q)
        response.raise_for_status()
        answer = response.json()
        print(
            "Chat seconds",
            round(time.perf_counter() - start, 3),
            api.app.state.models.generation.metrics,
        )
        if (
            not answer["sources"]
            or answer["sources"][0]["version"] != version
            or answer["sources"][0]["page"] != 1
            or "five" not in answer["answer"].lower()
        ):
            raise RuntimeError("PDF answer not verified")
        if api.post(base + "/chat", headers=business()[1], json=q).status_code != 404:
            raise RuntimeError("Tenant check failed")
        print("PDF answer, citation and tenant denial verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--hosted", required=True, action="store_true")
    parser.parse_args()
    run()

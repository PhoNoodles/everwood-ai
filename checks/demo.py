"""Exercise the loopback stack with a synthetic PDF. Never print bearer keys."""

import argparse
import time
from uuid import UUID, uuid4

import httpx
from dotenv import dotenv_values

from checks.pdf import example_pdf


def run() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--upload-only", action="store_true")
    parser.add_argument("--resume", type=UUID)
    parser.add_argument("--search-only", action="store_true")
    args = parser.parse_args()
    keys = dotenv_values(".env.mvp-keys")
    admin = {"Authorization": "Bearer " + keys["ADMIN"]}
    customer = {"Authorization": "Bearer " + keys["CUSTOMER"]}
    with httpx.Client(
        base_url="http://127.0.0.1:8000/api/v1/", timeout=150, trust_env=False
    ) as api:
        base = args.resume
        if not base:
            r = api.post(
                "bases",
                headers=admin,
                json={"name": "Workshop " + uuid4().hex[:8], "audience": "customer"},
            )
            r.raise_for_status()
            base = UUID(r.json()["id"])
            print("Knowledge base", base, flush=True)
            result = api.post(
                f"bases/{base}/documents?publish=true",
                headers={
                    **admin,
                    "X-Filename": "refund.pdf",
                    "Content-Type": "application/pdf",
                },
                content=example_pdf(),
            )
            result.raise_for_status()
            if args.upload_only:
                return
        for _ in range(120):
            r = api.get(f"bases/{base}/documents", headers=admin)
            r.raise_for_status()
            row = r.json()[0]
            print(row["state"], row["completed"], row["total"], flush=True)
            if row["state"] == "failed":
                raise RuntimeError("Worker failed")
            if row["is_published"]:
                break
            time.sleep(1)
        else:
            raise TimeoutError("Check worker and database")
        q = {"question": "When will I get my refund?"}
        r = api.post(f"bases/{base}/search", headers=customer, json=q)
        r.raise_for_status()
        print("Search", [(h["name"], h["page"]) for h in r.json()])
        if not args.search_only:
            result = api.post(f"bases/{base}/chat", headers=customer, json=q)
            result.raise_for_status()
            print(result.json())


if __name__ == "__main__":
    run()

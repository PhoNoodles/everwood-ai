"""Exercise the server-only Bookings adapter against real synthetic API responses."""

import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from dotenv import dotenv_values

from checks.issue_binding import issue
from checks.setup_db import dsn
from checks.test_cache import QUESTION, replica
from checks.test_usage import tenant
from checks.test_workflow import business, create, drain, upload


def main():
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js is required for the Bookings contract")
    with TemporaryDirectory() as directory, replica("answer") as (api, *_):
        admin, _ = business()
        base = create(api, admin)
        owner = tenant(admin)
        output = Path(directory) / ".env.binding"
        issue(dsn(), owner, UUID(base.split("/")[-1]), output)
        keys = dotenv_values(output)

        def headers(scope):
            return {"Authorization": "Bearer " + keys[scope], "X-AI-Tenant": str(owner)}

        docs = headers("DOCUMENTS")
        response = upload(api, base, docs, b"Pickup costs $7.", {"publish": False})
        response.raise_for_status()
        item = response.json()
        drain(item["version_id"])
        path = base + "/documents/" + item["document_id"]
        replies = []
        for published in (False, True, False):
            api.patch(
                path, headers=docs, params={"published": published}
            ).raise_for_status()
            chat = api.post(
                base + "/chat", headers=headers("QUERY"), json={"question": QUESTION}
            )
            chat.raise_for_status()
            replies.append(chat.json())
        api.delete(path, headers=docs).raise_for_status()
        # Only synthetic public responses cross the language boundary.
        subprocess.run(  # noqa: S603 - fixed Node script, data only on stdin
            [node, "contracts/verify_api.mjs"],
            input=json.dumps(replies),
            text=True,
            timeout=10,
            check=True,
        )


if __name__ == "__main__":
    main()

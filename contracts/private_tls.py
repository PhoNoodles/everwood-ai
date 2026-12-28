"""Loopback-only HTTPS integration with the Node adapter and disposable QA."""

import json
import shutil
import socket
import ssl
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import UUID

import httpx
import psycopg
import uvicorn
from dotenv import dotenv_values

from app.main import create_app
from app.providers.models import ModelError
from checks.issue_binding import issue
from checks.setup_db import dsn
from checks.test_usage import tenant
from checks.test_workflow import business, create, drain, settings, upload


async def scripted(system, question):
    text = json.loads(question)["sources"][0]["text"]
    return json.dumps(
        {
            "status": "answered",
            "answer": text,
            "evidence": [{"source": 1, "quote": text}],
        }
    )


async def unavailable(system, question):
    raise ModelError


def exercise(api, origin, root, models):
    bindings = []
    for fee in (7, 9):
        admin, _ = business()
        base = create(api, admin)
        owner = tenant(admin)
        output = root / f"binding-{fee}"
        kb = base.split("/")[-1]
        issue(dsn(), owner, UUID(kb), output)
        keys = dotenv_values(output)
        docs = {
            "Authorization": "Bearer " + keys["DOCUMENTS"],
            "X-AI-Tenant": str(owner),
        }
        uploaded = upload(
            api, base, docs, f"Pickup costs ${fee}.".encode(), {"publish": True}
        )
        uploaded.raise_for_status()
        row = uploaded.json()
        drain(row["version_id"])
        if fee == 7:
            withdrawal = base + "/documents/" + row["document_id"], docs
        bindings.append(
            dict(
                enabled=True,
                business=f"shop-{fee}",
                tenant=str(owner),
                base=kb,
                queryKey=keys["QUERY"],
            )
        )

    def verify(phase):
        trusted = {"NODE_EXTRA_CA_CERTS": str(root / "cert.pem")}
        subprocess.run(  # noqa: S603 - fixed script, no shell
            [shutil.which("node"), "contracts/private_tls.mjs"],
            env={} if phase == "untrusted" else trusted,
            input=json.dumps(dict(origin=origin, bindings=bindings, phase=phase)),
            text=True,
            timeout=30,
            check=True,
        )

    verify("untrusted")
    verify("published")
    models.answer = unavailable
    try:
        verify("outage")
    finally:
        models.answer = scripted
    verify("recovered")

    # Revoke only this test's newly created first base. Its cache is warm.
    first = bindings[0]
    path, headers = withdrawal
    with psycopg.connect(dsn()) as db:
        changed = db.execute(
            "update rag.credentials set revoked=true where tenant_id=%s and base_id=%s",
            (first["tenant"], first["base"]),
        )
        if changed.rowcount != 2:
            raise RuntimeError("Expected one test credential pair")
    verify("revoked")
    if api.delete(path, headers=headers).status_code != 403:
        raise RuntimeError("Revoked document credential was not denied")
    output = root / "rotated"
    issue(dsn(), UUID(first["tenant"]), UUID(first["base"]), output)
    keys = dotenv_values(output)
    first["queryKey"] = keys["QUERY"]
    headers["Authorization"] = "Bearer " + keys["DOCUMENTS"]
    verify("rotated")
    api.delete(path, headers=headers).raise_for_status()
    verify("withdrawn")


def main():
    with TemporaryDirectory() as directory, socket.socket() as sock:
        root = Path(directory)
        cert, key = root / "cert.pem", root / "key.pem"
        subprocess.run(  # noqa: S603 - ephemeral loopback certificate
            [
                shutil.which("openssl"),
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                key,
                "-out",
                cert,
            ],
            check=True,
            stderr=subprocess.DEVNULL,
        )
        sock.bind(("127.0.0.1", 0))
        origin = f"https://127.0.0.1:{sock.getsockname()[1]}"
        app = create_app(
            settings().model_copy(
                update={"search_mode": "keyword", "cache_mode": "answer"}
            )
        )
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                ssl_keyfile=str(key),
                ssl_certfile=str(cert),
                access_log=False,
                log_config=None,
                ws="none",
            )
        )
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            if not server.started:
                raise RuntimeError("QA server unavailable")
            app.state.models.answer = scripted
            try:
                httpx.get(origin + "/health/ready", trust_env=False)
            except httpx.ConnectError as exc:
                if "CERTIFICATE_VERIFY_FAILED" not in str(exc):
                    raise
            else:
                raise RuntimeError("Untrusted certificate accepted")
            with httpx.Client(
                base_url=origin,
                verify=ssl.create_default_context(cafile=str(cert)),
                trust_env=False,
            ) as api:
                api.get("/health/ready").raise_for_status()
                exercise(api, origin, root, app.state.models)
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    main()

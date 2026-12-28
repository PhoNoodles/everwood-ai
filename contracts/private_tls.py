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
import uvicorn
from dotenv import dotenv_values

from app.main import create_app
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


def exercise(api, origin, root):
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
    for withdrawn in (False, True):
        if withdrawn:
            path, headers = withdrawal
            api.delete(path, headers=headers).raise_for_status()
        subprocess.run(  # noqa: S603 - fixed script, no shell
            [shutil.which("node"), "contracts/private_tls.mjs"],
            env={"NODE_EXTRA_CA_CERTS": str(root / "cert.pem")},
            input=json.dumps(
                dict(origin=origin, bindings=bindings, withdrawn=withdrawn)
            ),
            text=True,
            timeout=30,
            check=True,
        )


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
                exercise(api, origin, root)
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    main()

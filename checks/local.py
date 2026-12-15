"""Local operator commands. Store generated credentials only in ignored files."""

import argparse
import hashlib
import os
from pathlib import Path
from secrets import token_hex
from uuid import uuid4

import psycopg
from dotenv import dotenv_values
from psycopg.conninfo import make_conninfo

from checks.setup_db import initialize

LOCAL = Path(".env.mvp-local")
KEYS = Path(".env.mvp-keys")


def provision(dsn: str, name: str, output: Path) -> None:
    tenant = uuid4()
    with psycopg.connect(dsn) as db, output.open("x", encoding="utf8") as f:
        db.execute("insert into tenants(id,name) values(%s,%s)", (tenant, name))
        for label in ("ADMIN", "CUSTOMER"):
            token = token_hex(32)
            db.execute(
                """insert into rag.credentials(digest,tenant_id,admin)
            values(%s,%s,%s)""",
                (hashlib.sha256(token.encode()).hexdigest(), tenant, label == "ADMIN"),
            )
            f.write(f"{label}={token}\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["bootstrap", "initialize", "issue", "qa"])
    parser.add_argument("--name", default="Synthetic Workshop")
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "bootstrap":
        with LOCAL.open("x", encoding="utf8") as f:
            f.write("POSTGRES_PASSWORD=" + token_hex(32) + "\n")
        return
    if args.action == "qa":
        secret = token_hex(32)
        with Path(".env.mvp-test").open("x", encoding="utf8") as f:
            f.write(f"POSTGRES_PASSWORD={secret}\n")
            f.write(
                f"TEST_DSN=postgresql://postgres:{secret}@127.0.0.1:56591/postgres\n"
            )
        return
    if args.action == "issue":
        provision(
            os.environ["EVERWOOD_OPERATOR_DSN"],
            args.name,
            Path(f".env.business-{uuid4().hex}"),
        )
        return
    password = dotenv_values(LOCAL)["POSTGRES_PASSWORD"]
    if not password:
        raise RuntimeError("Bootstrap first")
    dsn = make_conninfo(
        host="127.0.0.1",
        port=56592,
        user="postgres",
        dbname="postgres",
        password=password,
    )
    initialize(dsn, LOCAL)
    config = dotenv_values(LOCAL)
    with LOCAL.open("a", encoding="utf8") as f:
        for role in ("api", "worker"):
            url = make_conninfo(config["everwood_" + role], host="host.docker.internal")
            f.write(f"EVERWOOD_{role.upper()}_DSN='{url}'\n")
    provision(dsn, args.name, KEYS)


if __name__ == "__main__":
    main()

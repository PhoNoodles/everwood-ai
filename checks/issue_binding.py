"""Operator-only creation of two independent service keys for one public KB."""

import argparse
import hashlib
import os
from pathlib import Path
from secrets import token_hex
from uuid import UUID

import psycopg


def issue(dsn: str, tenant: UUID, base: UUID, output: Path) -> None:
    with psycopg.connect(dsn) as db:
        if not db.execute(
            """select k.id from knowledge_bases k join tenants t on t.id=k.tenant_id
            where k.id=%s and t.id=%s and k.audience='customer'
            and t.is_active and k.is_active and k.model_id is not null
            for update of k""",
            (base, tenant),
        ).fetchone():
            raise ValueError("Expected an active customer base in this tenant")
        with os.fdopen(
            os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
            "w",
            encoding="ascii",
        ) as stream:
            for label in ("QUERY", "DOCUMENTS"):
                token = token_hex(32)
                db.execute(
                    """insert into rag.credentials(digest,tenant_id,base_id,admin)
                    values(%s,%s,%s,%s)""",
                    (
                        hashlib.sha256(token.encode()).hexdigest(),
                        tenant,
                        base,
                        label == "DOCUMENTS",
                    ),
                )
                stream.write(f"{label}={token}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tenant", type=UUID)
    parser.add_argument("base", type=UUID)
    args = parser.parse_args()
    try:
        issue(
            os.environ["EVERWOOD_OPERATOR_DSN"],
            args.tenant,
            args.base,
            Path(".env.binding"),
        )
    except OSError, KeyError, ValueError, psycopg.Error:
        raise SystemExit(
            "Binding issuance failed. Check operator settings and output path."
        ) from None

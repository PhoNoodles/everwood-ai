"""Logical backup rehearsal for the isolated synthetic QA stack only."""

import os
import secrets
import shutil
import subprocess
import time

SOURCE = "everwood-qa-mvp"
IMAGE = "public.ecr.aws/supabase/postgres:17.12.0.006"
TABLES = (
    "public.tenants",
    "public.tenant_memberships",
    "public.knowledge_bases",
    "public.documents",
    "public.document_versions",
    "rag.chunks",
    "rag.embeddings",
    "rag.jobs",
    "rag.models",
    "rag.originals",
    "rag.credentials",
    "rag.limits",
    "rag.provider_limits",
    "rag.retention_events",
    "rag.usage_events",
)


def docker(*args, data=None, env=None):
    binary = shutil.which("docker")
    if not binary:
        raise RuntimeError("Docker required")
    p = subprocess.run(  # noqa: S603 - fixed Docker commands, no host shell
        [binary, *args],
        input=data,
        capture_output=True,
        env=env,
        timeout=120,
        check=False,
    )
    if p.returncode:
        raise RuntimeError(f"Docker {args[0]} failed, diagnostics withheld")
    return p.stdout


def query(container, statement):
    return docker(
        "exec",
        "-i",
        container,
        "psql",
        "-X",
        "-At",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        "postgres",
        "-d",
        "postgres",
        data=statement.encode(),
    )


def fingerprint(container):
    # MD5 only compares ordered row digests within the isolated exercise.
    return query(
        container,
        "\n".join(
            f"select count(*),md5(string_agg(x,'' order by x)) from "  # noqa: S608
            f"(select md5(to_jsonb(t)::text) as x from {table} t) parts;"
            for table in TABLES
        ),
    )


def main():
    if (
        query(
            SOURCE,
            """select not exists(select from tenants where name<>'Synthetic')
                      and not exists(select from auth.users);""",
        ).strip()
        != b"t"
    ):
        raise RuntimeError("Synthetic QA database required")
    baseline = fingerprint(SOURCE)
    started = time.monotonic()
    archive = docker(
        "exec",
        SOURCE,
        "pg_dump",
        "-U",
        "postgres",
        "-d",
        "postgres",
        "-Fc",
        "-n",
        "public",
        "-n",
        "rag",
    )
    dump_time = time.monotonic() - started
    target = (
        docker(
            "run",
            "--rm",
            "-d",
            "--network",
            "none",
            "-e",
            "POSTGRES_PASSWORD",
            IMAGE,
            env={**os.environ, "POSTGRES_PASSWORD": secrets.token_hex(32)},
        )
        .decode()
        .strip()
    )
    try:
        for _ in range(45):
            time.sleep(1)
            try:
                docker(
                    "exec", target, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"
                )
            except RuntimeError:
                continue
            break
        query(
            target,
            """create role everwood_api login noinherit nobypassrls;
            create role everwood_worker login noinherit nobypassrls;
            create extension vector with schema extensions;
            grant usage on schema extensions to everwood_api,everwood_worker;
            grant everwood_api to postgres;""",
        )
        # public already exists on a fresh Supabase installation.
        toc = docker("exec", "-i", target, "pg_restore", "-l", data=archive)
        filtered = b"\n".join(
            line
            for line in toc.splitlines()
            if b" SCHEMA - public " not in line and b" DEFAULT ACL " not in line
        )
        docker(
            "exec", "-i", target, "sh", "-c", "cat > /tmp/restore.list", data=filtered
        )
        started = time.monotonic()
        docker(
            "exec",
            "-i",
            target,
            "pg_restore",
            "-U",
            "postgres",
            "-d",
            "postgres",
            "--single-transaction",
            "-L",
            "/tmp/restore.list",  # noqa: S108 - fresh disposable target container
            data=archive,
        )
        restore_time = time.monotonic() - started
        if fingerprint(target) != baseline:
            raise RuntimeError("Restored row mismatch or concurrent changes")
        if (
            query(
                target, "set role everwood_api; select count(*) from rag.chunks;"
            ).splitlines()[-1]
            != b"0"
        ):
            raise RuntimeError("Unexpected visibility")
        print(
            "Matched tables",
            len(TABLES),
            "bytes",
            len(archive),
            "seconds",
            round(dump_time, 3),
            round(restore_time, 3),
        )
    finally:
        docker("stop", target)


if __name__ == "__main__":
    main()

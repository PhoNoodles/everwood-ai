"""Fresh isolated Supabase container only. Never reset an existing schema."""

from pathlib import Path
from secrets import token_hex

import psycopg
from dotenv import dotenv_values
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo


def dsn() -> str:
    value = dotenv_values(".env.mvp-test")["TEST_DSN"]
    if not value or conninfo_to_dict(value).get("host") != "127.0.0.1":
        raise RuntimeError("Use a disposable local database")
    return value


def initialize(url: str | None = None, output: Path = Path(".env.mvp-test")) -> None:
    original = url or dsn()
    with psycopg.connect(original) as db:
        for path in sorted(Path("supabase/migrations").glob("*.sql")):
            db.execute(path.read_text(encoding="utf-8-sig"))
        with output.open("a", encoding="utf8") as f:
            for role in ("everwood_api", "everwood_worker"):
                secret = token_hex(32)
                db.execute(
                    sql.SQL("alter role {} password {}").format(
                        sql.Identifier(role), sql.Literal(secret)
                    )
                )
                value = make_conninfo(original, user=role, password=secret)
                print(f"{role}='{value}'", file=f)


if __name__ == "__main__":
    initialize()

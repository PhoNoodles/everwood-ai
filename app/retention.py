"""Claim expired data in short transactions. Remote failures defer local erasure."""

from uuid import UUID

import httpx

from app.core.config import Settings
from app.repositories.database import Pool, one


async def sweep(
    pool: Pool, s: Settings, client: httpx.AsyncClient, document: UUID | None = None
) -> bool:
    async with pool.connection() as db:
        item = await (
            await db.execute(
                """with due as (
              select id from documents where withdrawn_at is not null
              and withdrawn_at<=clock_timestamp()-interval '720 hours'
              and purge_after<=now() and (%s::uuid is null or id=%s)
              order by purge_after for update skip locked limit 1)
              update documents d set purge_after=now()+interval '15 minutes'
              from due where d.id=due.id returning d.id,d.withdrawn_at,
              d.knowledge_base_id""",
                (document, document),
            )
        ).fetchone()
        if not item:
            return False
        versions = await (
            await db.execute(
                """select v.id,v.storage_path,
            v.archive_origin,k.tenant_id from document_versions v
            join knowledge_bases k on k.id=%s where v.document_id=%s""",
                (item["knowledge_base_id"], item["id"]),
            )
        ).fetchall()

    paths = []
    for row in versions:
        if row["archive_origin"] == "":
            continue
        expected = f"{row['tenant_id']}/{item['knowledge_base_id']}/{row['id']}"
        if (
            not s.storage_url
            or row["archive_origin"] != s.storage_url
            or row["storage_path"] != expected
        ):
            raise ValueError("Archive inventory needs review")
        paths.append(expected)
    if paths:
        if not s.storage_jwt or not s.storage_key:
            raise ValueError("Archive credentials missing")
        headers = {
            "apikey": s.storage_key.get_secret_value(),
            "Authorization": "Bearer " + s.storage_jwt.get_secret_value(),
        }
        for start in range(0, len(paths), 100):
            batch = paths[start : start + 100]
            response = await client.request(
                "DELETE",
                f"{s.storage_url}/storage/v1/object/everwood-originals",
                json={"prefixes": batch},
                headers=headers,
                timeout=30,
            )
            response.raise_for_status()
            confirmed = {obj["name"] for obj in response.json()}
            if not confirmed.issubset(batch):
                raise ValueError("Unexpected object")
            async with pool.connection() as db:
                await db.execute(
                    """update document_versions set archive_origin=''
                    where document_id=%s and storage_path=any(%s::text[])""",
                    (item["id"], list(confirmed)),
                )
            if len(confirmed) != len(batch):
                raise ValueError("Unconfirmed archive removal")
    async with pool.connection() as db:
        row = await one(
            db,
            "select rag.finish_purge(%s,%s) as purged",
            (item["id"], item["withdrawn_at"]),
        )
        return bool(row["purged"])

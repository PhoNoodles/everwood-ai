"""One lease per bounded unit of work. Only the current fence can commit."""

import asyncio
import logging
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import httpx

from app.core.config import load_settings
from app.core.logging import configure_logging
from app.ingestion import Parts, Pipeline, extract
from app.providers.models import Models, Space, retry_delay
from app.repositories.database import Connection, Pool, Row, database, one
from app.repositories.usage import Limited, Scope, account
from app.retention import sweep
from app.storage import archive


class LostLease(Exception):
    pass


class Worker:
    def __init__(self, pool: Pool, models: Models) -> None:
        self.pool = pool
        self.models = models

    async def claim(self, version: UUID | None = None) -> Row | None:
        async with self.pool.connection() as db:
            return await (
                await db.execute(
                    """
                with candidate as (
                  select j.id,k.tenant_id from rag.jobs j
                  join document_versions v on v.id=j.version_id
                  join documents d on d.id=v.document_id
                  join knowledge_bases k on k.id=d.knowledge_base_id
                  join tenants t on t.id=k.tenant_id
                  where t.is_active and k.is_active and j.available_at<=now()
                  and d.withdrawn_at is null
                  and j.state in ('leased','queued')
                  and (%s::uuid is null or j.version_id=%s)
                  order by j.priority desc,j.available_at,j.id
                  for update of j skip locked limit 1
                )
                update rag.jobs j set state='leased', fence=fence+1,
                available_at=now()+interval '180 seconds', attempts=attempts+1
                from candidate c where c.id=j.id returning j.*,c.tenant_id
            """,
                    (version, version),
                )
            ).fetchone()

    @asynccontextmanager
    async def fenced(self, job: Row) -> AsyncIterator[Connection]:
        async with self.pool.connection() as db:
            current = await (
                await db.execute(
                    """select id from rag.jobs
                where id=%s and fence=%s and state='leased'
                and available_at>clock_timestamp() and exists(
                   select from document_versions v
                   join documents d on d.id=v.document_id
                   where v.id=jobs.version_id and d.withdrawn_at is null)
                for update""",
                    (job["id"], job["fence"]),
                )
            ).fetchone()
            if current is None:
                raise LostLease
            yield db

    async def fail(self, job: Row) -> None:
        async with self.fenced(job) as db:
            terminal = job["attempts"] >= 4
            await db.execute(
                """update rag.jobs set state=%s,
                available_at=now()+make_interval(secs=>%s)
                where id=%s""",
                (
                    "failed" if terminal else "queued",
                    retry_delay(job["attempts"]),
                    job["id"],
                ),
            )
            if terminal and job["kind"] == "ingest":
                await db.execute(
                    """update document_versions
                set processing_status='failed' where id=%s""",
                    (job["version_id"],),
                )

    async def prepare(self, job: Row) -> None:
        async with self.fenced(job) as db:
            source = await one(
                db,
                """select v.pipeline,v.mime_type,o.content,v.file_hash,v.storage_path
            from rag.originals o join document_versions v on v.id=o.version_id
            where v.id=%s""",
                (job["version_id"],),
            )
            if self.models.settings.storage_url:
                await one(
                    db,
                    """update document_versions set archive_origin=%s
                  where id=%s and archive_origin in ('',%s) returning id""",
                    (
                        self.models.settings.storage_url,
                        job["version_id"],
                        self.models.settings.storage_url,
                    ),
                )
        await archive(
            self.models.settings,
            self.models.embedding.client,
            source["storage_path"],
            bytes(source["content"]),
            source["mime_type"],
            source["file_hash"],
        )
        chunks = await asyncio.to_thread(
            extract,
            bytes(source["content"]),
            source["mime_type"],
            Pipeline.model_validate(source["pipeline"]),
        )
        await self.persist(job, chunks)

    async def persist(self, job: Row, chunks: Parts) -> None:
        async with self.fenced(job) as db:
            await db.cursor().executemany(
                """insert into rag.chunks
                (version_id,ordinal,page,body) values(%s,%s,%s,%s)
                on conflict(version_id,ordinal) do nothing""",
                [
                    (job["version_id"], i, page, text)
                    for i, (page, text) in enumerate(chunks)
                ],
            )
            await db.execute(
                """update document_versions set processing_status='processing'
                where id=%s""",
                (job["version_id"],),
            )
            await db.execute(
                """update rag.jobs set state='queued',attempts=0,
                total=%s,available_at=now() where id=%s""",
                (len(chunks), job["id"]),
            )

    async def batch(self, job: Row) -> None:
        version = job["version_id"]
        model = job["model_id"]
        async with self.pool.connection() as db:
            space = Space.model_validate(
                (await one(db, "select spec from rag.models where id=%s", (model,)))[
                    "spec"
                ]
            )
            chunks = await (
                await db.execute(
                    """select c.id,c.body from rag.chunks c
                where c.version_id=%s and not exists(select from rag.embeddings e
                where e.chunk_id=c.id and e.model_id=%s)
                order by ordinal limit %s""",
                    (version, model, self.models.settings.batch_size),
                )
            ).fetchall()
        vectors = await self.models.encoder(space).embed_documents(
            [c["body"] for c in chunks]
        )
        async with self.fenced(job) as db:
            if chunks:
                await db.cursor().executemany(
                    """insert into rag.embeddings
                    (chunk_id,model_id,embedding) values(%s,%s,%s::vector)
                    on conflict(chunk_id,model_id) do nothing""",
                    [
                        (c["id"], model, str(v))
                        for c, v in zip(chunks, vectors, strict=True)
                    ],
                )
            progress = await one(
                db,
                """select count(*) as total,count(e.chunk_id) as n
            from rag.chunks c left join rag.embeddings e on e.chunk_id=c.id
            and e.model_id=%s where c.version_id=%s""",
                (model, version),
            )
            if not progress["total"]:
                raise ValueError("No chunks")
            done = progress["total"] == progress["n"]
            if done and job["kind"] == "ingest":
                await self.publish(db, job, progress["total"])
            await db.execute(
                """update rag.jobs set state=%s,attempts=0,available_at=now(),
                completed=%s,total=%s where id=%s""",
                (
                    "done" if done else "queued",
                    progress["n"],
                    progress["total"],
                    job["id"],
                ),
            )

    async def publish(self, db: Connection, job: Row, total: int) -> None:
        version = job["version_id"]
        kb = await one(
            db,
            """select k.*,d.id as doc,v.version_number
            from knowledge_bases k join documents d on d.knowledge_base_id=k.id
            join document_versions v on v.document_id=d.id
            where v.id=%s and k.model_id=%s and d.withdrawn_at is null
            for update of k""",
            (version, job["model_id"]),
        )
        await db.execute(
            """update document_versions set processing_status='ready'
            where id=%s""",
            (version,),
        )
        await db.execute(
            """update documents d set active_version_id=%s,
            is_published=auto_publish where d.id=%s and not exists(
            select from document_versions a where a.id=d.active_version_id
            and a.version_number>%s)""",
            (version, kb["doc"], kb["version_number"]),
        )
        for model in {kb["target_id"], kb["previous_id"]} - {None, job["model_id"]}:
            await db.execute(
                """insert into rag.jobs
                (version_id,model_id,kind,priority,total)
                values(%s,%s,'backfill',1,%s) on conflict do nothing""",
                (version, model, total),
            )

    async def step(self, version: UUID | None = None) -> bool:
        job = await self.claim(version)
        if not job:
            return False
        try:
            scope = Scope(self.pool, job["tenant_id"], retry=job["attempts"] > 1)
            # Leave recovery time before the 180s lease, even with slow providers.
            async with asyncio.timeout(150), account(scope, job["kind"]):
                if job["attempts"] > 4:
                    await self.fail(job)
                elif job["kind"] == "ingest" and not job["total"]:
                    await self.prepare(job)
                else:
                    await self.batch(job)
        except Limited as limit:
            async with self.pool.connection() as db:
                await db.execute(
                    """update rag.jobs set state='queued',
                    attempts=attempts-1,available_at=now()+make_interval(secs=>%s)
                    where id=%s and fence=%s and state='leased'
                    and available_at>clock_timestamp()""",
                    (limit.wait, job["id"], job["fence"]),
                )
        except LostLease:
            return True
        except Exception as exc:
            logging.getLogger(__name__).warning("Job failed (%s)", type(exc).__name__)
            try:
                await self.fail(job)
            except LostLease:
                return True
        return True


async def run() -> None:
    s = load_settings()
    configure_logging(s.log_level, include_exception_messages=False)
    async with database(s, "everwood_worker") as pool, httpx.AsyncClient() as client:
        if pool is None:
            raise RuntimeError("Worker database required")
        worker = Worker(pool, Models(s, client))
        next_sweep = 0.0
        while True:
            if time.monotonic() >= next_sweep:
                try:
                    await sweep(pool, s, client)
                except Exception as exc:
                    logging.getLogger(__name__).error(
                        "Retention deferred (%s)", type(exc).__name__
                    )
                next_sweep = time.monotonic() + 60
            if not await worker.step():
                await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(
        run(),
        loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
    )

import hashlib
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from psycopg.types.json import Jsonb

from app.api.v1.knowledge import Identity
from app.ingestion import Pipeline, validate
from app.repositories.database import Row, one

router = APIRouter(prefix="/bases/{base}/documents", tags=["documents"])


@router.post(
    "",
    status_code=202,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                t: {"schema": {"type": "string", "format": "binary"}}
                for t in ("application/pdf", "text/plain")
            },
        }
    },
)
async def upload(
    base: UUID,
    request: Request,
    access: Identity,
    x_filename: Annotated[str, Header(pattern=r"^[A-Za-z0-9][A-Za-z0-9_. -]{0,119}$")],
    document: UUID | None = None,
    publish: bool = False,
) -> Row:
    s = request.app.state.settings
    async with access.transaction(admin=True) as (db, tenant):
        await one(
            db,
            """select id from knowledge_bases
            where id=%s and tenant_id=%s and is_active""",
            (base, tenant),
        )
    mime = request.headers.get("content-type", "").split(";")[0].lower()
    buf = bytearray()
    async for part in request.stream():
        if len(buf) + len(part) > s.upload_bytes:
            raise HTTPException(413, "Upload too large")
        buf.extend(part)
    data = bytes(buf)
    try:
        validate(data, mime)
    except ValueError:
        raise HTTPException(415, "Expected a PDF or UTF-8 text") from None
    if not x_filename.lower().endswith(".pdf" if mime == "application/pdf" else ".txt"):
        raise HTTPException(415, "Invalid extension")
    digest = hashlib.sha256(data).hexdigest()
    pipeline = Pipeline(size=s.chunk_chars, overlap=s.overlap_chars)
    async with access.transaction(admin=True) as (db, tenant):
        kb = await one(
            db,
            """select model_id from knowledge_bases
        where id=%s and tenant_id=%s and is_active and model_id is not null
        for update""",
            (base, tenant),
        )
        duplicate = await (
            await db.execute(
                """select v.document_id,v.id as version_id
            from documents d join document_versions v on d.id=v.document_id
            where d.knowledge_base_id=%s and v.file_hash=%s and d.withdrawn_at is null
            and v.processing_status<>'failed' and
            (v.id=d.active_version_id or
             v.processing_status in ('processing','pending'))
            limit 1""",
                (base, digest),
            )
        ).fetchone()
        if duplicate:
            return {**duplicate, "duplicate": True}
        if document is None:
            document = uuid4()
            await db.execute(
                """insert into documents(id,knowledge_base_id,name,auto_publish)
                values(%s,%s,%s,%s)""",
                (document, base, x_filename, publish),
            )
        else:
            await one(
                db,
                """select id from documents where id=%s
                and knowledge_base_id=%s and withdrawn_at is null for update""",
                (document, base),
            )
            if publish:
                await db.execute(
                    "update documents set auto_publish=true where id=%s", (document,)
                )
        version = uuid4()
        await db.execute(
            """insert into document_versions
            (id,document_id,version_number,file_name,file_hash,storage_path,
            file_size_bytes,mime_type,pipeline)
            select %s,%s,coalesce(max(version_number),0)+1,%s,%s,%s,%s,%s,%s
            from document_versions where document_id=%s""",
            (
                version,
                document,
                x_filename,
                digest,
                f"{tenant}/{base}/{version}",
                len(data),
                mime,
                Jsonb(pipeline.model_dump()),
                document,
            ),
        )
        await db.execute("insert into rag.originals values(%s,%s)", (version, data))
        await db.execute(
            """insert into rag.jobs(version_id,model_id,kind)
            values(%s,%s,'ingest')""",
            (version, kb["model_id"]),
        )
        return {"document_id": document, "version_id": version, "duplicate": False}


@router.get("")
async def status(base: UUID, access: Identity) -> list[Row]:
    async with access.transaction(admin=True) as (db, tenant):
        return await (
            await db.execute(
                """select d.id as document_id,d.name,
        d.is_published,d.withdrawn_at,
        d.withdrawn_at+interval '720 hours' as restore_until,
        d.active_version_id,v.id as version_id,v.version_number,
        v.processing_status,j.model_id,j.kind,j.state,j.completed,j.total,j.attempts
        from knowledge_bases k join documents d on d.knowledge_base_id=k.id
        join document_versions v on v.document_id=d.id
        left join rag.jobs j on j.version_id=v.id where k.id=%s and k.tenant_id=%s
        order by d.created_at desc,v.version_number desc""",
                (base, tenant),
            )
        ).fetchall()


@router.patch("/{document}")
async def publication(
    base: UUID, document: UUID, published: bool, access: Identity
) -> Row:
    async with access.transaction(admin=True) as (db, tenant):
        await one(
            db,
            """select id from knowledge_bases where id=%s
            and tenant_id=%s for update""",
            (base, tenant),
        )
        return await one(
            db,
            """update documents set auto_publish=%s,
        is_published=(%s and active_version_id is not null)
        where id=%s and knowledge_base_id=%s and withdrawn_at is null
        and (not %s or active_version_id is null or exists(
          select from rag.jobs j join knowledge_bases k on k.model_id=j.model_id
          where k.id=documents.knowledge_base_id and j.version_id=active_version_id
          and j.state='done'))
        returning id,is_published,auto_publish""",
            (published, published, document, base, published),
        )


@router.delete("/{document}")
async def withdraw(base: UUID, document: UUID, access: Identity) -> Row:
    async with access.transaction(admin=True) as (db, tenant):
        await one(
            db,
            """select id from knowledge_bases
            where id=%s and tenant_id=%s for update""",
            (base, tenant),
        )
        return await one(
            db,
            """update documents set is_published=false,
            auto_publish=false,withdrawn_at=coalesce(withdrawn_at,statement_timestamp()),
            purge_after=coalesce(purge_after,statement_timestamp()+interval '720 hours')
            where id=%s and knowledge_base_id=%s returning id,withdrawn_at,
            withdrawn_at+interval '720 hours' as restore_until""",
            (document, base),
        )


@router.post("/{document}/restore")
async def restore(base: UUID, document: UUID, access: Identity) -> Row:
    async with access.transaction(admin=True) as (db, tenant):
        kb = await one(
            db,
            """select model_id,target_id,previous_id from knowledge_bases
            where id=%s and tenant_id=%s for update""",
            (base, tenant),
        )
        await one(
            db,
            """select id from documents where id=%s and knowledge_base_id=%s
            and withdrawn_at is not null for update""",
            (document, base),
        )
        doc = await one(
            db,
            """update documents set withdrawn_at=null,purge_after=null
            where id=%s and withdrawn_at>clock_timestamp()-interval '720 hours'
            returning id,is_published,active_version_id""",
            (document,),
        )
        await db.execute(
            """update rag.jobs j set fence=fence+1,state='queued',
            available_at=now(),model_id=%s,attempts=0,completed=0
            from document_versions v where v.document_id=%s and v.id=j.version_id
            and j.kind='ingest' and j.state in ('queued','leased')""",
            (kb["model_id"], document),
        )
        if doc["active_version_id"]:
            for model in set(kb.values()) - {None}:
                await db.execute(
                    """insert into rag.jobs
                  (version_id,model_id,kind,priority,total)
                  select version_id,%s,'backfill',1,count(*) from rag.chunks
                  where version_id=%s group by version_id on conflict do nothing""",
                    (model, doc["active_version_id"]),
                )
        return doc


@router.get("/{document}/history")
async def history(base: UUID, document: UUID, access: Identity) -> list[Row]:
    async with access.transaction(admin=True) as (db, tenant):
        return await (
            await db.execute(
                """select event,happened_at
            from rag.retention_events where tenant_id=%s and base_id=%s
            and document_id=%s order by happened_at""",
                (tenant, base, document),
            )
        ).fetchall()

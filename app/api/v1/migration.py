import time
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.v1.knowledge import Identity, register
from app.providers.models import Models, Space
from app.repositories.database import Connection, Row, one
from app.repositories.retrieval import Index, semantic

router = APIRouter(prefix="/bases/{base}/migration", tags=["migration"])


async def locked(db: Connection, tenant: UUID, base: UUID) -> Row:
    return await one(
        db,
        """select model_id,target_id,previous_id,retrieval
        from knowledge_bases where id=%s and tenant_id=%s and is_active
        and model_id is not null for update""",
        (base, tenant),
    )


@router.get("")
async def status(base: UUID, access: Identity) -> Row:
    async with access.transaction(admin=True) as (db, tenant):
        kb = await locked(db, tenant, base)
        kb["spaces"] = await (
            await db.execute(
                """select id,spec from rag.models
            where id in (%s,%s,%s)""",
                (kb["model_id"], kb["target_id"], kb["previous_id"]),
            )
        ).fetchall()
        return kb


@router.post("")
async def start(base: UUID, body: Space, access: Identity, request: Request) -> Row:
    s = request.app.state.settings
    if body.provider == "gemini" and not (s.hosted_synthetic and s.gemini_key):
        raise HTTPException(409, "Hosted testing is disabled")
    async with access.transaction(admin=True) as (db, tenant):
        kb = await locked(db, tenant, base)
        model = await register(db, body)
        if model == kb["model_id"] or kb["target_id"] not in (None, model):
            raise HTTPException(409, "Conflicting migration")
        await db.execute(
            "update knowledge_bases set target_id=%s where id=%s", (model, base)
        )
        await db.execute(
            """insert into rag.jobs(version_id,model_id,kind,priority,total)
            select d.active_version_id,%s,'backfill',1,count(c.id)
            from documents d join rag.chunks c on c.version_id=d.active_version_id
            where d.knowledge_base_id=%s and d.withdrawn_at is null
            group by d.active_version_id
            on conflict(version_id,model_id) do update set
            attempts=0,state='queued',available_at=now()
            where rag.jobs.state='failed'""",
            (model, base),
        )
        return {"target_id": model}


@router.delete("")
async def cancel(base: UUID, access: Identity) -> Row:
    async with access.transaction(admin=True) as (db, tenant):
        await locked(db, tenant, base)
        return await one(
            db,
            """update knowledge_bases set target_id=null
            where id=%s returning id""",
            (base,),
        )


class Probe(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    document: UUID
    k: int = Field(default=1, ge=1, le=10)


class Switch(BaseModel):
    expected: UUID
    rollback: bool = False
    probes: list[Probe] = Field(min_length=1, max_length=5)
    max_ms: int = Field(default=15000, ge=1, le=60000)


async def snapshot(db: Connection, tenant: UUID, base: UUID, body: Switch) -> Row:
    kb = await locked(db, tenant, base)
    chosen = kb["previous_id"] if body.rollback else kb["target_id"]
    if chosen != body.expected or (body.rollback and kb["target_id"]):
        raise HTTPException(409, "Unexpected target")
    state = await one(
        db,
        """select
        exists(select from documents d join document_versions v on v.document_id=d.id
            where d.knowledge_base_id=%s and d.withdrawn_at is null
            and v.processing_status in
            ('processing','pending')) as busy,
        array_agg((d.id,d.active_version_id,d.is_published)::text order by d.id)
            as versions,
        bool_or(d.active_version_id is not null and
            (c.id is null or e.chunk_id is null)) as missing
        from documents d left join rag.chunks c on c.version_id=d.active_version_id
        left join rag.embeddings e on e.chunk_id=c.id and e.model_id=%s
        where d.knowledge_base_id=%s and d.withdrawn_at is null""",
        (base, chosen, base),
    )
    if state["busy"] or state["missing"]:
        raise HTTPException(409, "Ingestion or backfill incomplete")
    kb.update(state)
    return kb


@router.post("/switch")
async def switch(base: UUID, body: Switch, access: Identity, request: Request) -> Row:
    models: Models = request.app.state.models
    async with access.transaction(admin=True) as (db, tenant):
        before = await snapshot(db, tenant, base, body)
        index = Index.model_validate(
            await one(
                db,
                """select id as model,
            spec as space,%s::uuid as base,'{}'::jsonb as retrieval
            from rag.models where id=%s""",
                (base, body.expected),
            )
        )
    timings = []
    for probe in body.probes:
        start_time = time.monotonic()
        vector = await models.encoder(index.space).embed_query(probe.question)
        hits = await semantic(access, index, vector, probe.k)
        elapsed = round((time.monotonic() - start_time) * 1000, 2)
        if elapsed > body.max_ms or probe.document not in {h.document for h in hits}:
            raise HTTPException(409, "Retrieval probe failed")
        timings.append(elapsed)
    async with access.transaction(admin=True) as (db, tenant):
        if before != await snapshot(db, tenant, base, body):
            raise HTTPException(409, "Corpus changed during validation")
        result = await one(
            db,
            """update knowledge_bases set previous_id=model_id,
            model_id=%s,target_id=null where id=%s returning model_id,previous_id""",
            (body.expected, base),
        )
        return {**result, "probe_ms": timings}

from uuid import UUID

from psycopg import sql
from pydantic import BaseModel

from app.providers.models import Space
from app.repositories.database import Access, one


class Index(BaseModel):
    retrieval: dict[str, object]
    base: UUID
    model: UUID
    space: Space


class Resolved(Index):
    tenant: UUID
    revision: int
    audience: str
    admin: bool


class Hit(BaseModel):
    chunk: UUID
    document: UUID
    version: UUID
    name: str
    ordinal: int
    page: int | None
    body: str
    score: float


async def resolve(access: Access, base: UUID) -> Resolved:
    async with access.transaction() as (db, tenant):
        row = await one(
            db,
            """select k.id as base,m.id as model,m.spec as space,k.retrieval,
            k.tenant_id as tenant,k.revision,k.audience,
            rag.scope(true) is not null as admin
            from knowledge_bases k join rag.models m on m.id=k.model_id
            where k.tenant_id=%s and k.id=%s and k.is_active""",
            (tenant, base),
        )
        return Resolved.model_validate(row)


# Materialize the allowed set before applying any ranking function.
_SCOPE = sql.SQL("""
with allowed as materialized (
 select c.id as chunk,d.id as document,v.id as version,k.revision,k.model_id,
 v.file_name as name,c.ordinal,c.page,c.body,c.terms,e.embedding
 from knowledge_bases k
 join documents d on d.knowledge_base_id=k.id
 join document_versions v on v.id=d.active_version_id and v.document_id=d.id
 join rag.chunks c on c.version_id=v.id
 join rag.embeddings e on e.chunk_id=c.id
 where k.tenant_id=%s and k.id=%s and k.is_active and e.model_id=%s
 and (e.model_id in (k.model_id,k.previous_id)
      or (k.tenant_id=rag.scope(true) and e.model_id=k.target_id))
 and (k.audience='customer' or k.tenant_id=rag.scope(true))
 and d.withdrawn_at is null and d.is_published and v.processing_status='ready'
""")
AUTHORIZED = _SCOPE + sql.SQL(")")


async def semantic(
    access: Access, index: Index, vector: list[float], limit: int
) -> list[Hit]:
    async with access.transaction() as (db, tenant):
        rows = await (
            await db.execute(
                AUTHORIZED
                + sql.SQL("""
            select chunk,document,version,name,ordinal,page,body,
            1-(embedding <=> %s::vector) as score from allowed
            order by score desc,body,ordinal,chunk limit %s"""),
                (tenant, index.base, index.model, str(vector), limit),
            )
        ).fetchall()
        return [Hit.model_validate(r) for r in rows]


async def visible_rows(
    access: Access, index: Resolved, ids: list[UUID], *, content: bool = False
) -> list[dict[str, object]]:
    """One snapshot must authorize the entire original candidate set."""
    if not ids:
        return []
    columns = sql.SQL(
        "chunk,document,version,name,ordinal,page,body" if content else "chunk"
    )
    async with access.transaction() as (db, tenant):
        if tenant != index.tenant:
            return []
        result = await (
            await db.execute(
                _SCOPE
                + sql.SQL(""" and c.id=any(%s::uuid[])
                    and k.model_id=%s and k.revision=%s
                    and (rag.scope(true) is not null)=%s)
                    select {} from allowed""").format(columns),
                (
                    tenant,
                    index.base,
                    index.model,
                    ids,
                    index.model,
                    index.revision,
                    index.admin,
                ),
            )
        ).fetchall()
        return result if len(result) == len(ids) else []


async def still_visible(access: Access, index: Resolved, hits: list[Hit]) -> bool:
    return not hits or bool(await visible_rows(access, index, [h.chunk for h in hits]))


async def keyword(access: Access, index: Index, question: str, limit: int) -> list[Hit]:
    async with access.transaction() as (db, tenant):
        rows = await (
            await db.execute(
                AUTHORIZED
                + sql.SQL("""
            , query as (select websearch_to_tsquery('english',%s) as q)
            select chunk,document,version,name,ordinal,page,body,
            ts_rank_cd(terms,q) as score from allowed,query where terms @@ q
            order by score desc,body,ordinal,chunk limit %s"""),
                (tenant, index.base, index.model, " OR ".join(question.split()), limit),
            )
        ).fetchall()
        return [Hit.model_validate(r) for r in rows]

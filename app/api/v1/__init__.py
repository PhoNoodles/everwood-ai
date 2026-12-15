"""Version 1 of the business API. Feature routers are included here."""

from fastapi import APIRouter

from app.api.errors import ErrorResponse
from app.api.v1 import chat, documents, knowledge, migration, search, usage
from app.api.v1.knowledge import Identity
from app.repositories.database import Row, one

router = APIRouter(
    prefix="/api/v1",
    responses={422: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)

router.include_router(chat.router)
router.include_router(knowledge.router)
router.include_router(documents.router)
router.include_router(search.router)
router.include_router(migration.router)
router.include_router(usage.router)


@router.get("/metrics", tags=["operations"])
async def metrics(access: Identity) -> Row:
    async with access.transaction(admin=True) as (db, tenant):
        return await one(
            db,
            """select count(*) as jobs,
          count(*) filter(where j.state='queued') as queued,
          count(*) filter(where j.state='leased') as leased,
          count(*) filter(where j.state='failed') as failed,
          count(*) filter(where j.state='done') as done,
          coalesce(sum(j.completed),0)::bigint as embeddings_completed
          from rag.jobs j join document_versions v on v.id=j.version_id
          join documents d on d.id=v.document_id
          join knowledge_bases k on k.id=d.knowledge_base_id
          where k.tenant_id=%s""",
            (tenant,),
        )

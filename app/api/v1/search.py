from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.knowledge import Identity
from app.grounding import Answer, clarification, ground, needs_context
from app.providers.models import Models
from app.ranking import Options, rank
from app.repositories.database import one
from app.repositories.retrieval import Hit, Index, resolve, still_visible

router = APIRouter(prefix="/bases/{base}", tags=["retrieval"])


class Question(BaseModel):
    mode: Literal["semantic", "keyword", "hybrid"] | None = None
    rerank: bool | None = None
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=1000, pattern=r"^[^\x00]+$")
    k: int | None = Field(default=None, ge=1, le=20)


@router.post("/search")
async def search(
    base: UUID, body: Question, request: Request, access: Identity
) -> list[Hit]:
    models: Models = request.app.state.models
    index = await resolve(access, base)
    return await retrieve(access, index, models, body)


async def retrieve(
    access: Identity, index: Index, models: Models, body: Question
) -> list[Hit]:
    s = models.settings
    config = {
        "mode": s.search_mode,
        "k": s.top_k,
        "candidates": s.candidates,
        "rrf": s.rrf,
        **index.retrieval,
        **body.model_dump(exclude={"question"}, exclude_none=True),
    }
    return await rank(
        access, index, models, body.question, Options.model_validate(config)
    )


@router.put("/retrieval")
async def configure(base: UUID, body: Options, access: Identity) -> Options:
    async with access.transaction(admin=True) as (db, tenant):
        await one(
            db,
            """update knowledge_bases set retrieval=%s
        where id=%s and tenant_id=%s returning id""",
            (Jsonb(body.model_dump(exclude_unset=True)), base, tenant),
        )
        return body


@router.post("/chat")
async def grounded_chat(
    base: UUID, body: Question, request: Request, response: Response, access: Identity
) -> Answer:
    """Answer one standalone question. Send only the current question and options."""
    response.headers["Cache-Control"] = "private, no-store"
    models: Models = request.app.state.models
    index = await resolve(access, base)
    if models.settings.early_clarification and needs_context(body.question):
        return clarification()
    hits = await retrieve(access, index, models, body)
    result = await ground(models, body.question, hits)
    return result if await still_visible(access, index, hits) else Answer()

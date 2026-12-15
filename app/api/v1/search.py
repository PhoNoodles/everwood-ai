from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.knowledge import Identity
from app.grounding import Answer, ground
from app.providers.models import Models
from app.repositories.retrieval import Hit, Index, resolve, semantic, still_visible

router = APIRouter(prefix="/bases/{base}", tags=["retrieval"])


class Question(BaseModel):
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
    vector = await models.encoder(index.space).embed_query(body.question)
    return await semantic(access, index, vector, body.k or models.settings.top_k)


@router.post("/chat")
async def grounded_chat(
    base: UUID, body: Question, request: Request, access: Identity
) -> Answer:
    models: Models = request.app.state.models
    index = await resolve(access, base)
    hits = await retrieve(access, index, models, body)
    result = await ground(models, body.question, hits)
    return result if await still_visible(access, index, hits) else Answer()

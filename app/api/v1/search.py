from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.knowledge import Identity
from app.providers.models import Models
from app.repositories.retrieval import Hit, resolve, semantic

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
    vector = await models.encoder(index.space).embed_query(body.question)
    return await semantic(access, index, vector, body.k or models.settings.top_k)

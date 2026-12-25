from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.knowledge import Identity
from app.cache import ExactCache, Grounded
from app.flights import Flights
from app.grounding import Answer, MalformedDraft, Refusal, ground_outcome, screen
from app.providers.models import Models
from app.ranking import Options, rank
from app.repositories.database import one
from app.repositories.retrieval import (
    Hit,
    Resolved,
    resolve,
    visible_rows,
)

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
    return await retrieve(access, index, models, body, request.app.state.cache)


def options(index: Resolved, models: Models, body: Question) -> Options:
    s = models.settings
    config = {
        "mode": s.search_mode,
        "k": s.top_k,
        "candidates": s.candidates,
        "rrf": s.rrf,
        **index.retrieval,
        **body.model_dump(exclude={"question"}, exclude_none=True),
    }
    return Options.model_validate(config)


async def retrieve(
    access: Identity, index: Resolved, models: Models, body: Question, cache: ExactCache
) -> list[Hit]:
    return await rank(
        access, index, models, body.question, options(index, models, body), cache=cache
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
    if access.bound and body.model_fields_set != {"question"}:
        raise HTTPException(422, "Only the question is permitted")
    models: Models = request.app.state.models
    index = await resolve(access, base)
    if models.settings.early_clarification and (screened := screen(body.question)):
        request.state.refusal = screened.reason
        return screened.answer
    cache: ExactCache = request.app.state.cache
    key = None
    if cache.mode == "answer":
        key = cache.key(access, index, body.question, options(index, models, body))
        saved = cache.get(key)
        if saved:
            entry = Grounded.model_validate_json(saved)
            if await visible_rows(access, index, entry.chunks):
                cache.hits += 1
                return entry.answer
            cache.drop(key)
            request.state.refusal = Refusal.EVIDENCE_CHANGED
            return Answer()

    async def generate() -> Grounded:
        hits = await retrieve(access, index, models, body, cache)
        outcome = await ground_outcome(models, body.question, hits)
        return Grounded(
            chunks=[h.chunk for h in hits], answer=outcome.answer, reason=outcome.reason
        )

    try:
        if request.app.state.settings.single_flight:
            flights: Flights[Grounded] = request.app.state.flights
            fingerprint = cache.key(
                access, index, body.question, options(index, models, body), flight=True
            )
            value = await flights.run(fingerprint, generate)
        else:
            value = await generate()
    except MalformedDraft:
        request.state.refusal = Refusal.MALFORMED_DRAFT
        raise
    request.state.refusal = value.reason
    # Every waiter checks its own authorization again before disclosure or fill.
    if value.chunks and not await visible_rows(access, index, value.chunks):
        request.state.refusal = value.reason or Refusal.EVIDENCE_CHANGED
        return Answer()
    result = value.answer
    if key and result.status == "answered" and result.sources:
        cache.put(key, value.model_dump_json(exclude={"reason"}).encode())
    return result

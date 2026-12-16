import asyncio
import re
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.cache import VECTOR, ExactCache, References
from app.providers.models import Models
from app.repositories.database import Access
from app.repositories.retrieval import Hit, Resolved, keyword, semantic, still_visible


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    k: int = Field(default=4, ge=1, le=20)
    candidates: int = Field(default=12, ge=1, le=100)
    rrf: int = Field(default=60, ge=1, le=1000)
    mode: Literal["semantic", "keyword", "hybrid"] = "semantic"
    rerank: bool = False
    min_cosine: float | None = Field(default=None, ge=-1, le=1)


class Reranker(Protocol):
    def rank(self, question: str, hits: list[Hit]) -> list[Hit]: ...


class Overlap:
    """Cheap lexical reranker. Preserve input order on ties."""

    def rank(self, question: str, hits: list[Hit]) -> list[Hit]:
        def terms(text: str) -> set[str]:
            return set(re.findall(r"[\w-]{3,}", text.casefold()))

        query = terms(question)
        return sorted(hits, key=lambda h: len(query & terms(h.body)), reverse=True)


def fuse(lists: list[list[Hit]], constant: int) -> list[Hit]:
    merged: dict[UUID, Hit] = {}
    for hits in lists:
        for rank, hit in enumerate(hits, 1):
            old = merged.get(hit.chunk)
            score = (old.score if old else 0.0) + 1 / (constant + rank)
            merged[hit.chunk] = hit.model_copy(update={"score": score})
    return sorted(merged.values(), key=lambda h: -h.score)


async def rank(
    access: Access,
    index: Resolved,
    models: Models,
    question: str,
    options: Options,
    reranker: Reranker | None = None,
    cache: ExactCache | None = None,
) -> list[Hit]:
    depth = max(options.k, options.candidates)
    retrieval_key = None
    if cache and cache.mode == "retrieval" and reranker is None:
        retrieval_key = cache.key(access, index, question, options)
        saved = cache.get(retrieval_key)
        if saved:
            current = await References.model_validate_json(saved).load(access, index)
            if current:
                cache.hits += 1
                return current
            cache.drop(retrieval_key)
            return []

    async def dense() -> list[Hit]:
        if cache and cache.mode == "embedding":
            key = cache.key(access, index, question)
            raw = cache.get(key)
            if raw:
                cache.hits += 1
                vector = VECTOR.validate_json(raw)
            else:
                vector = await models.encoder(index.space).embed_query(question)
                cache.put(key, VECTOR.dump_json(vector))
        else:
            vector = await models.encoder(index.space).embed_query(question)
        rows = await semantic(access, index, vector, depth)
        return [
            h
            for h in rows
            if options.min_cosine is None or h.score >= options.min_cosine
        ]

    if options.mode == "keyword":
        hits = await keyword(access, index, question, depth)
    elif options.mode == "semantic":
        hits = await dense()
    else:
        a, b = await asyncio.gather(dense(), keyword(access, index, question, depth))
        hits = fuse([a, b], options.rrf)
    if options.rerank:
        hits = (reranker or Overlap()).rank(question, hits)
    hits = hits[: options.k]
    if not hits or not await still_visible(access, index, hits):
        return []
    if cache and retrieval_key:
        cache.put(retrieval_key, References.collect(hits).model_dump_json().encode())
    return hits

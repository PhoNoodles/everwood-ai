import asyncio
import re
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.providers.models import Models
from app.repositories.database import Access
from app.repositories.retrieval import Hit, Index, keyword, semantic, still_visible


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
    index: Index,
    models: Models,
    question: str,
    options: Options,
    reranker: Reranker | None = None,
) -> list[Hit]:
    depth = max(options.k, options.candidates)

    async def dense() -> list[Hit]:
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
    return hits if hits and await still_visible(access, index, hits) else []

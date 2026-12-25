"""One opt-in exact artifact per process. All state lives on the API event loop."""

import asyncio
import hmac
import json
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel, TypeAdapter

from app.core.config import Settings
from app.grounding import SYSTEM, Answer, Refusal
from app.repositories.database import Access
from app.repositories.retrieval import Hit, Resolved, visible_rows

VECTOR = TypeAdapter(list[float])


class References(BaseModel):
    scores: dict[UUID, float]

    @classmethod
    def collect(cls, hits: list[Hit]) -> References:
        return cls(scores={h.chunk: h.score for h in hits})

    async def load(self, access: Access, index: Resolved) -> list[Hit]:
        rows = await visible_rows(access, index, list(self.scores), content=True)
        by_id = {r["chunk"]: r for r in rows}
        return (
            [
                Hit.model_validate({**by_id[k], "score": v})
                for k, v in self.scores.items()
            ]
            if rows
            else []
        )


class Grounded(BaseModel):
    chunks: list[UUID]
    answer: Answer
    # Shared with waiting requests for logging. Only full answers are cached.
    reason: Refusal | None = None


@dataclass
class Entry:
    data: bytes
    until: float
    cleanup: asyncio.TimerHandle


class ExactCache:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.mode = settings.cache_mode
        self.secret = secrets.token_bytes(32)
        self.entries: OrderedDict[bytes, Entry] = OrderedDict()
        self.size = 0
        self.lookups = 0
        self.hits = 0

    def key(
        self,
        access: Access,
        index: Resolved,
        question: str,
        options: BaseModel | None = None,
        *,
        flight: bool = False,
    ) -> bytes:
        s = self.settings
        artifact = "flight" if flight else self.mode
        parts: list[object] = [
            artifact,
            index.tenant,
            index.base,
            index.audience,
            index.admin,
            access.digest,
            index.model,
            index.space.model_dump(),
            question,
        ]
        if artifact != "embedding":
            if options is None:
                raise ValueError("Ranking options required")
            parts.extend([index.revision, options.model_dump()])
        if artifact in ("answer", "flight"):
            parts.extend(
                [
                    SYSTEM,
                    s.generation_provider,
                    s.generation_revision,
                    s.groq_model,
                    s.ollama_model,
                    s.ollama_num_ctx,
                    s.ollama_num_predict,
                    s.ollama_think,
                ]
            )
        return hmac.digest(
            self.secret,
            json.dumps(parts, default=str, sort_keys=True).encode(),
            "sha256",
        )

    def get(self, key: bytes) -> bytes | None:
        self.lookups += 1
        entry = self.entries.get(key)
        if entry is None:
            return None
        if time.monotonic() >= entry.until:
            self.drop(key)
            return None
        self.entries.move_to_end(key)
        return entry.data

    def drop(self, key: bytes) -> None:
        entry = self.entries.pop(key, None)
        if entry:
            entry.cleanup.cancel()
            self.size -= len(key) + len(entry.data)

    def put(self, key: bytes, data: bytes) -> None:
        size = len(key) + len(data)
        s = self.settings
        if self.mode == "off" or size > s.cache_bytes:
            return
        self.drop(key)
        while len(self.entries) >= s.cache_entries or self.size + size > s.cache_bytes:
            self.drop(next(iter(self.entries)))
        ttl = s.cache_ttl_seconds
        handle = asyncio.get_running_loop().call_later(ttl, self.drop, key)
        self.entries[key] = Entry(data, time.monotonic() + ttl, handle)
        self.size += size

    def clear(self) -> None:
        while self.entries:
            self.drop(next(iter(self.entries)))
        self.lookups = self.hits = 0

    def stats(self) -> dict[str, int]:
        return dict(
            lookups=self.lookups,
            hits=self.hits,
            entries=len(self.entries),
            payload_bytes=self.size,
        )

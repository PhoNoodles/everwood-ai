"""Provider adapters. No application endpoint constructs a network client."""

import asyncio
import math
import secrets
import time
from collections import Counter
from typing import Annotated, Any, Literal, Protocol

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    model_validator,
)

from app.core.config import Settings
from app.providers.embeddings.base import EmbeddingProvider
from app.providers.ollama import (
    OllamaClient,
    OllamaResponseError,
    OllamaTimeoutError,
    OllamaUnavailableError,
)
from app.repositories.usage import Limited, current, track


class ModelError(Exception):
    """Safe public boundary for inference failures."""


def retry_delay(attempt: int) -> float:
    """Exponential delay with up to 25% extra jitter, before Retry-After."""
    return float(2 ** min(attempt, 6)) * (1 + secrets.randbelow(251) / 1000)


class GenerationProvider(Protocol):
    async def generate_answer(self, question: str, *, system: str = "") -> str: ...


class Space(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    provider: Literal["gemini", "ollama"]
    model: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,100}$")
    revision: str = Field(min_length=1, max_length=100)
    dimensions: int = Field(ge=1, le=16000)
    formatting: Literal["qa-v1"] = "qa-v1"

    @model_validator(mode="after")
    def supported(self) -> Space:
        if self.provider == "gemini" and (
            not 128 <= self.dimensions <= 3072 or self.model != "gemini-embedding-2"
        ):
            raise ValueError("Unsupported Gemini space")
        return self

    @classmethod
    def configured(cls, s: Settings) -> Space:
        return cls(
            provider=s.embedding_provider,
            model=s.embedding_model,
            revision=s.embedding_revision,
            dimensions=s.dimensions,
        )


class Gate:
    def __init__(self, rpm: int) -> None:
        self.delay = 60 / rpm
        self.lock = asyncio.Lock()
        self.next = 0.0

    async def wait(self) -> None:
        async with self.lock:
            while self.next > time.monotonic():  # noqa: ASYNC110 - 429 can extend wait
                await asyncio.sleep(max(0, self.next - time.monotonic()))
            self.next = time.monotonic() + self.delay


class Vector(BaseModel):
    values: list[float]


class Gemini(BaseModel):
    embeddings: list[Vector]


class Local(BaseModel):
    embeddings: list[list[float]]
    prompt_eval_count: int = 0


class Message(BaseModel):
    content: str = Field(min_length=1)


class Choice(BaseModel):
    message: Message
    finish_reason: Literal["stop"]


class Usage(BaseModel):
    prompt_time: object = None
    completion_time: object = None
    queue_time: object = None
    prompt_tokens: int
    completion_tokens: int


class Completion(BaseModel):
    choices: Annotated[list[Choice], Field(min_length=1)]
    usage: Usage


class Transport:
    def __init__(self, client: httpx.AsyncClient, rpm: int) -> None:
        self.client = client
        self.gate = Gate(rpm)
        self.max_attempts = 3
        self.metrics: Counter[str] = Counter()

    async def post(
        self,
        url: str,
        data: dict[str, Any],
        headers: dict[str, str],
        *,
        provider: str = "groq",
        model: str = "unknown",
        operation: str = "generate",
    ) -> bytes:
        for attempt in range(self.max_attempts):
            queued = time.perf_counter_ns()
            await self.gate.wait()
            self.metrics["gate_ns"] += time.perf_counter_ns() - queued
            self.metrics["requests"] += 1
            delay = retry_delay(attempt)
            try:
                async with track(
                    operation, provider, model, retry=attempt > 0
                ) as usage:
                    started = time.perf_counter_ns()
                    try:
                        r = await self.client.post(
                            url, json=data, headers=headers, timeout=45
                        )
                    finally:
                        self.metrics["http_ns"] += time.perf_counter_ns() - started
                    usage.response(r)
                    if usage.cooldown and current.get():
                        raise Limited(usage.cooldown, True)
                if r.status_code == 200:
                    return r.content
                if r.status_code not in (408, 429, 500, 502, 503, 504):
                    raise ModelError
                after = r.headers.get("retry-after", "")
                if after.isdecimal() and len(after) < 6:
                    delay = max(delay, float(after))
                    self.gate.next = max(self.gate.next, time.monotonic() + delay)
            except httpx.TransportError:
                pass
            if attempt + 1 < self.max_attempts and delay <= 10:
                await asyncio.sleep(delay)
            else:
                break
        raise ModelError


def credential(settings: Settings, key: SecretStr | None) -> str:
    if not settings.hosted_synthetic or not key or not key.get_secret_value():
        raise ModelError
    return key.get_secret_value()


class Encoder(EmbeddingProvider):
    def __init__(self, s: Settings, transport: Transport, space: Space) -> None:
        self.s = s
        self.transport = transport
        self.space = space

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        result = []
        for i in range(0, len(texts), self.s.batch_size):
            result.extend(
                await self._batch(texts[i : i + self.s.batch_size], query=False)
            )
        return result

    async def embed_query(self, text: str) -> list[float]:
        return (await self._batch([text], query=True))[0]

    async def _batch(self, texts: list[str], *, query: bool) -> list[list[float]]:
        m = self.space
        try:
            if m.provider == "gemini":
                model = f"models/{m.model}"
                prefix = (
                    "task: question answering | query: "
                    if query
                    else "title: none | text: "
                )
                requests = [
                    {
                        "model": model,
                        "content": {"parts": [{"text": prefix + t}]},
                        "outputDimensionality": m.dimensions,
                    }
                    for t in texts
                ]
                raw = await self.transport.post(
                    f"https://generativelanguage.googleapis.com/v1beta/{model}:batchEmbedContents",
                    {"requests": requests},
                    {"x-goog-api-key": credential(self.s, self.s.gemini_key)},
                    provider=m.provider,
                    model=m.model,
                    operation="embed_query" if query else "embed_documents",
                )
                vectors = [e.values for e in Gemini.model_validate_json(raw).embeddings]
            else:
                raw = await self.transport.post(
                    self.s.ollama_base_url + "/api/embed",
                    {
                        "model": m.model,
                        "input": texts,
                        "dimensions": m.dimensions,
                        "truncate": False,
                    },
                    {},
                    provider=m.provider,
                    model=m.model,
                    operation="embed_query" if query else "embed_documents",
                )
                response = Local.model_validate_json(raw)
                self.transport.metrics["input_tokens"] += response.prompt_eval_count
                vectors = response.embeddings
        except ValidationError:
            raise ModelError from None
        if len(vectors) != len(texts) or any(
            len(v) != m.dimensions or not 1e-12 < math.hypot(*v) < 1e15 for v in vectors
        ):
            raise ModelError
        return vectors


class GroqClient:
    def __init__(self, s: Settings, transport: Transport) -> None:
        self.s = s
        self.transport = transport

    async def generate_answer(self, question: str, *, system: str = "") -> str:
        raw = await self.transport.post(
            "https://api.groq.com/openai/v1/chat/completions",
            {
                "model": self.s.groq_model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": question},
                ],
                "temperature": 0,
                "reasoning_effort": "low",
                "response_format": {"type": "json_object"},
                "max_completion_tokens": 2048,
            },
            {"Authorization": "Bearer " + credential(self.s, self.s.groq_key)},
            model=self.s.groq_model,
        )
        try:
            result = Completion.model_validate_json(raw)
        except ValidationError:
            raise ModelError from None
        self.transport.metrics.update(
            input_tokens=result.usage.prompt_tokens,
            output_tokens=result.usage.completion_tokens,
        )
        # Optional provider timings in seconds. Missing telemetry is unknown.
        for field in ("prompt_time", "completion_time", "queue_time"):
            value = getattr(result.usage, field)
            if type(value) in (float, int) and 0 <= value < 86400:
                self.transport.metrics[field + "_ns"] += round(value * 1e9)
        return result.choices[0].message.content


class Models:
    def __init__(
        self, s: Settings, client: httpx.AsyncClient, local: OllamaClient | None = None
    ) -> None:
        self.settings = s
        self.embedding = Transport(client, s.embedding_rpm)
        self.generation = Transport(client, s.generation_rpm)
        self.generator: GenerationProvider = (
            local
            if s.generation_provider == "ollama" and local
            else GroqClient(s, self.generation)
        )

    def encoder(self, space: Space) -> EmbeddingProvider:
        return Encoder(self.settings, self.embedding, space)

    async def answer(self, system: str, question: str) -> str:
        if self.settings.generation_provider == "ollama":
            if isinstance(self.generator, GroqClient):
                raise ModelError
            await self.generation.gate.wait()
        try:
            return await self.generator.generate_answer(question, system=system)
        except OllamaResponseError, OllamaTimeoutError, OllamaUnavailableError:
            raise ModelError from None

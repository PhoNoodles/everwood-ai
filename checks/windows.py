"""Local microbenchmark. Hold source, questions and embedding model fixed."""

import asyncio
import json
import math
import time
from pathlib import Path

import httpx

from app.core.config import Settings
from app.ingestion import Pipeline, split
from app.providers.models import Encoder, Space, Transport


def windows(text, size, overlap, strategy):
    if strategy == "fixed":
        return [
            part
            for _, part in split(
                text.encode(), "text/plain", Pipeline(size=size, overlap=overlap)
            )
        ]
    output = []
    while len(text) > size:
        end = text.rfind(" ", size // 2, size + 1)
        if end <= overlap:
            end = size
        output.append(text[:end].strip())
        text = text[end - overlap :].lstrip()
    if text:
        output.append(text)
    return output


def cosine(x, y):
    return (
        sum(a * b for a, b in zip(x, y, strict=True)) / math.hypot(*x) / math.hypot(*y)
    )


async def main():
    data = json.loads(await asyncio.to_thread(Path("evals/cases.json").read_text))
    config = Settings(
        embedding_provider="ollama",
        embedding_model="all-minilm:latest",
        ollama_base_url="http://127.0.0.1:11434",
        dimensions=384,
        batch_size=16,
    )
    texts = {
        t: "\n".join(d["text"] for d in data["documents"] if d["tenant"] == t)
        for t in ("alder", "birch")
    }
    facts = {d["id"]: d["text"] for d in data["documents"]}
    cases = [c for c in data["cases"] if c["evidence"]]
    async with httpx.AsyncClient(trust_env=False) as client:
        encoder = Encoder(config, Transport(client, 600), Space.configured(config))
        vectors = await encoder._batch([c["question"] for c in cases], query=True)
        for strategy in ("fixed", "word"):
            for size, overlap in ((100, 0), (100, 25), (200, 0), (200, 50), (400, 60)):
                started = time.monotonic()
                corpora = {}
                for tenant, text in texts.items():
                    chunks = windows(text, size, overlap, strategy)
                    embeddings = await encoder.embed_documents(chunks)
                    corpora[tenant] = list(zip(chunks, embeddings, strict=True))
                found = 0
                for c, q in zip(cases, vectors, strict=True):
                    ranked = sorted(
                        corpora[c["tenant"]],
                        key=lambda x: cosine(x[1], q),
                        reverse=True,
                    )
                    found += sum(
                        any(facts[key] in chunk for chunk, _ in ranked[:2])
                        for key in c["evidence"]
                    )
                print(
                    strategy,
                    size,
                    overlap,
                    sum(map(len, corpora.values())),
                    found,
                    round(time.monotonic() - started, 3),
                )


if __name__ == "__main__":
    asyncio.run(main())

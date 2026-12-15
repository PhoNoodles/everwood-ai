"""Reproduce a rejected answer without sending labels or retaining raw drafts."""

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import httpx
from pydantic import ValidationError

from app.core.config import Settings
from app.grounding import Draft, ground
from app.providers.models import Models
from app.repositories.retrieval import Hit


class Diagnostic(Models):
    async def answer(self, system, question):
        raw = await super().answer(system, question)
        try:
            parsed = Draft.model_validate_json(raw)
        except ValidationError:
            print("invalid schema")
        else:
            sources = json.loads(question)["sources"]
            copied = all(
                e.source <= len(sources) and e.quote in sources[e.source - 1]["text"]
                for e in parsed.evidence
            )
            print(
                "draft",
                parsed.status,
                "quotes match",
                copied,
                "references",
                len(parsed.evidence),
            )
        return raw


async def run():
    s = Settings(hosted_synthetic=True, generation_provider="groq", generation_rpm=8)
    async with httpx.AsyncClient() as client:
        models = Diagnostic(s, client)
        for dataset, i, keys in [
            ("cases", 3, ["b2", "b1"]),
            ("holdout", 4, ["l2", "l3"]),
        ]:
            data = json.loads(
                await asyncio.to_thread(
                    Path(f"evals/{dataset}.json").read_text, encoding="utf8"
                )
            )
            case = data["cases"][i]
            docs = {
                d["id"]: d["text"]
                for d in data["documents"]
                if d["tenant"] == case["tenant"]
            }
            hits = [
                Hit(
                    document=uuid4(),
                    chunk=uuid4(),
                    version=uuid4(),
                    body=docs[key],
                    page=None,
                    ordinal=0,
                    score=1,
                    name="sample.txt",
                )
                for key in keys
            ]
            result = await ground(models, case["question"], hits)
            print(dataset, i, "validated", result.status)
        print(models.generation.metrics)


if __name__ == "__main__":
    asyncio.run(run())

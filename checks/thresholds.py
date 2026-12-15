"""Replay captured cosine scores. This is a retrieval filter, not an answer grade."""

import json
from pathlib import Path


def sweep(cases, rows):
    for floor in (0, 0.25, 0.5, 0.6, 0.65, 0.7, 0.75, 0.85):
        complete = 0
        empty = 0
        for c, r in zip(cases, rows, strict=True):
            ids = {
                doc
                for doc, score in zip(r["semantic"], r["cosine"], strict=True)
                if score >= floor
            }
            if c["evidence"]:
                complete += set(c["evidence"]) <= ids
            else:
                empty += not ids
        yield floor, complete, empty


if __name__ == "__main__":
    cases = json.loads(Path("evals/cases.json").read_text(encoding="utf8"))["cases"]
    for path in sorted(Path("evals/results").glob("*.json")):
        data = json.loads(path.read_text())
        if data.get("dataset") == "cases":
            print(path.name, data["payload_bytes"], list(sweep(cases, data["cases"])))

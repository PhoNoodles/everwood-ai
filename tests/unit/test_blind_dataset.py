"""Structure only. Never run the validator or a prompt on these questions here."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.ingestion import Pipeline, extract
from checks.pdf import render

EVALS = Path(__file__).resolve().parents[2] / "evals"
DATA: dict[str, Any] = json.loads((EVALS / "blind.json").read_text(encoding="utf8"))
DOCUMENTS = {d["id"]: d for d in DATA["documents"]}


def flat(text: str) -> str:
    return " ".join(text.split())


def pages(document: dict[str, Any]) -> dict[int | None, str]:
    if "text" in document:
        return {None: flat(document["text"])}
    data = render(document["title"], document["pages"])
    # One window per page, so that a label cannot straddle two chunks here.
    parts = extract(data, "application/pdf", Pipeline(size=3000, overlap=0))
    assert len(parts) == len(document["pages"])
    return {page: flat(text) for page, text in parts}


@pytest.mark.parametrize("document", DATA["documents"], ids=lambda d: d["id"])
def test_labels_appear_on_the_stated_page(document: dict[str, Any]) -> None:
    text = pages(document)
    labels = [
        e
        for case in DATA["cases"]
        for e in case["evidence"]
        if e["document"] == document["id"]
    ]
    assert labels
    for label in labels:
        assert flat(label["text"]) in text[label["page"]]


def test_cases_are_labelled_consistently() -> None:
    questions = [(c["tenant"], c["question"]) for c in DATA["cases"]]
    assert len(set(questions)) == len(questions)
    for case in DATA["cases"]:
        assert bool(case["evidence"]) == (case["answer"] is not None)
        for e in case["evidence"]:
            assert DOCUMENTS[e["document"]]["tenant"] == case["tenant"]


def test_blind_cases_share_nothing_with_tuning_fixtures() -> None:
    tenants = {d["tenant"] for d in DATA["documents"]}
    questions = {c["question"].casefold() for c in DATA["cases"]}
    for path in EVALS.glob("*.json"):
        # The freeze manifest names datasets but is not one.
        if path.name in ("blind.json", "freeze.json"):
            continue
        other = json.loads(path.read_text(encoding="utf8"))
        assert tenants.isdisjoint(d["tenant"] for d in other["documents"])
        assert questions.isdisjoint(c["question"].casefold() for c in other["cases"])


def test_the_set_covers_realistic_formats() -> None:
    assert sum(len(d.get("pages", [])) > 1 for d in DATA["documents"]) >= 5
    kinds = {c["kind"] for c in DATA["cases"]}
    assert {"table", "policy", "price", "faq", "partial", "unknown"} <= kinds


def test_a_reference_states_required_facts_and_a_note_the_optional_ones() -> None:
    assert sum("note" in c for c in DATA["cases"]) >= 10
    for case in DATA["cases"]:
        if "note" in case:
            assert case["answer"]
            assert case["note"]
        # Graders must not have to guess which part of a reference is needed.
        for hedge in ("optional", "acceptable"):
            assert hedge not in (case["answer"] or "").casefold()

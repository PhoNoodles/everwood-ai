import json
from pathlib import Path

import pytest

from app.grounding import clarification, needs_context, verify


@pytest.mark.parametrize(
    "question",
    [
        "How much is it?",
        "What about that?",
        "How long does it take?",
        "And the other one?",
        "Can I cancel it?",
        "Is that included?",
        "  HOW   LONG\uff1f ",
        "Does that apply on weekends?",
        "What about Saturday?",
        "Tell me more.",
        "What does that mean?",
    ],
)
def test_incomplete(question: str) -> None:
    assert needs_context(question)


def test_standalone_questions() -> None:
    root = Path(__file__).resolve().parents[2] / "evals"
    for name in ("cases", "holdout"):
        cases = json.loads((root / f"{name}.json").read_text(encoding="utf8"))["cases"]
        for case in cases:
            assert not needs_context(case["question"])
    for text in (
        "How long does it take to receive a refund?",
        "Is delivery free?",
        "What about the price of a tandem rental?",
        "What are your hours?",
    ):
        assert not needs_context(text)


def test_model_clarification_cannot_supply_a_guessed_answer() -> None:
    result = verify(
        json.dumps(
            {
                "status": "clarify",
                "answer": "Invented fact",
                "evidence": [{"source": 1, "quote": "pretend"}],
            }
        ),
        [],
    )
    assert result == clarification()
    assert result.status == "insufficient"
    assert result.sources == []
    assert "Invented" not in result.answer

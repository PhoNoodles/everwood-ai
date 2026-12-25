"""Scoring rules for the before/after grounding study, with hand-counted totals."""

import json
from typing import Any
from uuid import uuid4

import pytest

from checks import quality

CASES: list[dict[str, Any]] = [
    {
        "tenant": "a",
        "question": "Fee?",
        "answer": "$4",
        "evidence": [{"document": "d", "page": 2, "text": "The fee is $4."}],
    },
    {
        "tenant": "a",
        "question": "Fee and tip?",
        "answer": "$4, tip unknown",
        "partial": True,
        "evidence": [{"document": "d", "page": 2, "text": "The fee is $4."}],
    },
    {"tenant": "a", "question": "Dogs?", "answer": None, "evidence": []},
    {
        "tenant": "a",
        "question": "Hours?",
        "answer": "9 AM",
        "evidence": [{"document": "d", "page": 1, "text": "Open at 9 AM."}],
    },
]


def reply(status: str, answer: str = "", *citations: tuple[str, int, str]) -> Any:
    return {
        "status": status,
        "answer": answer,
        "citations": [{"document": d, "page": p, "quote": q} for d, p, q in citations],
    }


FEE = ("d", 2, "The fee\nis $4.")


def report(before: list[Any], after: list[Any]) -> dict[str, Any]:
    return {
        "dataset": {"sha256": "x"},
        "rows": [
            {
                "case": i,
                "retrieved": True,
                "reason": "quote_mismatch" if a["status"] == "insufficient" else None,
                "before": b,
                "after": a,
            }
            for i, (b, a) in enumerate(zip(before, after, strict=True))
        ],
    }


def grade(sheet: dict[str, Any], **verdicts: tuple[bool, bool]) -> None:
    for entry in sheet["grades"].values():
        correct, unsupported = verdicts[entry["answer"].replace(" ", "_")]
        entry.update(correct=correct, unsupported=unsupported)


REPORT = report(
    before=[
        reply("insufficient"),
        reply("answered", "four", FEE),
        reply("answered", "yes", ("d", 1, "Open at 9 AM.")),
        reply("error"),
    ],
    after=[
        reply("answered", "four", FEE),
        reply("partial", "four", FEE),
        reply("insufficient"),
        reply("answered", "nine", ("d", 1, "Open at 9 AM."), ("d", 2, "Bye.")),
    ],
)


def test_rates_are_separate_and_keep_their_denominators() -> None:
    sheet = quality.grading_sheet(CASES, [REPORT])
    grade(sheet, four=(True, False), yes=(False, True), nine=(True, False))
    before = quality.score(CASES, REPORT, sheet, "before")
    after = quality.score(CASES, REPORT, sheet, "after")

    # A complete status on the partial case is not credited before.
    assert before["correct_answers"][:2] == [0, 3]
    assert after["correct_answers"][:2] == [3, 3]
    assert before["false_refusals"][:2] == [1, 3]
    assert after["false_refusals"][:2] == [0, 3]
    assert before["errors"][:2] == [1, 4]
    assert before["unsupported_claims"][:2] == [1, 2]
    assert after["unsupported_claims"][:2] == [0, 3]
    assert before["correct_abstentions"][:2] == [0, 1]
    assert after["correct_abstentions"][:2] == [1, 1]
    # A citation counts only when it shows the labelled passage on its page.
    assert before["citation_accuracy"][:2] == [1, 2]
    assert after["citation_accuracy"][:2] == [3, 4]
    assert after["reasons"] == {"quote_mismatch": 1}


def test_the_reviewer_cannot_see_which_arm_wrote_an_answer() -> None:
    sheet = quality.grading_sheet(CASES, [REPORT])
    assert len(sheet["grades"]) == 4
    text = json.dumps(sheet)
    assert "before" not in text
    assert "after" not in text
    for entry in sheet["grades"].values():
        assert entry["correct"] is None
        assert entry["unsupported"] is None


def test_unfinished_grades_are_not_scored() -> None:
    sheet = quality.grading_sheet(CASES, [REPORT])
    with pytest.raises(ValueError, match="3 answers still need"):
        quality.score(CASES, REPORT, sheet, "after")


def test_grades_from_another_dataset_are_refused() -> None:
    sheet = quality.grading_sheet(CASES, [REPORT])
    grade(sheet, four=(True, False), yes=(False, True), nine=(True, False))
    sheet["dataset"] = "other"
    with pytest.raises(ValueError, match="dataset"):
        quality.score(CASES, REPORT, sheet, "after")


def test_existing_grades_survive_a_new_report() -> None:
    sheet = quality.grading_sheet(CASES, [REPORT])
    grade(sheet, four=(True, False), yes=(False, True), nine=(True, False))
    assert quality.grading_sheet(CASES, [REPORT], sheet) == sheet


@pytest.mark.parametrize(
    ("hits", "total", "low", "high"),
    # Published 95% Wilson score intervals.
    [(0, 10, 0.0, 0.278), (5, 10, 0.237, 0.763), (40, 40, 0.912, 1.0)],
)
def test_intervals(hits: int, total: int, low: float, high: float) -> None:
    assert quality.rate(hits, total)[2:] == [
        pytest.approx(low, abs=0.001),
        pytest.approx(high, abs=0.001),
    ]


def test_the_baseline_validator_is_the_original_one() -> None:
    from app.repositories.retrieval import Hit

    baseline = quality.baseline_validator()
    hit = Hit(
        chunk=uuid4(),
        version=uuid4(),
        document=uuid4(),
        name="a.pdf",
        page=1,
        ordinal=0,
        score=1,
        body="Refunds take\n5 days.",
    )
    raw = json.dumps(
        {
            "status": "answered",
            "answer": "5 days.",
            "evidence": [{"source": 1, "quote": "Refunds take 5 days."}],
        }
    )
    assert baseline.verify(raw, [hit]).status == "insufficient"
    from app.grounding import verify

    assert verify(raw, [hit]).status == "answered"

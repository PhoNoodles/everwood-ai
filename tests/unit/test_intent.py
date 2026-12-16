import json
from pathlib import Path

import pytest

from app.grounding import clarification, clarification_for, one_at_a_time, verify


@pytest.mark.parametrize(
    "case",
    json.loads(Path("evals/intent.json").read_text(encoding="utf8"))["cases"],
    ids=lambda case: case["question"],
)
def test_scope(case):
    expected = {"multi": one_at_a_time(), "ambiguous": clarification()}
    assert clarification_for(case["question"]) == expected.get(case["group"])


@pytest.mark.parametrize(
    "question",
    [
        "Where and when do I collect my order?",
        "Where can I park and how much does parking cost?",
        "Can I collect a parcel today and when does pickup end?",
        "What is inside PK-42 and how heavy is the package?",
        "Do you sell day passes and what does a day pass cost?",
        "What time do you open and when do you close?",
        "Is pickup free and can I arrange it on Fridays?",
        "Can I cancel if I paid a deposit and will arrive late?",
        'Do you sell a book called "What is cake? How does baking work?"?',
        "What does delivery cost and how far does delivery reach?",
        "Is pickup available when I arrive and can I come early?",
    ],
)
def test_related_details_reach_normal_answer_path(question):
    assert clarification_for(question) is None


def test_model_can_signal_multiple_without_disclosing_generated_content():
    raw = json.dumps(
        {
            "status": "multiple",
            "answer": "discard",
            "evidence": [{"source": 1, "quote": "discard"}],
        }
    )
    assert verify(raw, []) == one_at_a_time()
    assert one_at_a_time().status == "insufficient"
    assert not one_at_a_time().sources

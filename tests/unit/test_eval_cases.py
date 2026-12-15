import json
from pathlib import Path

CASES = Path(__file__).resolve().parents[2] / "evals" / "cases.json"


def test_reference_evidence_belongs_to_the_question_tenant() -> None:
    dataset = json.loads(CASES.read_text(encoding="utf-8"))
    owners = {doc["id"]: doc["tenant"] for doc in dataset["documents"]}
    assert len(owners) == len(dataset["documents"])
    assert dataset["cases"]
    for case in dataset["cases"]:
        assert case["tenant"] in owners.values()
        assert bool(case["evidence"]) == (case["answer"] is not None)
        for source in case["evidence"]:
            assert owners[source] == case["tenant"], case["question"]


def test_dataset_includes_an_answer_exclusive_to_one_tenant() -> None:
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    assert any(
        a["question"] == b["question"]
        and a["tenant"] != b["tenant"]
        and a["answer"] is not None
        and b["answer"] is None
        for a in cases
        for b in cases
    )

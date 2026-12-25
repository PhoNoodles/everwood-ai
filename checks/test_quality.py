"""Drive the whole study with a scripted model and a tiny non-blind fixture."""

import json

import httpx
import pytest

from checks import quality
from checks.test_workflow import fake

SOURCE = {
    "documents": [
        {
            "id": "terms",
            "tenant": "sample",
            "title": "Sample terms",
            "pages": [
                ["Welcome to the sample shop. We are open on weekdays."],
                [
                    "Refunds for unused tickets are issued to the original card"
                    " within 5 business days of the request."
                ],
            ],
        },
        {"id": "note", "tenant": "sample", "text": "Lockers are free."},
    ],
    "cases": [
        {
            "tenant": "sample",
            "question": "When are refunds issued?",
            "answer": "Within 5 business days",
            "evidence": [
                {"document": "terms", "page": 2, "text": "within 5 business days"}
            ],
        },
        {
            "tenant": "sample",
            "question": "Are lockers free?",
            "answer": "Yes",
            "evidence": [
                {"document": "note", "page": None, "text": "Lockers are free."}
            ],
        },
        {
            "tenant": "sample",
            "question": "Do you sell maps?",
            "answer": None,
            "evidence": [],
        },
        {
            "tenant": "sample",
            "question": "What is the weekend schedule?",
            "answer": None,
            "evidence": [],
        },
    ],
}
WRAPPED = "Refunds for unused tickets are issued to the original card within"
WRAPPED += " 5 business days of the request."


@pytest.fixture
def study(tmp_path, monkeypatch):
    monkeypatch.setattr(quality, "RESULTS", tmp_path / "results")
    path = tmp_path / "tiny.json"
    path.write_text(json.dumps(SOURCE))
    temperatures = []

    def handler(request):
        if request.url.path == "/api/tags":
            names = ("qwen3.6:latest", "all-minilm:latest")
            return httpx.Response(
                200, json={"models": [{"name": n, "digest": "d"} for n in names]}
            )
        if request.url.path == "/api/embed":
            return fake(request)
        body = json.loads(request.content)
        temperatures.append(body["options"].get("temperature"))
        payload = json.loads(body["messages"][-1]["content"])
        question = payload["question"]
        if "schedule" in question:
            content = "not json"
        elif "maps" in question:
            content = json.dumps(
                {"status": "insufficient", "answer": "", "evidence": []}
            )
        else:
            key, quote, text = (
                ("Refunds", WRAPPED, "Within 5 business days.")
                if "refunds" in question
                else ("Lockers", "Lockers are free.", "Yes, they are free.")
            )
            number = next(s["source"] for s in payload["sources"] if key in s["text"])
            content = json.dumps(
                {
                    "status": "answered",
                    "answer": text,
                    "evidence": [{"source": number, "quote": quote}],
                }
            )
        return httpx.Response(
            200,
            json={
                "model": "t",
                "done": True,
                "message": {"role": "assistant", "content": content},
            },
        )

    def start(tag, **options):
        out = quality.run(
            tag, dataset=path, transport=httpx.MockTransport(handler), **options
        )
        return json.loads(out.read_text())

    return start, temperatures


def test_one_draft_is_judged_by_both_validators(study):
    start, temperatures = study
    report = start("first")
    refund, locker, maps, broken = report["rows"]
    assert refund["retrieved"]
    assert refund["before"]["status"] == "insufficient"
    assert refund["after"]["status"] == "answered"
    citation = refund["after"]["citations"][0]
    assert (citation["document"], citation["page"]) == ("terms", 2)
    assert "\n" in citation["quote"]
    assert locker["before"] == locker["after"]
    assert locker["after"]["citations"][0]["page"] is None
    assert (maps["after"]["status"], maps["reason"]) == (
        "insufficient",
        "model_insufficient",
    )
    assert broken["before"]["status"] == broken["after"]["status"] == "error"
    assert (broken["http_status"], broken["reason"]) == (503, "malformed_draft")
    assert temperatures == [0, 0, 0, 0]

    cases = SOURCE["cases"]
    sheet = quality.grading_sheet(cases, [report])
    for entry in sheet["grades"].values():
        entry.update(correct=True, unsupported=False)
    before, after = (
        quality.score(cases, report, sheet, arm) for arm in ("before", "after")
    )
    assert before["correct_answers"][:2] == [1, 2]
    assert after["correct_answers"][:2] == [2, 2]
    assert after["citation_accuracy"][:2] == [2, 2]
    assert after["errors"][:2] == [1, 4]


def test_the_original_sampling_can_be_reproduced(study):
    start, temperatures = study
    assert start("second", sampling="default")["sampling"] == "default"
    assert set(temperatures) == {None}
    with pytest.raises(FileExistsError):
        start("second")


def test_missing_models_stop_before_any_work(study):
    start, temperatures = study
    with pytest.raises(RuntimeError, match="ollama pull: absent"):
        start("third", model="absent")
    assert not temperatures

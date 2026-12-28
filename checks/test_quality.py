"""Drive the whole study with a scripted model and a tiny non-blind fixture."""

import json

import httpx
import pytest

from app.providers import models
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


class Ollama:
    """A scripted server. Each entry in `failures` breaks one generation."""

    def __init__(self):
        self.temperatures, self.questions, self.failures = [], [], []

    def __call__(self, request):
        if request.url.path == "/api/tags":
            names = ("qwen3.6:latest", "all-minilm:latest")
            return httpx.Response(
                200, json={"models": [{"name": n, "digest": "d" * 64} for n in names]}
            )
        if request.url.path == "/api/embed":
            return fake(request)
        body = json.loads(request.content)
        payload = json.loads(body["messages"][-1]["content"])
        question = payload["question"]
        self.questions.append(question)
        self.temperatures.append(body["options"].get("temperature"))
        if self.failures and (status := self.failures.pop(0)):
            return httpx.Response(status, json={"error": "scripted"})
        content = ""
        if "schedule" in question:
            content = "not json"
        elif "empty" not in question:
            content = json.dumps(self.draft(question, payload["sources"]))
        return httpx.Response(
            200,
            json={
                "model": "t",
                "done": True,
                "message": {"role": "assistant", "content": content},
            },
        )

    def draft(self, question, sources):
        if "refunds" in question:
            key, quote, text = "Refunds", WRAPPED, "Within 5 business days."
        elif "lockers" in question:
            key, quote, text = "Lockers", "Lockers are free.", "Yes, they are free."
        else:
            return {"status": "insufficient", "answer": "", "evidence": []}
        number = next(s["source"] for s in sources if key in s["text"])
        return {
            "status": "answered",
            "answer": text,
            "evidence": [{"source": number, "quote": quote}],
        }


@pytest.fixture
def study(tmp_path, monkeypatch):
    monkeypatch.setattr(quality, "RESULTS", tmp_path)
    ollama = Ollama()

    def start(tag, source=SOURCE, **options):
        transport = httpx.MockTransport(ollama)
        out = quality.run("sample", tag, source=source, transport=transport, **options)
        return json.loads(out.read_text())

    return start, ollama, tmp_path


def test_one_draft_is_judged_by_both_validators(study):
    start, ollama, _ = study
    report = start("first")
    refund, locker, maps, broken = report["rows"]
    assert report["complete"]
    assert not any(row["infrastructure"] for row in report["rows"])
    assert refund["evidence"] == "single"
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
    assert broken["before"]["status"] == broken["after"]["status"] == "malformed"
    assert broken["reason"] == "malformed_draft"
    assert set(ollama.temperatures) == {0}

    # The models load on neutral text before the first measured question.
    asked = [case["question"] for case in SOURCE["cases"]]
    assert len(ollama.questions) == 5
    assert ollama.questions[0] not in asked
    assert ollama.questions[1:] == asked

    cases = SOURCE["cases"]
    sheet = quality.grading_sheet(cases, [report])
    for entry in sheet["grades"].values():
        entry.update(completeness="complete", unsupported=False, fully_cited=True)
        for citation in entry["citations"]:
            citation["supports"] = True
    result = quality.decide(cases, report, sheet)
    assert quality.changes(cases, report, sheet) == {"corrected": [0]}
    assert result["verdict"] == "pass"


def test_a_cold_model_is_retried_before_measuring(study):
    start, ollama, _ = study
    ollama.failures = [503, 503]
    report = start("cold")
    assert report["complete"]
    assert report["retries"] == {}
    assert len(ollama.questions) == 3 + 4


@pytest.fixture
def pre_generation(monkeypatch):
    """Reject selected chat requests before any call to the model."""
    failures = []
    original = quality.TestClient.post

    def post(self, url, **kwargs):
        if url.endswith("/chat") and failures and failures.pop(0):
            return httpx.Response(503)
        return original(self, url, **kwargs)

    monkeypatch.setattr(quality.TestClient, "post", post)
    return failures


def test_an_outage_is_not_a_quality_failure_and_can_be_resumed(study, pre_generation):
    start, ollama, _ = study
    pre_generation.extend([False, True])
    report = start("outage")
    assert [r["infrastructure"] for r in report["rows"]] == [
        None,
        "chat_503",
        None,
        None,
    ]
    assert not report["complete"]
    ollama.questions.clear()
    again = start("outage", resume=True)
    # Only the failed question is asked again, and the report says so.
    assert ollama.questions[1:] == [SOURCE["cases"][1]["question"]]
    assert again["complete"]
    assert again["retries"] == {"1": 1}
    assert again["rows"][0] == report["rows"][0]


def test_repeated_outages_stop_early_and_keep_finished_answers(study, pre_generation):
    start, _, folder = study
    pre_generation.extend([False, True, True, True])
    with pytest.raises(RuntimeError, match="resume"):
        start("down")
    saved = json.loads((folder / "quality-sample-down.json").read_text())
    assert saved["rows"][0]["after"]["status"] == "answered"
    assert len(saved["rows"]) == 4
    assert not saved["complete"]


def test_an_interruption_keeps_finished_answers(study, monkeypatch):
    start, _, folder = study
    original = quality.ask

    def interrupted(api, case, *args):
        if case is SOURCE["cases"][2]:
            raise KeyboardInterrupt
        return original(api, case, *args)

    monkeypatch.setattr(quality, "ask", interrupted)
    with pytest.raises(KeyboardInterrupt):
        start("stopped")
    saved = json.loads((folder / "quality-sample-stopped.json").read_text())
    assert [row["case"] for row in saved["rows"]] == [0, 1]
    monkeypatch.setattr(quality, "ask", original)
    assert start("stopped", resume=True)["complete"]


def test_a_reply_without_content_is_a_model_failure(study):
    start, _, _ = study
    source = SOURCE | {
        "cases": [SOURCE["cases"][2] | {"question": "Is this empty?"}],
    }
    (row,) = start("empty", source=source)["rows"]
    assert row["infrastructure"] is None
    assert row["after"]["status"] == row["before"]["status"] == "malformed"


def test_a_run_cannot_be_resumed_with_other_inputs(study):
    start, _, _ = study
    start("fixed")
    with pytest.raises(FileExistsError):
        start("fixed")
    changed = SOURCE | {"cases": SOURCE["cases"][:3]}
    with pytest.raises(RuntimeError, match="different inputs"):
        start("fixed", source=changed, resume=True)


def test_the_original_sampling_can_be_reproduced(study):
    start, ollama, _ = study
    assert start("second", sampling="default")["sampling"] == "default"
    assert set(ollama.temperatures) == {None}


def test_missing_models_stop_before_any_work(study):
    start, ollama, _ = study
    with pytest.raises(RuntimeError, match="ollama pull: absent"):
        start("third", model="absent")
    assert not ollama.questions


def test_multiple_failures_survive_partial_recovery(study, monkeypatch, pre_generation):
    start, ollama, folder = study
    pre_generation.extend([True, True])
    start("retry")
    original = quality.ask

    def interrupt(api, case, *args):
        if case is SOURCE["cases"][1]:
            raise KeyboardInterrupt
        return original(api, case, *args)

    monkeypatch.setattr(quality, "ask", interrupt)
    pre_generation.append(True)
    with pytest.raises(KeyboardInterrupt):
        start("retry", resume=True)
    saved = quality.read(folder / "quality-sample-retry.json")
    assert [r["case"] for r in saved["rows"]] == [0, 1, 2, 3]
    assert saved["retries"] == {"0": 1}
    monkeypatch.setattr(quality, "ask", original)
    ollama.questions.clear()
    final = start("retry", resume=True)
    assert final["retries"] == {"0": 2, "1": 1}
    assert final["attempts"]["0"] == ["chat_503", "chat_503", "measured"]
    assert final["attempts"]["1"] == ["chat_503", "measured"]
    assert final["complete"]
    assert ollama.questions[1:] == [c["question"] for c in SOURCE["cases"][:2]]


def test_uncertain_chat_is_never_replayed(study, monkeypatch):
    start, ollama, folder = study
    original = quality.save

    def crash(path, report):
        if report["rows"]:
            raise KeyboardInterrupt
        original(path, report)

    monkeypatch.setattr(quality, "save", crash)
    with pytest.raises(KeyboardInterrupt):
        start("uncertain")
    monkeypatch.setattr(quality, "save", original)
    with pytest.raises(RuntimeError, match="uncertain"):
        start("uncertain", resume=True)
    assert ollama.questions.count(SOURCE["cases"][0]["question"]) == 1
    saved = quality.read(folder / "quality-sample-uncertain.json")
    assert not saved["complete"]
    assert not quality.measured(saved)


def test_missing_digest_stops_before_warmup(study, monkeypatch):
    start, ollama, _ = study

    def missing(self, request):
        return httpx.Response(
            200,
            json={
                "models": [{"name": n} for n in ("qwen3.6:latest", "all-minilm:latest")]
            },
        )

    monkeypatch.setattr(Ollama, "__call__", missing)
    with pytest.raises(RuntimeError, match="digest"):
        start("missing")
    assert not ollama.questions


@pytest.mark.parametrize("failure", ["after", "provider", "timeout", "replay"])
def test_generation_failure_blocks_automatic_resume(study, monkeypatch, failure):
    start, ollama, folder = study
    if failure == "after":
        original = quality.TestClient.post

        def unavailable(self, url, **kwargs):
            response = original(self, url, **kwargs)
            return httpx.Response(503) if url.endswith("/chat") else response

        monkeypatch.setattr(quality.TestClient, "post", unavailable)
    elif failure == "provider":
        ollama.failures = [None, 500]
    elif failure == "timeout":
        original_call = Ollama.__call__

        def timeout(self, request):
            response = original_call(self, request)
            if len(self.questions) == 2:
                raise httpx.ReadTimeout("uncertain")
            return response

        monkeypatch.setattr(Ollama, "__call__", timeout)
    else:
        monkeypatch.setattr(quality, "merchant_evidence", lambda *_: [])
    with pytest.raises(RuntimeError, match="uncertain"):
        start("blocked", source=SOURCE | {"cases": SOURCE["cases"][:1]})
    saved = quality.read(folder / "quality-sample-blocked.json")
    assert saved["pending"] == 0
    assert not saved["complete"]
    assert not quality.measured(saved)
    if failure in ("after", "replay"):
        assert saved["rows"][0]["draft"]
    with pytest.raises(RuntimeError, match="uncertain"):
        start("blocked", source=SOURCE | {"cases": SOURCE["cases"][:1]}, resume=True)
    assert ollama.questions[1:] == [SOURCE["cases"][0]["question"]]


def test_missing_checkpoint_is_not_a_fresh_run(study):
    start, ollama, _ = study
    with pytest.raises(FileNotFoundError):
        start("missing", resume=True)
    assert not ollama.questions


@pytest.mark.parametrize("timeout", [False, True])
def test_hosted_pair(tmp_path, monkeypatch, timeout):
    monkeypatch.setattr(quality, "RESULTS", tmp_path)
    for key, value in {
        "HOSTED_SYNTHETIC": "true",
        "GROQ_KEY": "synthetic-marker",
        "GEMINI_KEY": "synthetic-marker",
        "GENERATION_RPM": "60000",
        "EMBEDDING_RPM": "60000",
    }.items():
        monkeypatch.setenv("EVERWOOD_" + key, value)
    calls = []
    sample = {"documents": SOURCE["documents"][:1], "cases": SOURCE["cases"][:2]}
    # Exercise SQL admission under the local fixture budget.
    track = models.track

    def scripted(operation, provider, model, **kwargs):
        return track(operation, "ollama", model, **kwargs)

    monkeypatch.setattr(models, "track", scripted)

    async def immediate(self):
        return None

    monkeypatch.setattr(models.Gate, "wait", immediate)

    def hosted(request):
        data = json.loads(request.content)
        if request.url.host == "generativelanguage.googleapis.com":
            return httpx.Response(
                200,
                json={
                    "embeddings": [
                        {"values": [1.0] * r["outputDimensionality"]}
                        for r in data["requests"]
                    ],
                    "usageMetadata": {"promptTokenCount": 15},
                },
            )
        assert request.url.host == "api.groq.com"
        assert data["temperature"] == 0
        calls.append(data["model"])
        if timeout and len(calls) > 1:
            raise httpx.ReadTimeout("lost reply")
        draft = {
            "status": "insufficient",
            "answer": "",
            "evidence": [{"source": 1, "quote": ""}],
        }
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": "stop", "message": {"content": json.dumps(draft)}}
                ],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 8,
                    "completion_time": 0.125,
                },
            },
        )

    if timeout:
        with pytest.raises(RuntimeError, match="uncertain measurement"):
            quality.run(
                "sample",
                "hosted",
                source=sample,
                hosted=True,
                gemini_calls=10,
                groq_calls=2,
                transport=httpx.MockTransport(hosted),
            )
        assert len(calls) == 2
        assert (
            json.loads((tmp_path / "quality-sample-hosted.json").read_text())["pending"]
            == 0
        )
        return
    path = quality.run(
        "sample",
        "hosted",
        source=sample,
        hosted=True,
        gemini_calls=10,
        groq_calls=2,
        transport=httpx.MockTransport(hosted),
    )
    assert "synthetic-marker" not in path.read_text()
    report = json.loads(path.read_text())
    assert not report["complete"]
    assert len(report["rows"]) == 1
    assert len(calls) == 2
    first = report["rows"][0]
    options = dict(
        source=sample,
        hosted=True,
        gemini_calls=10,
        groq_calls=2,
        transport=httpx.MockTransport(hosted),
        resume=True,
    )
    quality.run("sample", "hosted", **options)
    report = quality.read(path)
    assert report["complete"]
    assert len(report["batches"]) == 2
    for batch in report["batches"]:
        assert batch["api.groq.com"]["requests"] == 2
        assert batch["api.groq.com"]["prompt_tokens"] == 24
        assert batch["api.groq.com"]["completion_tokens"] == 16
        gemini = batch["generativelanguage.googleapis.com"]
        assert gemini["promptTokenCount"] == 15 * gemini["requests"]
        assert gemini["promptTokenCount_samples"] == gemini["requests"]
    assert report["rows"][0] == first
    assert report["attempts"] == {"0": ["measured"], "1": ["measured"]}
    with pytest.raises(ValueError, match="already complete"):
        quality.run("sample", "hosted", **options)
    assert calls == ["openai/gpt-oss-120b"] * 4
    for row in report["rows"]:
        assert row["reason"] == "model_insufficient"
        assert row["before"] != row["after"]
        metrics = row["chat_metrics"]["generation"]
        assert metrics["input_tokens"] == 12
        assert metrics["completion_time_ns"] == 125000000
        assert metrics["http_ns"] > 0
        assert metrics["gate_ns"] > 0


def test_free_batch_stops_before_transport_on_exhaustion_or_throttling():
    import asyncio

    calls = []

    def send(request):
        calls.append(request.url.host)
        return httpx.Response(429 if request.url.host == "api.groq.com" else 200)

    async def exercise():
        budget = quality.FreeBatch(2, 3)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(send),
            event_hooks={"request": [budget.reserve], "response": [budget.observe]},
        ) as client:
            assert budget.fits_case()
            gemini = "https://generativelanguage.googleapis.com"
            groq = "https://api.groq.com"
            await client.post(gemini)
            assert not budget.fits_case()
            await client.post(gemini)
            with pytest.raises(models.ModelError):
                await client.post(gemini)
            await client.post(groq)
            assert budget.throttled
            with pytest.raises(models.ModelError):
                await client.post(groq)

    asyncio.run(exercise())
    assert len(calls) == 3

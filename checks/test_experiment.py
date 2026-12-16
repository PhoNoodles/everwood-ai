import json

from fastapi.testclient import TestClient

from app.providers.models import Space
from checks import experiment


def test_answer_mode_is_independent_of_last_retrieval_trial(tmp_path, monkeypatch):
    monkeypatch.setattr(experiment, "Path", lambda name: tmp_path / name)
    source = {
        "documents": [{"id": "s1", "tenant": "example", "text": "Pickup is free."}],
        "excluded": [],
        "cases": [
            {
                "tenant": "example",
                "question": "Is pickup free?",
                "evidence": ["s1"],
                "answer": "Yes",
            }
        ],
    }
    folder = tmp_path / "evals"
    folder.mkdir()
    (folder / "independent.json").write_text(json.dumps(source))

    async def prepare(self, data):
        self.space = Space.configured(self.settings)
        vector = [1.0] + [0.0] * 383
        self.docs = {"Pickup is free.": vector}
        self.queries = {"Is pickup free?": vector}

    async def answer(self, system, question):
        return json.dumps(
            {
                "answer": "Yes.",
                "status": "answered",
                "evidence": [{"source": 1, "quote": "Pickup is free."}],
            }
        )

    calls = []
    post = TestClient.post

    def record(self, url, **kwargs):
        if url.endswith(("/search", "/chat")):
            calls.append((url.split("/")[-1], kwargs["json"]["mode"]))
        return post(self, url, **kwargs)

    monkeypatch.setattr(experiment.Cached, "preload", prepare)
    monkeypatch.setattr(experiment.Cached, "answer", answer)
    monkeypatch.setattr(TestClient, "post", record)
    experiment.run(
        False, independent=True, mode="semantic", local_answers=True, tag="test"
    )
    assert calls[-2:] == [("search", "hybrid"), ("chat", "semantic")]
    report = json.loads(next((folder / "results").glob("*.json")).read_text())
    assert report["answer_mode"] == "semantic"
    assert report["answers"][0][3] == ["s1"]

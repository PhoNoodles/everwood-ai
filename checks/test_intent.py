import pytest

from app.grounding import clarification, one_at_a_time
from checks.intent import summarize
from checks.test_cache import ask, publish, replica
from checks.test_workflow import business, create


@pytest.mark.parametrize("early", [True, False])
def test_single_intent_authorization_and_provider_work(early):
    admin, user = business()
    with replica("answer", early_clarification=early, single_flight=True) as (
        api,
        calls,
        *_,
    ):
        base = create(api, admin)
        publish(api, base, admin, 5)
        calls.clear()
        question = "Where are you located and do you accept cash?"
        url = base + "/chat"
        body = {"question": question}
        assert api.post(url, json=body).status_code == 401
        assert api.post(url, json=body, headers=business()[1]).status_code == 404
        assert not calls
        assert ask(api, base, user, question=question) == one_at_a_time().model_dump()
        assert (
            ask(api, base, user, question="What about that?")
            == clarification().model_dump()
        )
        assert not api.app.state.cache.entries
        assert calls["/api/chat"] == 0
        assert calls["/api/embed"] == (0 if early else 2)
        calls.clear()
        answer = ask(
            api, base, user, question="What is the pickup fee if I order and pay today?"
        )
        assert answer["sources"]
        assert calls == {"/api/embed": 1, "/api/chat": 1}


@pytest.mark.parametrize("reply", [one_at_a_time(), clarification()])
def test_clarifications_cannot_earn_answer_credit(reply):
    cases = [{"group": "conditional", "answer": "Yes", "evidence": ["a"]}]
    report = {"dataset": "intent", "answers": [[0, reply.status, reply.answer, [], 3]]}
    assert summarize(cases, report, set())["conditional"]["false_clarifications"] == 1
    with pytest.raises(ValueError, match="Cannot credit"):
        summarize(cases, report, {0})


def test_outage_is_not_abstention():
    cases = [{"group": "unknown", "answer": None, "evidence": []}]
    report = {"dataset": "intent", "answers": [[0, "error", "", [], 3]]}
    result = summarize(cases, report, set())["unknown"]
    assert result["error"] == 1
    assert not result["abstain"]

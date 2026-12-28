"""Follow each refusal through the real API to its log event."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import sleep

import psycopg
import pytest

from app.core.logging import JsonFormatter
from checks.setup_db import dsn
from checks.test_cache import QUESTION, ask, publish, replica
from checks.test_workflow import business, create

PUBLIC = {"status", "answer", "sources"}


def events(caplog):
    formatter = JsonFormatter(include_exception_messages=False)
    rows = [
        json.loads(formatter.format(r))
        for r in caplog.records
        if r.name == "app.api.limits"
    ]
    return [r["refusal"] for r in rows if r["route"] == "grounded_chat"]


def reply(monkeypatch, api, raw):
    async def answer(system, question):
        return raw

    monkeypatch.setattr(api.app.state.models, "answer", answer)


@pytest.fixture(autouse=True)
def capture(caplog):
    # The application resets the root level, so select this logger explicitly.
    caplog.set_level(logging.INFO, logger="app.api.limits")


@pytest.mark.parametrize("shared", [False, True])
def test_reasons_are_logged_but_never_returned(monkeypatch, caplog, shared):
    admin, user = business()
    with replica("off", single_flight=shared) as (api, *_):
        base = create(api, admin)
        assert ask(api, base, user)["status"] == "insufficient"
        publish(api, base, admin, 5)
        assert ask(api, base, user)["status"] == "answered"
        bodies = []
        for changes in (
            {"evidence": [{"source": 1, "quote": "private-marker"}]},
            {"answer": "Pickup costs $6."},
            {"status": "insufficient"},
            {"status": "insufficient", "evidence": [{"source": 1, "quote": ""}]},
        ):
            raw = {
                "status": "answered",
                "answer": "Pickup costs $5.",
                "evidence": [{"source": 1, "quote": "Pickup costs $5."}],
            } | changes
            reply(monkeypatch, api, json.dumps(raw))
            bodies.append(ask(api, base, user))
    assert events(caplog) == [
        "no_evidence",
        None,
        "quote_mismatch",
        "unsupported_number",
        "model_insufficient",
        "model_insufficient",
    ]
    assert all(b.keys() == PUBLIC and b == bodies[0] for b in bodies)
    logs = json.dumps([r.__dict__ for r in caplog.records], default=str)
    for private in ("private-marker", QUESTION, "Pickup costs"):
        assert private not in logs


@pytest.mark.parametrize("shared", [False, True])
def test_a_malformed_draft_is_an_error_with_a_reason(monkeypatch, caplog, shared):
    admin, user = business()
    with replica("off", single_flight=shared) as (api, *_):
        base = create(api, admin)
        publish(api, base, admin, 5)
        reply(monkeypatch, api, "private-marker")
        r = api.post(base + "/chat", headers=user, json={"question": QUESTION})
    assert r.status_code == 503
    assert events(caplog) == ["malformed_draft"]
    assert "private-marker" not in r.text


@pytest.mark.parametrize("early", [False, True])
def test_screened_questions_keep_their_reason(caplog, early):
    admin, user = business()
    with replica("off", early_clarification=early) as (api, *_):
        base = create(api, admin)
        publish(api, base, admin, 5)
        ask(api, base, user, question="How long does it take?")
    assert events(caplog) == ["question_needs_context"]


@pytest.mark.parametrize("delay", [0, 0.5])
def test_every_waiter_logs_a_withdrawn_source(monkeypatch, caplog, delay):
    admin, user = business()
    with replica("off", single_flight=True) as (api, _, pause, started, release):
        base = create(api, admin)
        doc = publish(api, base, admin, 7)["document_id"]
        flights = api.app.state.flights
        joined = Event()
        original = flights.run

        async def observe(*args):
            # A flight registers a caller before its first await, so a request
            # sent after this event is always handled after the second join.
            if flights.pending:
                joined.set()
            return await original(*args)

        monkeypatch.setattr(flights, "run", observe)
        pause.append("/api/chat")

        def late():
            sleep(delay)
            return ask(api, base, user)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(ask, api, base, user)
            try:
                assert started.wait(10)
                second = pool.submit(late)
                assert joined.wait(10)
                assert api.delete(base + "/documents/" + doc, headers=admin).is_success
            finally:
                api.portal.call(release.set)
            assert first.result()["sources"] == second.result()["sources"] == []
        assert flights.joined == 1
    assert events(caplog) == ["evidence_changed", "evidence_changed"]


def test_a_cached_answer_whose_source_changed_is_explained(caplog):
    admin, user = business()
    with replica("answer") as (api, *_):
        base = create(api, admin)
        publish(api, base, admin, 5)
        assert ask(api, base, user)["status"] == "answered"
        # Hide the passage without a revision change, as an operator repair could.
        with psycopg.connect(dsn()) as db:
            db.execute("set session_replication_role=replica")
            db.execute(
                "update documents set is_published=false where knowledge_base_id=%s",
                (base.split("/")[-1],),
            )
        assert ask(api, base, user)["sources"] == []
    assert events(caplog) == [None, "evidence_changed"]


def test_an_unauthorized_request_has_no_reason(caplog):
    admin, _ = business()
    with replica("off") as (api, *_):
        base = create(api, admin)
        r = api.post(base + "/chat", headers=business()[1], json={"question": QUESTION})
    assert r.status_code == 404
    assert events(caplog) == [None]

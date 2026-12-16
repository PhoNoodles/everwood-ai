from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from app.providers.models import ModelError
from checks.test_cache import QUESTION, ask, publish, replica
from checks.test_workflow import business, create


@pytest.mark.parametrize("outcome", ["ok", "withdraw", "unavailable"])
def test_burst(outcome, monkeypatch):
    with replica("answer", single_flight=True) as (api, calls, pause, started, release):
        admin, user = business()
        base = create(api, admin)
        doc = publish(api, base, admin, 7)["document_id"]
        flights = api.app.state.flights
        entered = Event()
        original = flights.run
        arrivals = 0

        async def observe(*args):
            nonlocal arrivals
            arrivals += 1
            if arrivals == 4:
                entered.set()
            return await original(*args)

        monkeypatch.setattr(flights, "run", observe)
        pause.append("/api/chat")
        if outcome == "unavailable":
            original_answer = api.app.state.models.answer

            async def fail(*args):
                await original_answer(*args)
                raise ModelError("private detail")

            monkeypatch.setattr(api.app.state.models, "answer", fail)

        def post():
            return api.post(base + "/chat", headers=user, json={"question": QUESTION})

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = [pool.submit(post) for _ in range(4)]
            try:
                assert started.wait(10)
                assert entered.wait(10)
                if outcome == "withdraw":
                    assert api.delete(
                        base + "/documents/" + doc, headers=admin
                    ).is_success
            finally:
                api.portal.call(release.set)
            for future in results:
                response = future.result()
                if outcome == "unavailable":
                    assert response.status_code == 503
                    assert "private" not in response.text
                    assert "error" in response.json()
                else:
                    assert response.status_code == 200
                    assert bool(response.json()["sources"]) == (outcome == "ok")
        assert calls == {"/api/chat": 1, "/api/embed": 1}
        assert flights.joined == 3
        assert not flights.pending
        assert bool(api.app.state.cache.size) == (outcome == "ok")
        rows = api.get("/api/v1/usage", headers=admin).json()["usage"]
        assert sum(r["events"] for r in rows if r["operation"] == "chat") == 4
        assert sum(r["events"] for r in rows if r["operation"] == "generate") == 1


def test_deadline_and_next_request():
    with replica("off", single_flight=True, chat_deadline_seconds=1.5) as (
        api,
        _,
        pause,
        started,
        release,
    ):
        admin, user = business()
        base = create(api, admin)
        publish(api, base, admin, 7)
        pause.append("/api/chat")
        result = api.post(base + "/chat", headers=user, json={"question": QUESTION})
        assert started.is_set()
        assert result.status_code == 504
        assert "temporarily unavailable" in result.json()["error"]["message"]
        assert not api.app.state.flights.pending
        api.portal.call(release.set)
        assert ask(api, base, user)["answer"] == "Pickup costs $7."


def test_distinct_business_and_new_revision_do_not_join():
    with replica("embedding", single_flight=True) as (
        api,
        calls,
        pause,
        started,
        release,
    ):
        admin, user = business()
        other, second = business()
        a = create(api, admin)
        b = create(api, other)
        doc = publish(api, a, admin, 7)["document_id"]
        publish(api, b, other, 8)
        pause.append("/api/chat")
        with ThreadPoolExecutor(max_workers=1) as pool:
            old = pool.submit(ask, api, a, user)
            try:
                assert started.wait(10)
                pause.clear()
                publish(api, a, admin, 9, doc)
                assert ask(api, a, user)["answer"] == "Pickup costs $9."
                assert ask(api, b, second)["answer"] == "Pickup costs $8."
            finally:
                api.portal.call(release.set)
            assert old.result()["sources"] == []
        assert calls["/api/chat"] == 3
        assert api.app.state.flights.joined == 0

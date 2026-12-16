import asyncio

import pytest

from app.flights import Flights
from app.providers.models import ModelError, retry_delay
from app.repositories.usage import Limited


def test_cancel_one_then_last() -> None:
    async def run() -> None:
        flights = Flights[int](1)
        started = asyncio.Event()
        release = asyncio.Event()
        stopped = asyncio.Event()

        async def work() -> int:
            started.set()
            try:
                await release.wait()
                return 7
            finally:
                stopped.set()

        first = asyncio.create_task(flights.run(b"a", work))
        await started.wait()
        second = asyncio.create_task(flights.run(b"a", work))
        await asyncio.sleep(0)
        with pytest.raises(Limited):
            await flights.run(b"b", work)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert not stopped.is_set()
        release.set()
        assert await second == 7
        assert flights.joined == 1
        assert not flights.pending
        release.clear()
        stopped.clear()
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.05):
                await flights.run(b"a", work)
        await asyncio.wait_for(stopped.wait(), 1)
        assert not flights.pending
        await flights.close()
        assert not flights.running

    asyncio.run(run())


def test_failure_shared_and_retry_clean() -> None:
    async def run() -> None:
        flights = Flights[int]()
        count = 0

        async def work() -> int:
            nonlocal count
            count += 1
            await asyncio.sleep(0)
            if count == 1:
                raise ModelError
            return count

        results = await asyncio.gather(
            *(flights.run(b"q", work) for _ in range(4)), return_exceptions=True
        )
        assert all(isinstance(r, ModelError) for r in results)
        assert count == 1
        assert await flights.run(b"q", work) == 2
        await flights.close()

    asyncio.run(run())


def test_jitter_bounds() -> None:
    for attempt in range(10):
        floor = 2 ** min(attempt, 6)
        assert floor <= retry_delay(attempt) <= floor * 1.25

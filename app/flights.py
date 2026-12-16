"""Event-loop local sharing of unfinished work. No retained result cache."""

import asyncio
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from app.repositories.usage import Limited


@dataclass
class _Flight[T]:
    task: asyncio.Task[T]
    waiters: int = 0


class Flights[T]:
    def __init__(self, limit: int = 16) -> None:
        self.limit = limit
        self.pending: dict[bytes, _Flight[T]] = {}
        self.running: set[asyncio.Task[T]] = set()
        self.joined = 0

    def _done(self, task: asyncio.Task[T]) -> None:
        self.running.discard(task)
        if not task.cancelled():
            # Retrieve failures even if the last caller disconnected.
            task.exception()

    async def run(self, key: bytes, work: Callable[[], Coroutine[Any, Any, T]]) -> T:
        # No await between lookup and registration on this lifespan's loop.
        flight = self.pending.get(key)
        if flight is None or flight.task.done():
            if len(self.running) >= self.limit:
                raise Limited(1, True)
            task = asyncio.create_task(work())
            task.add_done_callback(self._done)
            self.running.add(task)
            flight = _Flight(task)
            self.pending[key] = flight
        else:
            self.joined += 1
        flight.waiters += 1
        try:
            return await asyncio.shield(flight.task)
        finally:
            flight.waiters -= 1
            if flight.waiters == 0:
                if self.pending.get(key) is flight:
                    del self.pending[key]
                if not flight.task.done():
                    flight.task.cancel()

    async def close(self) -> None:
        tasks = tuple(self.running)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.running.clear()
        self.pending.clear()

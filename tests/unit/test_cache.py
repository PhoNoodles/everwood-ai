import asyncio

import pytest
from pydantic import ValidationError

from app.cache import ExactCache
from app.core.config import Settings


def test_safe_defaults_and_bounds() -> None:
    assert Settings.model_fields["cache_mode"].default == "off"
    assert Settings.model_fields["early_clarification"].default is False
    with pytest.raises(ValidationError):
        Settings(cache_ttl_seconds=301)


def test_bounded_and_expiring() -> None:
    async def run() -> None:
        cache = ExactCache(
            Settings(
                cache_mode="answer",
                cache_ttl_seconds=1,
                cache_entries=2,
                cache_bytes=1024,
            )
        )
        cache.put(b"a", b"one")
        cache.put(b"b", b"two")
        assert cache.get(b"a") == b"one"
        cache.put(b"c", b"three")
        assert cache.get(b"b") is None
        cache.put(b"d", b"x" * 1023)
        assert cache.size == 1024
        assert len(cache.entries) == 1
        cache.put(b"e", b"y" * 1024)
        assert cache.get(b"e") is None
        assert cache.size == 1024
        await asyncio.sleep(1.1)
        assert cache.size == 0
        assert not cache.entries

    asyncio.run(run())

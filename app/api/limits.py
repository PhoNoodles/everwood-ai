"""Bound ingress before FastAPI buffers JSON. In-process budgets per replica."""

import time
from collections import Counter

from fastapi import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import _error_response
from app.core.config import Settings


class Limits:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self.active = 0
        self.minute = -1
        self.counts: Counter[str] = Counter()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        minute = int(time.monotonic() / 60)
        if minute != self.minute:
            self.minute = minute
            self.counts.clear()
        client = scope.get("client")
        address = client[0] if client else "unknown"
        if len(self.counts) >= 10000 and address not in self.counts:
            address = "overflow"
        self.counts[address] += 1
        if self.counts[address] > self.settings.request_rpm or self.active >= 16:
            await _error_response(429, headers={"Retry-After": "60"})(
                scope, receive, send
            )
            return
        limit = (
            self.settings.upload_bytes
            if scope["path"].endswith("/documents")
            else 16384
        )
        used = 0

        async def bounded() -> Message:
            nonlocal used
            message = await receive()
            used += len(message.get("body", b""))
            if used > limit:
                raise HTTPException(413, "Request too large")
            return message

        self.active += 1
        try:
            await self.app(scope, bounded, send)
        finally:
            self.active -= 1

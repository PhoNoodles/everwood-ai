"""Bound ingress before FastAPI buffers JSON. In-process budgets per replica."""

import asyncio
import logging
import time
from collections import Counter
from uuid import uuid4

from fastapi import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import _error_response
from app.core.config import Settings
from app.grounding import Refusal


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
        started = time.monotonic()
        request_id = uuid4().hex
        status = 500
        sent = False
        # Set here so that every nested copy of the scope shares one dictionary.
        state = scope.setdefault("state", {})

        async def observed(message: Message) -> None:
            nonlocal status, sent
            if message["type"] == "http.response.start":
                sent = True
                status = message["status"]
                message.setdefault("headers", []).append(
                    (b"x-request-id", request_id.encode("ascii"))
                )
            await send(message)

        try:
            if scope["path"].startswith("/api/v1/bases/") and scope["path"].endswith(
                "/chat"
            ):
                deadline = asyncio.timeout(self.settings.chat_deadline_seconds)
                try:
                    async with deadline:
                        await self._serve(scope, receive, observed)
                except TimeoutError:
                    if sent or not deadline.expired():
                        raise
                    await _error_response(
                        504, "Answers are temporarily unavailable. Please try again."
                    )(scope, receive, observed)
            else:
                await self._serve(scope, receive, observed)
        finally:
            refusal = state.get("refusal")
            logging.getLogger(__name__).info(
                "API request",
                extra={
                    "request_id": request_id,
                    "route": getattr(scope.get("route"), "name", "unmatched"),
                    "status": status,
                    "elapsed_ms": round((time.monotonic() - started) * 1000, 2),
                    # Never log an arbitrary string, only a known code.
                    "refusal": refusal.value if type(refusal) is Refusal else None,
                },
            )

    async def _serve(self, scope: Scope, receive: Receive, send: Send) -> None:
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

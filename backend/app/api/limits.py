"""Refuse request bodies that are too large, before and while they are read.

What a request may send depends on who sends it and where: little without a sign-in, enough for
the app's own requests (a drawn answer is the largest) with one, a whole file only to the upload
of study material. A declared Content-Length over the limit is refused at once; what actually
arrives is counted too, so a body sent in pieces with no declared length can't get around it.

The upload handler enforces the exact file limit; this one keeps the rest from ever reaching the
disk or the memory of a small server.
"""

import contextlib
import re
from collections.abc import Awaitable, Callable

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import error_response

# Multipart framing (boundaries, part headers) around the file itself.
MULTIPART_OVERHEAD_BYTES = 64 * 1024
# Signing in, signing up, the payment provider's webhook.
ANONYMOUS_BYTES = 1024 * 1024
# Everything the app sends except uploads. A drawing of 3 MB takes 4 as text.
SIGNED_IN_BYTES = 8 * 1024 * 1024

_UPLOAD = re.compile(r"^/api/v1/courses/[^/]+/documents/?$")


class BodyTooLargeError(Exception):
    """Raised to the reader of a body that went over its limit."""


class RequestLimits:
    """The limit of each request. `signed_in`: whether a token is a valid one; `upload_bytes`:
    the largest file its owner may upload."""

    def __init__(
        self,
        signed_in: Callable[[str], bool],
        upload_bytes: Callable[[str], Awaitable[int]],
    ) -> None:
        self._signed_in = signed_in
        self._upload_bytes = upload_bytes

    async def __call__(self, scope: Scope) -> int:
        token = _bearer_token(scope)
        if token is None or not self._signed_in(token):
            return ANONYMOUS_BYTES
        if scope["method"] == "POST" and _UPLOAD.match(scope["path"]):
            return max(SIGNED_IN_BYTES, await self._upload_bytes(token) + MULTIPART_OVERHEAD_BYTES)
        return SIGNED_IN_BYTES


def _header(scope: Scope, wanted: bytes) -> bytes | None:
    return next((value for name, value in scope["headers"] if name == wanted), None)


def _bearer_token(scope: Scope) -> str | None:
    kind, _, token = (_header(scope, b"authorization") or b"").decode("latin-1").partition(" ")
    return token.strip() if kind.lower() == "bearer" and token else None


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, limit_bytes: Callable[[Scope], Awaitable[int]]) -> None:
        self.app = app
        self.limit_bytes = limit_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        limit = await self.limit_bytes(scope)
        declared = _header(scope, b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            await _refuse(scope, receive, send)
            return

        read = 0
        over = answered = False

        async def counted() -> Message:
            nonlocal read, over
            message = await receive()
            read += len(message.get("body", b""))
            if read > limit:
                over = True
                raise BodyTooLargeError
            return message

        async def answer(message: Message) -> None:
            nonlocal answered
            if not over or answered:
                # Already answering when the limit was passed: too late to say anything else.
                answered = answered or message["type"] == "http.response.start"
                await send(message)

        with contextlib.suppress(BodyTooLargeError):
            await self.app(scope, counted, answer)
        if over and not answered:
            await _refuse(scope, receive, send)


async def _refuse(scope: Scope, receive: Receive, send: Send) -> None:
    response = error_response(413, "payload_too_large", "The request body is too large.")
    await response(scope, receive, send)

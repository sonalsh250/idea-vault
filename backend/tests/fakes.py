"""
Test doubles for the LLM providers.

Only the provider boundary is faked: the real failover loop, parameter
filtering and response parsing in `app.core.llm_client` all run unchanged.
"""

from __future__ import annotations

from collections import defaultdict, deque
from types import SimpleNamespace
from typing import Any

import httpx
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    BadRequestError,
    NotFoundError,
    RateLimitError,
)

_REQUEST = httpx.Request("POST", "https://provider.test/v1/chat/completions")


# ── Response builders ───────────────────────────────────────────────────────
def make_response(content: str | None = "ok", tool_calls: list | None = None) -> SimpleNamespace:
    """Shape-compatible stand-in for an OpenAI ChatCompletion."""
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def make_empty_response() -> SimpleNamespace:
    """Some free endpoints return a payload with no choices under load."""
    return SimpleNamespace(choices=[])


class _FakeStream:
    """Async iterator shaped like an OpenAI streaming response (choices[0].delta.content)."""

    def __init__(self, tokens: tuple[str, ...]) -> None:
        self._chunks = [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=t))]) for t in tokens]

    def __aiter__(self):
        self._it = iter(self._chunks)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration from None


def make_stream(*tokens: str) -> _FakeStream:
    return _FakeStream(tokens)


def make_tool_call(name: str, arguments: str, call_id: str = "call_1") -> SimpleNamespace:
    return SimpleNamespace(id=call_id, function=SimpleNamespace(name=name, arguments=arguments))


# ── Error builders (real openai exception classes, so `except` clauses match) ─
def _response(status: int) -> httpx.Response:
    return httpx.Response(status, request=_REQUEST)


def rate_limit_error() -> RateLimitError:
    return RateLimitError("rate limited", response=_response(429), body=None)


def not_found_error() -> NotFoundError:
    return NotFoundError("model not found", response=_response(404), body=None)


def bad_request_error() -> BadRequestError:
    return BadRequestError("bad request", response=_response(400), body=None)


def server_error(status: int = 503) -> APIStatusError:
    return APIStatusError("upstream error", response=_response(status), body=None)


def timeout_error() -> APITimeoutError:
    return APITimeoutError(request=_REQUEST)


def connection_error() -> APIConnectionError:
    return APIConnectionError(request=_REQUEST)


# ── Redis ───────────────────────────────────────────────────────────────────
class FakeRedis:
    """Minimal in-memory stand-in for the redis.asyncio calls the app makes.

    Values are returned as strings, like the real client with decode_responses=True.
    TTLs are recorded but never expire on their own (tests control time explicitly).
    """

    def __init__(self) -> None:
        self.store: dict[str, int] = {}
        self.ttls: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        self.store[key] = self.store.get(key, 0) + 1
        return self.store[key]

    async def expire(self, key: str, seconds: int) -> bool:
        self.ttls[key] = seconds
        return key in self.store

    async def get(self, key: str) -> str | None:
        return str(self.store[key]) if key in self.store else None

    async def ttl(self, key: str) -> int:
        if key not in self.store:
            return -2
        return self.ttls.get(key, -1)

    async def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            removed += self.store.pop(key, None) is not None
            self.ttls.pop(key, None)
        return removed


# ── The fake ────────────────────────────────────────────────────────────────
class FakeLLM:
    """Scriptable replacement for `llm_client._client_for`.

    Each provider has a queue of outcomes (a response to return or an exception
    to raise). An unscripted provider returns `make_response("ok")`.
    Every call is recorded as {"provider", "model", "kwargs"}.
    """

    def __init__(self) -> None:
        self._scripts: dict[str, deque] = defaultdict(deque)
        self.calls: list[dict[str, Any]] = []

    def script(self, provider: str, *outcomes: Any) -> "FakeLLM":
        self._scripts[provider].extend(outcomes)
        return self

    def providers_called(self) -> list[str]:
        return [c["provider"] for c in self.calls]

    def client_for(self, endpoint) -> SimpleNamespace:
        async def create(**kwargs):
            self.calls.append({"provider": endpoint.provider, "model": endpoint.model, "kwargs": kwargs})
            queue = self._scripts[endpoint.provider]
            outcome = queue.popleft() if queue else make_response("ok")
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

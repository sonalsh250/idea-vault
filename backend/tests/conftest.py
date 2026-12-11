"""
Shared test setup.

Runs BEFORE any `app.*` module is imported (pytest loads conftest first), which
matters because `app.core.config` builds the Settings singleton at import time.

1. Environment isolation
   Every setting is loaded from `backend/.env.example` into os.environ and the
   secrets are then overridden with dummy values. Environment variables take
   precedence over the `.env` file in pydantic-settings, so a developer's real
   `backend/.env` can never leak into a test run, and CI (which has no `.env`)
   behaves exactly like a local run. `tests/unit/test_config.py` guarantees every
   Settings field is documented in `.env.example`, which keeps this complete.

2. Network guard
   Any attempt to resolve or connect to a non-local host raises immediately, so
   a test can never call a real LLM/embedding provider, burn free-tier quota, or
   depend on the internet. Localhost stays allowed for the Docker-backed
   integration tests. Set ALLOW_NETWORK=1 only for deliberate live checks.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path

from dotenv import dotenv_values

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_EXAMPLE = BACKEND_DIR / ".env.example"

# ── 1. Environment isolation ────────────────────────────────────────────────
for _key, _value in dotenv_values(ENV_EXAMPLE).items():
    os.environ[_key] = _value or ""

TEST_ENV = {
    "SECRET_KEY": "test-secret-key-not-for-production-0123456789abcdef",
    "DEBUG": "False",
    "DATABASE_URL": "postgresql+asyncpg://test:test@localhost:5432/test",
    "MONGO_URI": "mongodb://localhost:27017/idea_vault_test",
    "MONGO_DB_NAME": "idea_vault_test",
    "REDIS_URL": "redis://localhost:6379/15",
    "ALLOWED_ORIGINS": '["http://localhost:3000"]',
    "FRONTEND_URL": "http://localhost:3000",
    # The cloud failover chain only includes providers whose key is set, so all
    # three get dummy keys to exercise the full Cerebras/Groq/OpenRouter chain.
    "LLM_PROVIDER": "openrouter",
    "OPENROUTER_API_KEY": "test-openrouter-key",
    "GROQ_API_KEY": "test-groq-key",
    "CEREBRAS_API_KEY": "test-cerebras-key",
    "OPENAI_API_KEY": "",
    "ANTHROPIC_API_KEY": "",
    "HUGGINGFACE_API_TOKEN": "test-hf-token",
    "CLOUDINARY_CLOUD_NAME": "test-cloud",
    "CLOUDINARY_API_KEY": "test-cloudinary-key",
    "CLOUDINARY_API_SECRET": "test-cloudinary-secret",
    "GOOGLE_CLIENT_ID": "test-google-client-id",
    "GOOGLE_CLIENT_SECRET": "test-google-client-secret",
    "RESEND_API_KEY": "",
    "EMAIL_OVERRIDE_TO": "",
    # Observability must stay inert in tests.
    "SENTRY_DSN": "",
    "LANGFUSE_PUBLIC_KEY": "",
    "LANGFUSE_SECRET_KEY": "",
}
os.environ.update(TEST_ENV)

# ── 2. Network guard ────────────────────────────────────────────────────────
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0", ""}


class NetworkAccessBlocked(RuntimeError):
    """Raised when a test tries to reach a non-local host."""


def _is_local(host: object) -> bool:
    """Loopback, private-network addresses, and single-label hostnames are allowed.

    Private ranges and dot-less names (e.g. `test-postgres`) cover the throwaway
    database containers on the Docker test network; every public host (all LLM,
    embedding, email and image providers, Atlas, Neon, Upstash) stays blocked.
    """
    import ipaddress

    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode(errors="ignore")
    host = str(host).lower()
    if host in _LOCAL_HOSTS or host.startswith("127."):
        return True
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return "." not in host  # Docker service name, never a public domain


if os.environ.get("ALLOW_NETWORK") != "1":
    _real_getaddrinfo = socket.getaddrinfo
    _real_connect = socket.socket.connect
    _real_connect_ex = socket.socket.connect_ex

    def _guarded_getaddrinfo(host, *args, **kwargs):
        if not _is_local(host):
            raise NetworkAccessBlocked(f"Tests must not resolve external host {host!r}")
        return _real_getaddrinfo(host, *args, **kwargs)

    def _check_address(address) -> None:
        # Unix-domain sockets (str/bytes paths, e.g. the Docker socket) are local.
        if isinstance(address, tuple) and not _is_local(address[0]):
            raise NetworkAccessBlocked(f"Tests must not connect to external address {address!r}")

    def _guarded_connect(self, address):
        _check_address(address)
        return _real_connect(self, address)

    def _guarded_connect_ex(self, address):
        _check_address(address)
        return _real_connect_ex(self, address)

    socket.getaddrinfo = _guarded_getaddrinfo
    socket.socket.connect = _guarded_connect
    socket.socket.connect_ex = _guarded_connect_ex


# ── Shared fixtures ─────────────────────────────────────────────────────────
import pytest  # noqa: E402  (must come after the environment is prepared)

from tests.fakes import FakeLLM  # noqa: E402


@pytest.fixture
def fake_llm(monkeypatch) -> FakeLLM:
    """Replace every LLM provider client with a scriptable in-memory fake.

    Usage:
        fake_llm.script("cerebras", rate_limit_error())
        fake_llm.script("groq", make_response("LISTING"))
        result = await create_chat_completion(...)
        assert fake_llm.providers_called() == ["cerebras", "groq"]
    """
    from app.core import llm_client

    fake = FakeLLM()
    monkeypatch.setattr(llm_client, "_client_for", fake.client_for)
    return fake


@pytest.fixture
def fake_embedding(monkeypatch):
    """Deterministic 384-dimension embedding — no Hugging Face call.

    Same text → same vector, different text → (almost certainly) different vector,
    which is all the code under test relies on.
    """
    import hashlib

    from app.services import embedding_service

    def _embed(text: str) -> list[float]:
        digest = hashlib.sha256(text.encode()).digest()
        return [digest[i % len(digest)] / 255.0 for i in range(384)]

    monkeypatch.setattr(embedding_service, "generate_embedding", _embed)
    return _embed

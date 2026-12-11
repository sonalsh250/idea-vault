"""
Integration fixtures: the real FastAPI app against real Postgres, Redis and MongoDB.

The databases are throwaway containers started by `docker-compose.test.yml`; their
URLs arrive as TEST_DATABASE_URL / TEST_REDIS_URL / TEST_MONGO_URI. Without those
variables every integration test is skipped (so plain `pytest` still works anywhere).

No app code is changed for testing: the app's own connection globals
(`postgres.engine`/`AsyncSessionLocal`, `redis.redis_client`, `mongodb.client`)
are pointed at the test containers for each test, and every test starts from
empty databases.

Faked at the boundary (never called for real): LLM providers, Hugging Face
embeddings, Cloudinary, Resend email. Emails are captured in `outbox` so tests
can follow verification and password-reset links like a real user.
"""

from __future__ import annotations

import itertools
import os
from dataclasses import dataclass, field

import httpx
import pytest
import redis.asyncio as aioredis
from motor.motor_asyncio import AsyncIOMotorClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import auth as auth_api
from app.api import ideas as ideas_api
from app.core.config import settings
from app.db import mongodb, postgres
from app.db import redis as redis_db
from app.main import app
from app.services import image_service

_REQUIRED = ("TEST_DATABASE_URL", "TEST_REDIS_URL", "TEST_MONGO_URI")
_HERE = os.path.dirname(__file__)


def pytest_collection_modifyitems(config, items):
    for item in items:
        if str(item.path).startswith(_HERE):
            item.add_marker(pytest.mark.integration)


@pytest.fixture(autouse=True)
def _require_test_databases():
    missing = [name for name in _REQUIRED if not os.environ.get(name)]
    if missing:
        pytest.skip(
            "integration tests need the test databases: docker compose -f docker-compose.test.yml run --rm tests"
        )


# ── Databases ───────────────────────────────────────────────────────────────
@pytest.fixture(autouse=True)
async def databases(_require_test_databases, monkeypatch):
    """Point the app at the test containers and start every test from empty data."""
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=NullPool)
    monkeypatch.setattr(postgres, "engine", engine)
    monkeypatch.setattr(
        postgres, "AsyncSessionLocal", async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    )
    await postgres.init_db()
    async with engine.begin() as conn:
        tables = ", ".join(t.name for t in postgres.Base.metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))

    redis_client = aioredis.from_url(os.environ["TEST_REDIS_URL"], encoding="utf-8", decode_responses=True)
    await redis_client.flushdb()
    monkeypatch.setattr(redis_db, "redis_client", redis_client)

    mongo_client = AsyncIOMotorClient(os.environ["TEST_MONGO_URI"])
    await mongo_client.drop_database(settings.MONGO_DB_NAME)
    monkeypatch.setattr(mongodb, "client", mongo_client)

    yield {"engine": engine, "redis": redis_client, "mongo": mongo_client[settings.MONGO_DB_NAME]}

    await redis_client.aclose()
    mongo_client.close()
    await engine.dispose()


@pytest.fixture
def mongo(databases):
    return databases["mongo"]


@pytest.fixture
def redis(databases):
    return databases["redis"]


# ── Faked outside services ──────────────────────────────────────────────────
@pytest.fixture(autouse=True)
def _no_real_llm(fake_llm):
    """Every integration test runs with the fake LLM installed (unscripted = 'ok')."""
    return fake_llm


@pytest.fixture(autouse=True)
def _no_real_embeddings(fake_embedding):
    return fake_embedding


@dataclass
class Outbox:
    verification: dict[str, str] = field(default_factory=dict)
    password_reset: dict[str, str] = field(default_factory=dict)


@pytest.fixture(autouse=True)
def outbox(monkeypatch) -> Outbox:
    box = Outbox()

    async def _verification(to_email: str, token: str) -> None:
        box.verification[to_email] = token

    async def _reset(to_email: str, token: str) -> None:
        box.password_reset[to_email] = token

    monkeypatch.setattr(auth_api, "send_verification_email", _verification)
    monkeypatch.setattr(auth_api, "send_password_reset_email", _reset)
    return box


@dataclass
class CloudinaryCalls:
    uploads: list = field(default_factory=list)
    deletes: list = field(default_factory=list)


@pytest.fixture(autouse=True)
def cloudinary_calls(monkeypatch) -> CloudinaryCalls:
    calls = CloudinaryCalls()

    def _upload(contents, **kwargs):
        calls.uploads.append(kwargs)
        return {"secure_url": f"https://res.cloudinary.com/test/image/upload/{kwargs.get('folder', 'x')}/img.png"}

    async def _delete(public_id: str) -> None:
        calls.deletes.append(public_id)

    monkeypatch.setattr(image_service.cloudinary.uploader, "upload", _upload)
    monkeypatch.setattr(ideas_api, "delete_image", _delete)
    return calls


# ── Users ───────────────────────────────────────────────────────────────────
_ip_counter = itertools.count(1)
DEFAULT_PASSWORD = "Test-pass1"


def fresh_ip() -> str:
    """A new client IP per auth request, so the per-IP limiter never interferes
    with tests that are not about rate limiting."""
    n = next(_ip_counter)
    return f"10.{n // 65025 % 255}.{n // 255 % 255}.{n % 255}"


@dataclass
class ApiUser:
    client: httpx.AsyncClient
    email: str
    password: str
    access_token: str = ""
    id: str = ""

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"}

    async def get(self, url, **kw):
        return await self.client.get(url, headers=self.headers, **kw)

    async def post(self, url, **kw):
        return await self.client.post(url, headers=self.headers, **kw)

    async def put(self, url, **kw):
        return await self.client.put(url, headers=self.headers, **kw)

    async def patch(self, url, **kw):
        return await self.client.patch(url, headers=self.headers, **kw)

    async def delete(self, url, **kw):
        return await self.client.delete(url, headers=self.headers, **kw)


@pytest.fixture
async def new_client():
    """Factory for anonymous clients, each with its own cookie jar."""
    clients: list[httpx.AsyncClient] = []

    def _make() -> httpx.AsyncClient:
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        clients.append(client)
        return client

    yield _make
    for client in clients:
        await client.aclose()


@pytest.fixture
async def make_user(new_client, outbox):
    """Register -> verify email (via the captured link) -> log in, through the real API."""
    counter = itertools.count(1)

    async def _make(email: str | None = None, password: str = DEFAULT_PASSWORD) -> ApiUser:
        email = email or f"user{next(counter)}@example.com"
        user = ApiUser(client=new_client(), email=email, password=password)
        r = await user.client.post(
            "/api/auth/register",
            json={"email": email, "password": password},
            headers={"X-Forwarded-For": fresh_ip()},
        )
        assert r.status_code == 201, r.text
        user.id = r.json()["id"]
        r = await user.client.get("/api/auth/verify-email", params={"token": outbox.verification[email]})
        assert r.status_code == 200, r.text
        r = await user.client.post(
            "/api/auth/login",
            json={"email": email, "password": password},
            headers={"X-Forwarded-For": fresh_ip()},
        )
        assert r.status_code == 200, r.text
        user.access_token = r.json()["access_token"]
        return user

    return _make


@pytest.fixture
async def alice(make_user) -> ApiUser:
    return await make_user("alice@example.com")


@pytest.fixture
async def bob(make_user) -> ApiUser:
    return await make_user("bob@example.com")


# ── Small data helpers ──────────────────────────────────────────────────────
def _with_id(doc: dict) -> dict:
    """Responses expose MongoDB ids as `_id` (alias); give tests one name to use."""
    doc.setdefault("id", doc.get("_id"))
    return doc


async def create_idea(user: ApiUser, **overrides) -> dict:
    body = {"title": "Budget app", "summary": "Track spending by category.", **overrides}
    r = await user.post("/api/ideas/create", json=body)
    assert r.status_code == 201, r.text
    return _with_id(r.json())


async def create_task(user: ApiUser, idea_id: str, title: str = "Sketch UI") -> dict:
    r = await user.post(f"/api/ideas/{idea_id}/tasks", json={"title": title})
    assert r.status_code == 201, r.text
    return _with_id(r.json())


async def create_collection(user: ApiUser, name: str = "Side projects") -> dict:
    r = await user.post("/api/collections", json={"name": name})
    assert r.status_code == 201, r.text
    return _with_id(r.json())

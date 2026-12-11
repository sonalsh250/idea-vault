"""Login brute-force protection (regression for BUG-005).

The per-IP limiter trusts X-Forwarded-For, which callers can fake. The
per-account limiter must stop password guessing against one account no matter
how the IP header is varied. Runs the real /api/auth/login endpoint over ASGI;
only the database and Redis are replaced with in-memory fakes.
"""

from types import SimpleNamespace

import httpx
import pytest

from app.api import auth
from app.core.security import hash_password
from app.db.postgres import get_db
from app.db.redis import get_redis
from app.main import app
from tests.fakes import FakeRedis

RIGHT = "Right-pass1"
WRONG = "Wrong-pass1"
VICTIM = "victim@example.com"


class _FakeSession:
    """Returns the configured user for any lookup; accepts writes silently."""

    def __init__(self, user):
        self.user = user

    async def execute(self, *args, **kwargs):
        return SimpleNamespace(scalar_one_or_none=lambda: self.user)

    def add(self, obj):
        pass

    async def commit(self):
        pass


def _user():
    return SimpleNamespace(
        id="user-1",
        email=VICTIM,
        hashed_password=hash_password(RIGHT),
        is_active=True,
        email_verified=True,
        auth_provider=None,
        auth_providers=["local"],
    )


@pytest.fixture
def redis():
    return FakeRedis()


def _client(redis, user):
    async def _db():
        yield _FakeSession(user)

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_redis] = lambda: redis
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_redis, None)


_counter = iter(range(1, 10_000))


async def _login(client, password, email=VICTIM):
    # A brand-new fake client IP on EVERY request: the per-IP limiter never trips,
    # so whatever blocks the request can only be the per-account limiter.
    fake_ip = f"10.0.{next(_counter) // 250}.{next(_counter) % 250}"
    return await client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": fake_ip},
    )


async def test_spoofed_ip_header_no_longer_bypasses_the_login_limit(redis):
    async with _client(redis, _user()) as client:
        statuses = [(await _login(client, WRONG)).status_code for _ in range(5)]
        sixth = await _login(client, WRONG)
        even_right_password = await _login(client, RIGHT)
    assert statuses == [401] * 5
    assert sixth.status_code == 429
    assert "Retry-After" in sixth.headers
    assert even_right_password.status_code == 429  # locked for the window


async def test_correct_password_clears_earlier_failures(redis):
    async with _client(redis, _user()) as client:
        for _ in range(4):
            assert (await _login(client, WRONG)).status_code == 401
        assert (await _login(client, RIGHT)).status_code == 200
        # Counter was reset, so four more typos are still allowed.
        assert [(await _login(client, WRONG)).status_code for _ in range(4)] == [401] * 4


async def test_unknown_emails_are_throttled_the_same_way(redis):
    # Same behaviour as a real account, so the limiter cannot be used to discover accounts.
    async with _client(redis, None) as client:
        statuses = [(await _login(client, WRONG, email="nobody@example.com")).status_code for _ in range(6)]
    assert statuses == [401] * 5 + [429]


async def test_email_case_does_not_create_a_separate_counter(redis):
    async with _client(redis, _user()) as client:
        for email in ["victim@example.com", "Victim@example.com", "VICTIM@example.com"] * 2:
            last = await _login(client, WRONG, email=email)
    assert last.status_code == 429


async def test_other_accounts_are_not_affected(redis):
    async with _client(redis, _user()) as client:
        for _ in range(6):
            await _login(client, WRONG)
    async with _client(redis, None) as client:
        assert (await _login(client, WRONG, email="someone-else@example.com")).status_code == 401


async def test_raw_emails_are_never_stored_in_redis(redis):
    async with _client(redis, _user()) as client:
        await _login(client, WRONG)
    assert redis.store, "a failure should have been recorded"
    assert all(VICTIM not in key for key in redis.store)
    assert auth._login_account_key(VICTIM) in redis.store

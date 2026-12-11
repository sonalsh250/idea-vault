"""Unexpected errors in auth endpoints must fail cleanly (regression for BUG-002).

Uses the real FastAPI app over ASGI with only the database dependency replaced
by one that fails, so no Postgres is needed. Before the fix, the error handler in
verify-email itself crashed with NameError (undefined `logger`): no Sentry event
and a bare 500 instead of the friendly JSON message.
"""

import httpx
import pytest

from app.api import auth
from app.db.postgres import get_db
from app.main import app


class _BrokenSession:
    async def execute(self, *args, **kwargs):
        raise ConnectionError("database is unreachable")


async def _broken_db():
    yield _BrokenSession()


@pytest.fixture
def client_with_broken_db():
    app.dependency_overrides[get_db] = _broken_db
    transport = httpx.ASGITransport(app=app)
    yield httpx.AsyncClient(transport=transport, base_url="http://test")
    app.dependency_overrides.pop(get_db, None)


def test_auth_module_defines_its_logger():
    assert hasattr(auth, "logger")


async def test_verify_email_returns_clean_500_when_the_database_fails(client_with_broken_db):
    async with client_with_broken_db as client:
        response = await client.get("/api/auth/verify-email", params={"token": "anything"})
    assert response.status_code == 500
    assert response.json() == {"detail": "Something went wrong. Please try again."}

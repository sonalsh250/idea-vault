"""Deploy identity: which commit is running, and which release Sentry reports.

The post-deploy smoke job (`.github/workflows/cd.yml`) polls `/health` until
`commit` equals the merged SHA, so it knows the new build is live before it
checks anything. Render sets RENDER_GIT_COMMIT on every deploy; locally it is
empty and `/health` reports "unknown".
"""

import httpx
import pytest

from app import main
from app.core.config import Settings
from app.main import app

SHA = "1b6793c0123456789abcdef0123456789abcdef0"


@pytest.fixture
def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_health_reports_the_running_commit(client, monkeypatch):
    monkeypatch.setattr(main.settings, "RENDER_GIT_COMMIT", SHA)
    async with client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.1", "commit": SHA}


async def test_health_says_unknown_when_no_commit_is_set(client, monkeypatch):
    monkeypatch.setattr(main.settings, "RENDER_GIT_COMMIT", "")
    async with client:
        response = await client.get("/health")
    assert response.json()["commit"] == "unknown"


@pytest.mark.parametrize(
    ("sentry_release", "render_commit", "expected"),
    [
        ("", SHA, SHA),  # Render deploy, nothing set by hand → the commit
        ("v1.2.3", SHA, "v1.2.3"),  # an explicit value always wins
        ("", "", None),  # local dev → let Sentry decide
    ],
)
def test_sentry_release_falls_back_to_the_render_commit(sentry_release, render_commit, expected):
    settings = Settings(_env_file=None, SENTRY_RELEASE=sentry_release, RENDER_GIT_COMMIT=render_commit)
    assert settings.sentry_release == expected

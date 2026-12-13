"""Sentry must start with the installed SDK and must not send personal data (BUG-011).

Sentry only starts when SENTRY_DSN is set, which is only true on Render, so before
this test nothing in CI ever ran `sentry_sdk.init`. Sentry 3.0 removed the
`send_default_pii` option; the backend crashed on start in production while
every test stayed green.

A fake DSN is enough: `init` validates the options without contacting Sentry,
and the network guard in conftest.py would stop any real request.

Since 3.0, any `data_collection` category that is left out IS collected
(including request bodies and AI prompts), so each one we keep private is
asserted here.
"""

import pytest
import sentry_sdk

from app.core.config import Settings
from app.core.sentry import init_sentry

FAKE_DSN = "https://public@o0.ingest.sentry.io/0"


@pytest.fixture
def sentry_client():
    init_sentry(Settings(_env_file=None, SENTRY_DSN=FAKE_DSN, SENTRY_RELEASE="test-release"))
    client = sentry_sdk.get_client()
    yield client
    client.close(timeout=0)
    sentry_sdk.get_global_scope().set_client(None)  # back to the inert default


def test_sentry_starts_with_the_installed_sdk(sentry_client):
    assert sentry_client.is_active()
    assert sentry_client.options["release"] == "test-release"


def test_no_user_details_cookies_or_bodies_are_sent(sentry_client):
    collected = sentry_client.options["data_collection"]
    assert collected["user_info"] is False
    assert collected["cookies"]["mode"] == "off"
    assert collected["http_bodies"] == []


def test_no_ai_prompts_or_answers_are_sent(sentry_client):
    # User ideas reach the LLM inside prompts; Langfuse owns LLM observability.
    collected = sentry_client.options["data_collection"]
    assert collected["gen_ai"] == {"inputs": False, "outputs": False}


def test_sentry_stays_off_without_a_dsn(monkeypatch):
    def must_not_start(*args, **kwargs):
        raise AssertionError("Sentry started without a DSN")

    monkeypatch.setattr(sentry_sdk, "init", must_not_start)
    init_sentry(Settings(_env_file=None, SENTRY_DSN=""))

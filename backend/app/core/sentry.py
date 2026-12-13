"""Sentry error tracking — inert unless SENTRY_DSN is set.

Started before the FastAPI app is created so it wraps startup and every request.
FastAPI/Starlette integrations are enabled automatically by sentry-sdk.

Guarded by tests/unit/test_sentry_init.py, which starts Sentry with a fake DSN:
Sentry is only switched on in production, so without that test a start-up crash
here would only show up as a failed deploy (BUG-011).
"""

import logging

from app.core.config import Settings

_log = logging.getLogger("app")

# What Sentry may collect automatically (sentry-sdk 3.x). Anything left out of
# this dict IS collected, so every private category is switched off explicitly:
# no user identity, no cookies, no request/response bodies, and no AI prompts or
# answers (they contain users' ideas). Headers and URL query parameters keep
# Sentry's built-in scrubbing of auth/token/session/cookie-like keys.
DATA_COLLECTION = {
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_bodies": [],
    "gen_ai": {"inputs": False, "outputs": False},
}


def init_sentry(settings: Settings) -> None:
    if not settings.SENTRY_DSN:
        return

    import sentry_sdk
    from sentry_sdk.integrations.openai import OpenAIIntegration

    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.SENTRY_ENVIRONMENT,
        release=settings.sentry_release,
        # Performance tracing (enables frontend→backend distributed traces).
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
        data_collection=DATA_COLLECTION,
        # Cross-provider failover deliberately handles provider errors
        # (429/404/400) by trying the next endpoint, so Sentry's OpenAI
        # integration would otherwise report every expected failover attempt as
        # a separate issue. Disable it — Langfuse owns LLM observability.
        disabled_integrations=[OpenAIIntegration()],
    )
    _log.info("Sentry initialised (environment=%s)", settings.SENTRY_ENVIRONMENT)

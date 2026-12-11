"""Configuration contract and Postgres URL handling.

- `.env.example` must document every setting (incident I-6: config drift).
- Neon-style URLs must be normalised for asyncpg (past production startup failure).
- The engine must keep `pool_pre_ping` (incident I-3: hosted Postgres drops idle connections).
"""

from pathlib import Path

import pytest
from dotenv import dotenv_values

from app.core.config import Settings
from app.db import postgres

ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"


# ── .env.example contract ───────────────────────────────────────────────────
def test_env_example_documents_every_setting():
    documented = set(dotenv_values(ENV_EXAMPLE))
    fields = set(Settings.model_fields)
    assert fields - documented == set(), "Add these to backend/.env.example"
    assert documented - fields == set(), "These in backend/.env.example are not read by config.py"


def test_env_example_values_are_valid_settings():
    values = {k: v for k, v in dotenv_values(ENV_EXAMPLE).items() if v is not None}
    settings = Settings(_env_file=None, **values)
    assert settings.ALLOWED_ORIGINS == ["http://localhost:3000"]


# ── ALLOWED_ORIGINS parsing ─────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('["https://a.com", "https://b.com"]', ["https://a.com", "https://b.com"]),
        ("https://a.com, https://b.com", ["https://a.com", "https://b.com"]),
        ("https://a.com", ["https://a.com"]),
        (["https://a.com"], ["https://a.com"]),
    ],
)
def test_allowed_origins_accepts_json_list_or_comma_string(raw, expected):
    assert Settings(_env_file=None, ALLOWED_ORIGINS=raw).ALLOWED_ORIGINS == expected


def test_allowed_origins_json_from_environment(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", '["https://a.com","https://b.com"]')
    assert Settings(_env_file=None).ALLOWED_ORIGINS == ["https://a.com", "https://b.com"]


def test_allowed_origins_comma_string_from_environment(monkeypatch):
    # Regression for BUG-003: the comma form used to crash startup with SettingsError.
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://a.com, https://b.com")
    assert Settings(_env_file=None).ALLOWED_ORIGINS == ["https://a.com", "https://b.com"]


def test_allowed_origins_from_a_dotenv_file(tmp_path, monkeypatch):
    # Same field read from a .env file (how docker-compose / local dev load it).
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text('ALLOWED_ORIGINS=["https://a.com","https://b.com"]\n')
    assert Settings(_env_file=env_file).ALLOWED_ORIGINS == ["https://a.com", "https://b.com"]
    env_file.write_text("ALLOWED_ORIGINS=https://a.com,https://b.com\n")
    assert Settings(_env_file=env_file).ALLOWED_ORIGINS == ["https://a.com", "https://b.com"]


# ── Postgres URL normalisation ──────────────────────────────────────────────
def test_neon_url_is_normalised_for_asyncpg():
    url, connect_args = postgres._build_engine_url(
        "postgresql://user:pw@ep-x.neon.tech/neondb?sslmode=require&channel_binding=require"
    )
    assert url == "postgresql+asyncpg://user:pw@ep-x.neon.tech/neondb"
    assert "ssl" in connect_args


@pytest.mark.parametrize("scheme", ["postgres", "postgresql"])
def test_plain_schemes_are_upgraded_to_asyncpg(scheme):
    url, connect_args = postgres._build_engine_url(f"{scheme}://u:p@localhost:5432/db")
    assert url == "postgresql+asyncpg://u:p@localhost:5432/db"
    assert connect_args == {}


def test_unrelated_query_params_are_preserved():
    url, _ = postgres._build_engine_url("postgresql+asyncpg://u:p@h/db?application_name=vault&sslmode=disable")
    assert url == "postgresql+asyncpg://u:p@h/db?application_name=vault"


def test_engine_tests_pooled_connections_before_use():
    pool = postgres.engine.sync_engine.pool
    assert pool._pre_ping is True
    assert pool._recycle == 300

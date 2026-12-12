"""Password hashing and access-token handling (app/core/security.py).

A token failure must ALWAYS come back as None (never raise), because
get_current_user turns None into one uniform 401 that reveals nothing about why.
"""

import base64
import json
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.core import security
from app.core.config import settings


# ── Passwords ───────────────────────────────────────────────────────────────
def test_hash_is_not_plaintext_and_verifies():
    hashed = security.hash_password("correct horse battery staple")
    assert hashed != "correct horse battery staple"
    assert security.verify_password("correct horse battery staple", hashed)


def test_wrong_password_is_rejected():
    hashed = security.hash_password("right-password")
    assert not security.verify_password("wrong-password", hashed)


def test_same_password_hashes_differently_each_time():
    # A per-hash salt means identical passwords never share a stored hash.
    assert security.hash_password("same") != security.hash_password("same")


def test_long_password_at_login_never_raises():
    # Regression for BUG-001: bcrypt>=5 raises on > 72 bytes; login must just say "no".
    hashed = security.hash_password("Short-pass1")
    assert security.verify_password("x" * 500, hashed) is False


def test_user_who_registered_a_long_password_under_bcrypt4_can_still_log_in():
    # bcrypt<5 silently used only the first 72 bytes when hashing. Their stored hash
    # is therefore the hash of those 72 bytes, and the full password must still match.
    long_password = "Aa1" + "y" * 100
    legacy_hash = security.hash_password(long_password[:72])
    assert security.verify_password(long_password, legacy_hash) is True


# ── Access tokens ───────────────────────────────────────────────────────────
def test_access_token_round_trip_returns_subject():
    token = security.create_access_token("user-123")
    assert security.decode_access_token(token) == "user-123"


def test_expired_token_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, "ACCESS_TOKEN_EXPIRE_MINUTES", -1)
    token = security.create_access_token("user-123")
    assert security.decode_access_token(token) is None


def test_token_signed_with_another_secret_is_rejected():
    forged = jwt.encode(
        {"sub": "user-123", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        "attacker-secret-that-is-long-enough-for-hs256",
        algorithm="HS256",
    )
    assert security.decode_access_token(forged) is None


def _b64url(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def test_tampered_payload_is_rejected():
    header, _payload, signature = security.create_access_token("user-123").split(".")
    exp = int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp())
    tampered = ".".join([header, _b64url({"sub": "admin", "exp": exp}), signature])
    assert security.decode_access_token(tampered) is None


def test_alg_none_token_is_rejected():
    # Classic JWT attack: strip the signature and declare "alg": "none".
    exp = int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp())
    unsigned = f"{_b64url({'alg': 'none', 'typ': 'JWT'})}.{_b64url({'sub': 'user-123', 'exp': exp})}."
    assert security.decode_access_token(unsigned) is None


# HS512 recommends a longer key than our HS256 secret; irrelevant to what this test checks.
@pytest.mark.filterwarnings("ignore::jwt.warnings.InsecureKeyLengthWarning")
def test_token_with_a_different_algorithm_is_rejected():
    # Only the configured algorithm is accepted, even with the right secret.
    token = jwt.encode(
        {"sub": "user-123", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        settings.SECRET_KEY,
        algorithm="HS512",
    )
    assert security.decode_access_token(token) is None


@pytest.mark.parametrize("garbage", ["", "not-a-jwt", "a.b.c", "eyJ.eyJ.sig", " "])
def test_malformed_tokens_return_none_instead_of_raising(garbage):
    assert security.decode_access_token(garbage) is None


def test_token_without_subject_yields_none():
    token = jwt.encode(
        {"exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    assert security.decode_access_token(token) is None


# Made by python-jose (the library used before PyJWT, BUG-008) with the test secret
# and exp = 2100-01-01. Proves logged-in users stay logged in across the switch.
_TOKEN_FROM_PYTHON_JOSE = (
    # Test-secret token with no real data; gitleaks:allow marks it as reviewed.
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1c2VyLTEyMyIsImV4cCI6NDEwMjQ0NDgwMH0."  # gitleaks:allow
    "M83DP3Ycv6Eb4xTM6u_L4R-WRKAZcCKQDRxIl7kq2lI"  # gitleaks:allow
)


def test_token_issued_by_the_previous_jwt_library_still_works():
    assert settings.SECRET_KEY == "test-secret-key-not-for-production-0123456789abcdef"
    assert security.decode_access_token(_TOKEN_FROM_PYTHON_JOSE) == "user-123"


# ── Refresh tokens ──────────────────────────────────────────────────────────
def test_refresh_tokens_are_long_random_and_unique():
    tokens = {security.create_refresh_token() for _ in range(50)}
    assert len(tokens) == 50
    assert all(len(t) >= 64 for t in tokens)
    # Opaque by design — must not be a JWT that could be decoded client-side.
    assert all(t.count(".") != 2 for t in tokens)

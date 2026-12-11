"""API boundary validation (charter: validate every field at the API boundary)."""

import pytest
from pydantic import ValidationError

from app.schemas.idea import IdeaCreate, IdeaUpdate

VALID = {"title": "Budget app", "summary": "Track spending by category."}


def test_minimal_valid_idea_gets_safe_defaults():
    idea = IdeaCreate(**VALID)
    assert (idea.status.value, idea.priority.value, idea.tags) == ("raw", "low", [])


@pytest.mark.parametrize(
    "overrides",
    [
        {"title": ""},
        {"title": "x" * 201},
        {"summary": ""},
        {"summary": "x" * 1301},
        {"status": "done"},
        {"priority": "urgent"},
        {"tags": ["ok", "   "]},
        {"tags": ["x" * 51]},
        {"tags": ["Fitness", "fitness"]},  # duplicates are case-insensitive
    ],
    ids=[
        "empty-title",
        "long-title",
        "empty-summary",
        "long-summary",
        "bad-status",
        "bad-priority",
        "blank-tag",
        "long-tag",
        "duplicate-tag",
    ],
)
def test_invalid_idea_payloads_are_rejected(overrides):
    with pytest.raises(ValidationError):
        IdeaCreate(**{**VALID, **overrides})


def test_tags_are_trimmed():
    assert IdeaCreate(**VALID, tags=["  health  "]).tags == ["health"]


# ── Password length (regression for BUG-001) ────────────────────────────────
def _password_models():
    from app.schemas.user import ChangePasswordRequest, ResetPasswordRequest, UserCreate

    return [
        lambda pw: UserCreate(email="a@example.com", password=pw),
        lambda pw: ResetPasswordRequest(token="t", new_password=pw),
        lambda pw: ChangePasswordRequest(current_password="Old-pass1", new_password=pw),
    ]


@pytest.mark.parametrize("build", _password_models(), ids=["signup", "reset", "change"])
def test_overlong_password_is_rejected_at_the_api_boundary(build):
    with pytest.raises(ValidationError, match="at most 72 bytes"):
        build("Aa1" + "x" * 100)


@pytest.mark.parametrize("build", _password_models(), ids=["signup", "reset", "change"])
def test_password_of_exactly_72_bytes_is_accepted(build):
    build("Aa1" + "x" * 69)  # 72 bytes — must not raise


def test_password_limit_counts_bytes_not_characters():
    # "é" is 2 bytes in UTF-8: 3 + 35*2 = 73 bytes, although only 38 characters.
    from app.schemas.user import UserCreate

    with pytest.raises(ValidationError, match="at most 72 bytes"):
        UserCreate(email="a@example.com", password="Aa1" + "é" * 35)


def test_partial_update_is_allowed_but_still_validated():
    assert IdeaUpdate(status="shipped").status.value == "shipped"
    with pytest.raises(ValidationError):
        IdeaUpdate(title="")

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


@pytest.mark.xfail(
    strict=True,
    reason="Known bug (found in Phase 1, not yet fixed): bcrypt>=5 raises ValueError for passwords over "
    "72 bytes, and no password schema caps the length, so signup/reset/change-password/login with a "
    "long password return a 500 instead of a 422 validation error.",
)
def test_overlong_password_is_rejected_at_the_api_boundary():
    from app.schemas.user import UserCreate

    with pytest.raises(ValidationError):
        UserCreate(email="a@example.com", password="Aa1" + "x" * 100)


def test_partial_update_is_allowed_but_still_validated():
    assert IdeaUpdate(status="shipped").status.value == "shipped"
    with pytest.raises(ValidationError):
        IdeaUpdate(title="")

"""Status-aware ranking, compound-query splitting, model tiering, session window."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.ai.query_decomposer import _split_query
from app.core.llm_config import ModelTier, select_tier_for_intent
from app.services import session_service
from app.services.vector_search import rerank_by_status

STATUSES = ["raw", "exploring", "validated", "building", "shipped", "abandoned"]


# ── rerank_by_status ────────────────────────────────────────────────────────
def test_active_idea_outranks_completed_idea_at_equal_similarity():
    ideas = [{"id": "s", "status": "shipped", "score": 0.8}, {"id": "r", "status": "raw", "score": 0.8}]
    assert [i["id"] for i in rerank_by_status(ideas)] == ["r", "s"]


def test_completed_ideas_are_demoted_not_hidden():
    # A much more relevant shipped idea still beats a weak active one.
    ideas = [{"id": "r", "status": "raw", "score": 0.5}, {"id": "s", "status": "shipped", "score": 1.0}]
    assert [i["id"] for i in rerank_by_status(ideas)] == ["s", "r"]


def test_abandoned_is_demoted_more_than_shipped():
    ideas = [{"id": "a", "status": "abandoned", "score": 1.0}, {"id": "s", "status": "shipped", "score": 1.0}]
    assert [i["id"] for i in rerank_by_status(ideas)] == ["s", "a"]


def test_original_score_is_preserved_for_observability():
    ideas = [{"status": "shipped", "score": 0.9}]
    ranked = rerank_by_status(ideas)
    assert ranked[0]["score"] == 0.9
    assert ranked[0]["adjusted_score"] == pytest.approx(0.54)


def test_missing_or_unknown_fields_are_treated_as_neutral():
    ranked = rerank_by_status([{}, {"status": "mystery", "score": 0.5}])
    assert ranked[0]["adjusted_score"] == 1.0
    assert ranked[1]["adjusted_score"] == 0.5


@given(
    st.lists(
        st.fixed_dictionaries({"status": st.sampled_from(STATUSES), "score": st.floats(min_value=0, max_value=1)}),
        max_size=30,
    )
)
def test_rerank_returns_a_permutation_sorted_by_adjusted_score(ideas):
    ranked = rerank_by_status([dict(i) for i in ideas])
    assert len(ranked) == len(ideas)
    adjusted = [i["adjusted_score"] for i in ranked]
    assert adjusted == sorted(adjusted, reverse=True)


# ── _split_query (compound queries) ─────────────────────────────────────────
@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("do I have any fitness ideas?", ["do I have any fitness ideas"]),
        ("Hello there! Show my ideas.", ["Hello there", "Show my ideas"]),
        ("show my fitness and nutrition ideas", ["show my fitness and nutrition ideas"]),  # bare "and" kept
        ("hi", []),  # fragments shorter than 5 chars are dropped
        ("", []),
        ("   ", []),
    ],
)
def test_split_query(query, expected):
    assert _split_query(query) == expected


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("list my ideas and also count them", ["list my ideas", "count them"]),
        ("show fitness ideas but also show travel ideas", ["show fitness ideas", "show travel ideas"]),
        ("List My Ideas AND ALSO count them", ["List My Ideas", "count them"]),  # case-insensitive
    ],
)
def test_split_on_explicit_connective_drops_the_connective(query, expected):
    # Regression for BUG-004: the connective words must never become a sub-query.
    assert _split_query(query) == expected


# ── Model tiering ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("intent", ["CONVERSATIONAL", "LISTING", "COUNT"])
def test_simple_intents_use_the_fast_tier(intent):
    assert select_tier_for_intent(intent) is ModelTier.FAST


@pytest.mark.parametrize("intent", ["SEMANTIC_SEARCH", "SOMETHING_NEW"])
def test_reasoning_and_unknown_intents_use_the_standard_tier(intent):
    assert select_tier_for_intent(intent) is ModelTier.STANDARD


# ── Session sliding window ──────────────────────────────────────────────────
def test_history_window_keeps_only_the_most_recent_messages():
    history = [{"i": n} for n in range(25)]
    window = session_service.history_window(history)
    assert len(window) == session_service.MAX_MESSAGES_IN_WINDOW
    assert window[-1] == {"i": 24}


def test_short_history_is_returned_whole():
    history = [{"i": 1}, {"i": 2}]
    assert session_service.history_window(history) == history


def test_session_key_is_namespaced_by_user():
    # A guessed session_id can never reach another user's history.
    assert session_service._key("user-a", "s1") != session_service._key("user-b", "s1")
    assert "user-a" in session_service._key("user-a", "s1")

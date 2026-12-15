"""When the provider canary goes red (backend/scripts/provider_check_rules.py).

BUG-013: the provider check runs on a schedule as a canary. A canary that is
always red gets ignored, so it is red only when users are affected or about to
be: a tier with no working model, a failing first-choice model, or failing
embeddings. A failing backup is a warning. Providers parked on purpose (such as
Cerebras while it asks for payment) are reported, never counted as failures.
"""

import pytest

from scripts.provider_check_rules import EndpointResult, evaluate, is_listed, parse_parked

TIERS = ("fast", "standard")


def r(tier, position, provider, answered=True, listed=True):
    return EndpointResult(tier, position, provider, f"{provider}-model", listed=listed, answered=answered)


def healthy():
    """Today's setup: Groq first, OpenRouter second, Cerebras last, in both tiers."""
    return [
        r(tier, pos, provider)
        for tier in TIERS
        for pos, provider in enumerate(("groq", "openrouter", "cerebras"), start=1)
    ]


def replace(results, tier, provider, **changes):
    return [
        EndpointResult(**{**x.__dict__, **changes}) if (x.tier, x.provider) == (tier, provider) else x for x in results
    ]


# ── Green ──────────────────────────────────────────────────────────────────
def test_everything_working_is_green_with_no_warnings():
    verdict = evaluate(healthy(), embeddings_ok=True, parked=frozenset(), tiers=TIERS)
    assert verdict.ok
    assert verdict.failures == []
    assert verdict.warnings == []


def test_parked_provider_failing_is_reported_but_not_a_failure_or_warning():
    results = replace(healthy(), "fast", "cerebras", answered=False)
    results = replace(results, "standard", "cerebras", answered=False)
    verdict = evaluate(results, embeddings_ok=True, parked=frozenset({"cerebras"}), tiers=TIERS)
    assert verdict.ok
    assert verdict.warnings == []
    assert any("cerebras" in n and "parked" in n for n in verdict.notes)


def test_parked_provider_that_answers_again_is_pointed_out():
    verdict = evaluate(healthy(), embeddings_ok=True, parked=frozenset({"cerebras"}), tiers=TIERS)
    assert verdict.ok
    assert any("cerebras" in n and "answers again" in n for n in verdict.notes)


def test_first_choice_is_the_first_provider_that_is_not_parked():
    # Cerebras is first in the order but parked, so Groq is the real first choice.
    results = [r("fast", 1, "cerebras", answered=False), r("fast", 2, "groq"), r("fast", 3, "openrouter")]
    verdict = evaluate(results, embeddings_ok=True, parked=frozenset({"cerebras"}), tiers=("fast",))
    assert verdict.ok


# ── Warnings, not red ──────────────────────────────────────────────────────
def test_failing_backup_is_a_warning_not_a_failure():
    results = replace(healthy(), "standard", "openrouter", answered=False)
    verdict = evaluate(results, embeddings_ok=True, parked=frozenset({"cerebras"}), tiers=TIERS)
    assert verdict.ok
    assert any("standard" in w and "openrouter" in w for w in verdict.warnings)


def test_unparked_provider_at_the_back_that_fails_is_a_warning():
    results = replace(healthy(), "fast", "cerebras", answered=False)
    verdict = evaluate(results, embeddings_ok=True, parked=frozenset(), tiers=TIERS)
    assert verdict.ok
    assert any("cerebras" in w for w in verdict.warnings)


def test_model_that_answers_but_left_the_model_list_is_a_warning():
    results = replace(healthy(), "fast", "groq", listed=False)
    verdict = evaluate(results, embeddings_ok=True, parked=frozenset(), tiers=TIERS)
    assert verdict.ok
    assert any("groq" in w and "model list" in w for w in verdict.warnings)


def test_model_list_that_could_not_be_fetched_is_not_a_warning():
    # e.g. the provider rate-limited the list request (429) but the model answered.
    results = replace(healthy(), "fast", "groq", listed=None)
    verdict = evaluate(results, embeddings_ok=True, parked=frozenset(), tiers=TIERS)
    assert verdict.ok
    assert verdict.warnings == []


# ── Red ────────────────────────────────────────────────────────────────────
def test_failing_first_choice_is_red_even_when_a_backup_answers():
    results = replace(healthy(), "standard", "groq", answered=False)
    verdict = evaluate(results, embeddings_ok=True, parked=frozenset({"cerebras"}), tiers=TIERS)
    assert not verdict.ok
    assert any("standard" in f and "first choice" in f and "groq" in f for f in verdict.failures)


def test_tier_where_no_model_answers_is_red():
    results = [x for x in healthy() if x.tier == "standard"] + [
        r("fast", 1, "groq", answered=False),
        r("fast", 2, "openrouter", answered=False),
    ]
    verdict = evaluate(results, embeddings_ok=True, parked=frozenset(), tiers=TIERS)
    assert not verdict.ok
    assert any("fast" in f and "no model answered" in f for f in verdict.failures)


def test_tier_with_no_providers_at_all_is_red():
    results = [x for x in healthy() if x.tier == "standard"]
    verdict = evaluate(results, embeddings_ok=True, parked=frozenset(), tiers=TIERS)
    assert not verdict.ok
    assert any("fast" in f for f in verdict.failures)


def test_tier_where_every_provider_is_parked_is_red():
    results = [r("fast", 1, "cerebras")]
    verdict = evaluate(results, embeddings_ok=True, parked=frozenset({"cerebras"}), tiers=("fast",))
    assert not verdict.ok
    assert any("parked" in f for f in verdict.failures)


def test_failing_embeddings_are_red():
    verdict = evaluate(healthy(), embeddings_ok=False, parked=frozenset(), tiers=TIERS)
    assert not verdict.ok
    assert any("mbedding" in f for f in verdict.failures)


# ── The parked setting (PROVIDER_CHECK_PARKED) ───────────────────────────────
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", frozenset()),
        ("cerebras", frozenset({"cerebras"})),
        (" Cerebras , groq ", frozenset({"cerebras", "groq"})),
        ("gemini", frozenset({"gemini"})),
    ],
)
def test_parked_setting_accepts_known_provider_names(raw, expected):
    assert parse_parked(raw) == expected


def test_parked_setting_rejects_unknown_names():
    with pytest.raises(ValueError, match="openai"):
        parse_parked("cerebras,openai")


# ── "In model list" for providers whose list adds a prefix ────────────────────
@pytest.mark.parametrize(
    ("model", "ids", "expected"),
    [
        ("openai/gpt-oss-20b", {"openai/gpt-oss-20b"}, True),
        ("gemini-flash-latest", {"models/gemini-flash-latest"}, True),  # Gemini lists "models/<id>"
        ("gemini-flash-latest", {"models/gemini-pro-latest"}, False),
    ],
)
def test_model_is_found_in_the_list_with_or_without_the_models_prefix(model, ids, expected):
    assert is_listed(model, ids) is expected

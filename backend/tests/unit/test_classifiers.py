"""Intent + route classifiers: output parsing and graceful degradation.

The LLM is faked; what is under test is OUR handling of what comes back,
including the exact production failure seen in Sentry (all providers failing ->
"route classifier failed; defaulting to AGENT_READ").
"""

import pytest

from app.services.intent_classifier import (
    ChatRoute,
    QueryIntent,
    classify_chat_route,
    classify_intent,
)
from tests.fakes import make_empty_response, make_response, not_found_error, rate_limit_error, server_error

ALL_FAST = ("groq", "cerebras", "openrouter")


def _fail_all(fake_llm, error_factory):
    for provider in ALL_FAST:
        fake_llm.script(provider, error_factory())


# ── classify_intent ─────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("model_output", "expected"),
    [
        ("LISTING", QueryIntent.LISTING),
        ("count", QueryIntent.COUNT),  # case-insensitive
        ("Label: CONVERSATIONAL.", QueryIntent.CONVERSATIONAL),  # wrapped in commentary
        ("<think>maybe COUNT</think>LISTING", QueryIntent.LISTING),  # reasoning block stripped
        ("OUT_OF_SCOPE", QueryIntent.OUT_OF_SCOPE),
        ("no idea what this is", QueryIntent.SEMANTIC_SEARCH),  # unrecognised -> safe default
        ("", QueryIntent.SEMANTIC_SEARCH),
        (None, QueryIntent.SEMANTIC_SEARCH),
    ],
)
async def test_intent_output_is_parsed_or_safely_defaulted(fake_llm, model_output, expected):
    fake_llm.script("groq", make_response(model_output))
    assert await classify_intent("what are my ideas?") == expected


async def test_intent_falls_back_to_semantic_search_when_rate_limited(fake_llm):
    _fail_all(fake_llm, rate_limit_error)
    assert await classify_intent("anything") == QueryIntent.SEMANTIC_SEARCH


@pytest.mark.parametrize("error_factory", [not_found_error, server_error], ids=["404", "5xx"])
async def test_intent_falls_back_when_every_provider_errors(fake_llm, error_factory):
    _fail_all(fake_llm, error_factory)
    assert await classify_intent("anything") == QueryIntent.SEMANTIC_SEARCH


async def test_intent_query_is_truncated_before_reaching_the_model(fake_llm):
    fake_llm.script("groq", make_response("LISTING"))
    await classify_intent("  " + "x" * 500 + "  ")
    user_message = fake_llm.calls[0]["kwargs"]["messages"][-1]["content"]
    assert len(user_message) == 200


# ── classify_chat_route ─────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "query",
    [
        "improve my first idea",
        "please rewrite the description of my fitness idea",
        "create a new idea about a budgeting app",
        "add a task to my meal-prep idea",
        "make it clearer",
        "update the title of my idea",
    ],
)
async def test_unambiguous_write_commands_skip_the_llm(fake_llm, query):
    assert await classify_chat_route(query) == ChatRoute.AGENT_WRITE
    assert fake_llm.calls == []  # zero tokens spent


@pytest.mark.parametrize(
    "query",
    [
        "ideas about improving sleep",
        "what are my ideas?",
        "how many ideas do I have?",
        "do I have any ideas about editing videos?",
    ],
)
async def test_read_phrasings_are_sent_to_the_llm(fake_llm, query):
    fake_llm.script("groq", make_response("AGENT_READ"))
    assert await classify_chat_route(query) == ChatRoute.AGENT_READ
    assert len(fake_llm.calls) == 1


async def test_route_can_be_classified_as_write_by_the_llm(fake_llm):
    fake_llm.script("groq", make_response("AGENT_WRITE"))
    assert await classify_chat_route("could the fitness one be punchier?") == ChatRoute.AGENT_WRITE


async def test_unrecognised_route_output_defaults_to_read(fake_llm):
    fake_llm.script("groq", make_response("DELETE_EVERYTHING"))
    assert await classify_chat_route("hmm") == ChatRoute.AGENT_READ


async def test_route_defaults_to_read_when_every_provider_returns_404(fake_llm):
    # Mirrors the production Sentry issue (retired :free model on every provider).
    _fail_all(fake_llm, not_found_error)
    assert await classify_chat_route("what are my ideas?") == ChatRoute.AGENT_READ


async def test_route_defaults_to_read_when_rate_limited(fake_llm):
    _fail_all(fake_llm, rate_limit_error)
    assert await classify_chat_route("what are my ideas?") == ChatRoute.AGENT_READ


async def test_route_defaults_to_read_when_every_response_is_empty(fake_llm):
    for provider in ALL_FAST:
        fake_llm.script(provider, make_empty_response())
    assert await classify_chat_route("what are my ideas?") == ChatRoute.AGENT_READ

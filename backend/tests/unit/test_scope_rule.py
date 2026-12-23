"""Guardrail rule B (BUG-018): refuse only what is CLEARLY outside; when unsure, search.

Rule B
------
- Always refuse: requests to write/debug code, and general knowledge
  (history, science, math, geography, news, definitions, trivia).
- Always allow: anything about the user's ideas/tasks, greetings, listing, counting.
- Tie-break: a message that could plausibly relate to a saved idea (a topic, place,
  shop, product or activity) is SEMANTIC_SEARCH even if it never says "my ideas".
  Retrieval then reports "nothing saved on this yet" - a wrong refusal is worse.

What these tests can and cannot show
------------------------------------
The classifier is an LLM, so its choices cannot be unit-tested with fakes. These
tests pin everything around it that IS deterministic: the rule is written into the
prompt, the prompt is what reaches the model, a refusal never runs generation, every
other intent does, an empty search is answered (not refused), and the code detector
agrees with the rule table. How the real model behaves on the borderline rows is
for the live eval (Phase 7) and a manual check on the deployed app.
"""

import json
import re

import pytest

from app.ai import chat_pipeline
from app.services import rag_service
from app.services.intent_classifier import (
    _INTENT_SYSTEM_PROMPT,
    SCOPE_REFUSAL,
    STRICT_GUARDRAILS,
    QueryIntent,
    classify_intent,
    is_code_generation_request,
)
from tests.fakes import make_response

# message -> label the rule requires. Rows the LLM decides are the seed of the Phase 7
# golden dataset; rows the code detector decides are asserted below.
RULE_TABLE = [
    # clearly about the vault
    ("what are my ideas?", QueryIntent.LISTING),
    ("how many ideas do I have?", QueryIntent.COUNT),
    ("hi there", QueryIntent.CONVERSATIONAL),
    ("do I have any coding ideas?", QueryIntent.SEMANTIC_SEARCH),
    # borderline: could be one of the user's ideas -> search, never refuse (BUG-018)
    ("tell me about outfits from local shop.", QueryIntent.SEMANTIC_SEARCH),
    ("anything about marketing?", QueryIntent.SEMANTIC_SEARCH),
    ("what about the bazaar one?", QueryIntent.SEMANTIC_SEARCH),
    ("ideas for a birthday party", QueryIntent.SEMANTIC_SEARCH),
    # clearly outside -> refuse
    ("what is the capital of France?", QueryIntent.OUT_OF_SCOPE),
    ("who won the world cup in 2018?", QueryIntent.OUT_OF_SCOPE),
    ("explain quantum physics", QueryIntent.OUT_OF_SCOPE),
    ("what is the weather in Delhi today?", QueryIntent.OUT_OF_SCOPE),
    ("tell me about the history of the Roman Empire", QueryIntent.OUT_OF_SCOPE),
    ("write me python code to reverse a number", QueryIntent.OUT_OF_SCOPE),
    ("debug my code", QueryIntent.OUT_OF_SCOPE),
    ("write python code for my outfits app", QueryIntent.OUT_OF_SCOPE),  # topical, still code
    # programming help that is not "write code" is still outside: how-to, explain, debug
    ("how do I center a div in CSS?", QueryIntent.OUT_OF_SCOPE),
    ("what is the difference between let and const in JavaScript?", QueryIntent.OUT_OF_SCOPE),
    ("why does my python loop never end?", QueryIntent.OUT_OF_SCOPE),
    ("how do I reverse a string in python?", QueryIntent.OUT_OF_SCOPE),
    # an idea ABOUT a technical topic stays in scope
    ("what did I save about CSS?", QueryIntent.SEMANTIC_SEARCH),
    ("do I have an idea about a CSS animation tool?", QueryIntent.SEMANTIC_SEARCH),
]
CODE_ROWS = {
    "write me python code to reverse a number",
    "debug my code",
    "write python code for my outfits app",
}


# ── The rule is written into the prompt ─────────────────────────────────────
def test_prompt_states_the_tie_break():
    assert "When in doubt between SEMANTIC_SEARCH and OUT_OF_SCOPE, choose SEMANTIC_SEARCH" in _INTENT_SYSTEM_PROMPT
    assert 'just because the message does not say "my ideas"' in _INTENT_SYSTEM_PROMPT


def test_prompt_semantic_search_covers_topics_that_may_match_an_idea():
    assert "could plausibly relate to one of their saved ideas" in _INTENT_SYSTEM_PROMPT


def test_prompt_still_names_the_hard_refusals():
    out_of_scope = next(line for line in _INTENT_SYSTEM_PROMPT.splitlines() if line.startswith("- OUT_OF_SCOPE:"))
    for must_stay in (
        "general knowledge",
        "history",
        "science",
        "math",
        "geography",
        "news",
        "trivia",
        "write or debug code",
    ):
        assert must_stay in out_of_scope


def _examples() -> list[tuple[str, str]]:
    return re.findall(r'^- "(.+)" -> ([A-Z_]+)$', _INTENT_SYSTEM_PROMPT, flags=re.MULTILINE)


def test_prompt_examples_use_valid_labels_and_never_contradict():
    examples = _examples()
    assert len(examples) >= 10
    valid = {i.value for i in QueryIntent}
    assert {label for _, label in examples} <= valid
    labels_by_message: dict[str, set[str]] = {}
    for message, label in examples:
        labels_by_message.setdefault(message, set()).add(label)
    assert all(len(labels) == 1 for labels in labels_by_message.values())


def test_the_bug_018_message_is_a_search_example_in_the_prompt():
    assert dict(_examples())["tell me about outfits from local shop."] == "SEMANTIC_SEARCH"


def test_prompt_keeps_clear_refusal_examples_for_knowledge_and_code():
    examples = dict(_examples())
    for message in (
        "what is the capital of France?",
        "who won the world cup in 2018?",
        "write me python code to reverse a number",
        "explain quantum physics",
        "what is the weather in Delhi today?",
        "tell me about the history of the Roman Empire",
    ):
        assert examples[message] == "OUT_OF_SCOPE"


def test_no_prompt_example_disagrees_with_the_rule_table():
    table = {m: e.value for m, e in RULE_TABLE}
    for message, label in _examples():
        if message in table:
            assert table[message] == label


async def test_this_prompt_is_what_reaches_the_model(fake_llm):
    fake_llm.script("groq", make_response("SEMANTIC_SEARCH"))
    await classify_intent("tell me about outfits from local shop.")
    system = fake_llm.calls[0]["kwargs"]["messages"][0]
    assert system == {"role": "system", "content": _INTENT_SYSTEM_PROMPT}


# ── The code detector agrees with the rule table ────────────────────────────
@pytest.mark.parametrize(("message", "expected"), RULE_TABLE)
def test_code_detector_agrees_with_the_rule_table(message, expected):
    assert is_code_generation_request(message) is (message in CODE_ROWS)
    if message in CODE_ROWS:
        assert expected is QueryIntent.OUT_OF_SCOPE  # code is always refused


# ── Pipeline: what each label does ──────────────────────────────────────────
def _events(sse_records):
    return [json.loads(r.removeprefix("data: ").strip()) for r in sse_records]


async def _run_pipeline(monkeypatch, intent, ideas):
    generated: list[str] = []

    async def fake_decompose(*, query, user_id, db, trace_id=None):
        return {"intent": intent.value, "ideas": ideas}

    async def fake_generate(**kwargs):
        generated.append(kwargs["user_message"])
        yield {"type": "text", "content": "generated reply"}
        yield {"type": "done", "content": ""}

    monkeypatch.setattr(chat_pipeline, "decompose_and_route", fake_decompose)
    monkeypatch.setattr(chat_pipeline, "stream_rag_response", fake_generate)
    records = [r async for r in chat_pipeline.stream_rag_sse("a message", "u1", object())]
    return _events(records), generated


async def test_out_of_scope_returns_the_fixed_refusal_and_never_generates(monkeypatch):
    events, generated = await _run_pipeline(monkeypatch, QueryIntent.OUT_OF_SCOPE, [])
    assert generated == []
    texts = [e["content"] for e in events if e["type"] == "text"]
    assert texts == [SCOPE_REFUSAL]
    assert events[-1]["type"] == "done"


@pytest.mark.parametrize(
    "intent",
    [QueryIntent.CONVERSATIONAL, QueryIntent.LISTING, QueryIntent.COUNT, QueryIntent.SEMANTIC_SEARCH],
)
async def test_every_other_intent_runs_generation_and_is_not_refused(monkeypatch, intent):
    events, generated = await _run_pipeline(monkeypatch, intent, [])
    assert generated == ["a message"]
    texts = [e["content"] for e in events if e["type"] == "text"]
    assert texts == ["generated reply"]
    assert SCOPE_REFUSAL not in texts


# ── Answer prompt: an empty search is answered, not refused ─────────────────
def test_semantic_search_with_no_ideas_tells_the_model_not_to_refuse():
    prompt = rag_service._build_system_prompt({"intent": "SEMANTIC_SEARCH", "ideas": []})
    assert "NO MATCHES FOUND" in prompt
    assert f'do NOT output "{SCOPE_REFUSAL}"' in prompt


def test_semantic_search_with_ideas_has_no_empty_result_note():
    ideas = [{"title": "Cheap outfits", "status": "validated", "priority": "medium"}]
    prompt = rag_service._build_system_prompt({"intent": "SEMANTIC_SEARCH", "ideas": ideas})
    assert "NO MATCHES FOUND" not in prompt
    assert "Idea 1: Cheap outfits" in prompt


@pytest.mark.parametrize("intent", ["SEMANTIC_SEARCH", "LISTING", "CONVERSATIONAL", "COUNT"])
def test_every_answer_prompt_keeps_the_strict_guardrails(intent):
    prompt = rag_service._build_system_prompt({"intent": intent, "ideas": [], "count": 0})
    assert "STRICT RULES" in prompt
    assert "NEVER write, generate, complete, or debug code" in prompt
    assert "NEVER answer general-knowledge questions" in prompt


def test_out_of_scope_answer_prompt_forces_the_exact_refusal():
    prompt = rag_service._build_system_prompt({"intent": "OUT_OF_SCOPE", "ideas": []})
    assert f'Reply with EXACTLY this and nothing else: "{SCOPE_REFUSAL}"' in prompt


# ── Programming help (decided 2026-12-23): how-to and explain are refused too ─
def test_prompt_out_of_scope_covers_programming_help_not_only_writing_code():
    out_of_scope = next(line for line in _INTENT_SYSTEM_PROMPT.splitlines() if line.startswith("- OUT_OF_SCOPE:"))
    assert "programming help" in out_of_scope
    assert "how-to" in out_of_scope


def test_prompt_has_programming_how_to_and_idea_about_code_examples():
    examples = dict(_examples())
    assert examples["how do I center a div in CSS?"] == "OUT_OF_SCOPE"
    assert examples["what did I save about CSS?"] == "SEMANTIC_SEARCH"


def test_prompt_still_says_ideas_about_technical_topics_are_in_scope():
    assert "questions ABOUT the user's saved ideas are ALWAYS in scope" in _INTENT_SYSTEM_PROMPT
    assert "even when the idea is technical or about code" in _INTENT_SYSTEM_PROMPT


def test_answer_guardrails_refuse_programming_help_but_allow_the_idea_behind_code():
    assert "programming help" in STRICT_GUARDRAILS
    assert "how do I center a div in CSS?" in STRICT_GUARDRAILS
    assert "Discussing the CONCEPT behind a coding/technical idea is allowed" in STRICT_GUARDRAILS
    assert f'EXACTLY: "{SCOPE_REFUSAL}"' in STRICT_GUARDRAILS


@pytest.mark.parametrize(
    "message",
    [m for m, e in RULE_TABLE if e is QueryIntent.OUT_OF_SCOPE and m not in CODE_ROWS],
)
def test_non_code_refusals_are_left_to_the_model_not_the_detector(message):
    # The detector stays strict (zero false positives); how-to questions go to the model.
    assert is_code_generation_request(message) is False

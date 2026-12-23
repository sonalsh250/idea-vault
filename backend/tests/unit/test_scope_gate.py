"""BUG-021 and BUG-020: who decides "out of scope", and what happens on weak matches.

BUG-021: the query rewriter phrases every message as a question about the vault
("what is the capital of France?" became "Do I have any ideas about France?"), and the
classifier only saw that rewritten text, so the hard guardrail never fired. Fix: when
the rewrite changed the message, the ORIGINAL message is classified first (the scope
gate). The rewrite is used only for search.

BUG-020: search always returns its nearest ideas, even unrelated ones, so the "NO
MATCHES FOUND, do not refuse" note never applied and the answer model refused in-scope
questions. Fix: the answer prompt says the scope was already checked and what to say
when the ideas do not match.

As elsewhere, the LLM calls are replaced; these tests pin the deterministic wiring.
"""

import json

import pytest

from app.ai import chat_pipeline
from app.services import intent_classifier, rag_service
from app.services.intent_classifier import SCOPE_REFUSAL, STRICT_GUARDRAILS, QueryIntent
from tests.fakes import make_response

HISTORY = [{"role": "user", "content": "tell me about outfits"}, {"role": "assistant", "content": "ok"}]
ORIGINAL = "what is the capital of France?"
REWRITTEN = "Do I have any ideas about France?"


def _events(records):
    return [json.loads(r.removeprefix("data: ").strip()) for r in records]


class Harness:
    """Replaces every LLM-backed step of the pipeline and records what was called."""

    def __init__(self, monkeypatch, *, gate_label, rewritten=REWRITTEN, search_intent="SEMANTIC_SEARCH"):
        self.gate_calls: list[tuple] = []
        self.decomposed: list[str] = []
        self.generated: list[str] = []
        self.saved: list[tuple] = []

        async def fake_rewrite(history, message, *, trace_id=None):
            return rewritten if rewritten is not None else message

        async def fake_classify(query, *, trace_id=None, generation_name="intent-classify"):
            self.gate_calls.append((query, trace_id, generation_name))
            return gate_label

        async def fake_decompose(*, query, user_id, db, trace_id=None):
            self.decomposed.append(query)
            return {"intent": search_intent, "ideas": []}

        async def fake_generate(**kwargs):
            self.generated.append(kwargs["user_message"])
            yield {"type": "text", "content": "generated reply"}
            yield {"type": "done", "content": ""}

        async def fake_save(redis, user_id, session_id, message, reply, **kw):
            self.saved.append((message, reply))

        monkeypatch.setattr(chat_pipeline, "new_trace_id", lambda: "t-1")
        monkeypatch.setattr(chat_pipeline, "rewrite_query", fake_rewrite)
        monkeypatch.setattr(chat_pipeline, "classify_intent", fake_classify)
        monkeypatch.setattr(chat_pipeline, "decompose_and_route", fake_decompose)
        monkeypatch.setattr(chat_pipeline, "stream_rag_response", fake_generate)
        monkeypatch.setattr(chat_pipeline, "save_exchange", fake_save)

    async def run(self, message=ORIGINAL, *, history=HISTORY):
        records = [
            r
            async for r in chat_pipeline.stream_rag_sse(
                message, "u1", object(), history=history, redis=object(), session_id="s1"
            )
        ]
        return _events(records)


def _texts(events):
    return [e["content"] for e in events if e["type"] == "text"]


# ── BUG-021: the scope gate classifies the original message ─────────────────
async def test_off_topic_message_is_refused_even_when_the_rewrite_looks_like_a_vault_question(monkeypatch):
    h = Harness(monkeypatch, gate_label=QueryIntent.OUT_OF_SCOPE)
    events = await h.run()
    assert _texts(events) == [SCOPE_REFUSAL]
    assert events[-1]["type"] == "done"
    assert h.decomposed == []  # no search spent
    assert h.generated == []  # no answer call spent
    assert h.saved == [(ORIGINAL, SCOPE_REFUSAL)]  # the exchange is still remembered


async def test_gate_classifies_the_original_message_under_the_same_trace(monkeypatch):
    h = Harness(monkeypatch, gate_label=QueryIntent.OUT_OF_SCOPE)
    await h.run()
    assert h.gate_calls == [(ORIGINAL, "t-1", "scope-gate")]


@pytest.mark.parametrize(
    "label",
    [QueryIntent.SEMANTIC_SEARCH, QueryIntent.LISTING, QueryIntent.COUNT, QueryIntent.CONVERSATIONAL],
)
async def test_in_scope_original_goes_on_to_search_with_the_rewrite(monkeypatch, label):
    h = Harness(monkeypatch, gate_label=label)
    events = await h.run()
    assert h.decomposed == [REWRITTEN]  # the rewrite is still what search uses
    assert h.generated == [ORIGINAL]  # the answer model still sees the original message
    assert _texts(events) == ["generated reply"]


async def test_no_history_means_no_gate_call(monkeypatch):
    h = Harness(monkeypatch, gate_label=QueryIntent.OUT_OF_SCOPE, rewritten=None)
    await h.run(history=[])
    assert h.gate_calls == []  # the decomposer classifies this same text anyway
    assert h.decomposed == [ORIGINAL]


async def test_unchanged_rewrite_means_no_gate_call(monkeypatch):
    h = Harness(monkeypatch, gate_label=QueryIntent.OUT_OF_SCOPE, rewritten=None)
    await h.run()
    assert h.gate_calls == []
    assert h.decomposed == [ORIGINAL]


async def test_a_refusal_from_the_search_step_still_refuses(monkeypatch):
    h = Harness(monkeypatch, gate_label=QueryIntent.SEMANTIC_SEARCH, search_intent="OUT_OF_SCOPE")
    events = await h.run()
    assert _texts(events) == [SCOPE_REFUSAL]
    assert h.generated == []


async def test_classify_intent_names_its_step_and_defaults_to_intent_classify(monkeypatch):
    calls: list[dict] = []

    async def fake(messages, **kwargs):
        calls.append(kwargs)
        return make_response("SEMANTIC_SEARCH")

    monkeypatch.setattr(intent_classifier, "create_chat_completion", fake)
    await intent_classifier.classify_intent("anything about marketing?")
    await intent_classifier.classify_intent("anything about marketing?", generation_name="scope-gate")
    assert [c["generation_name"] for c in calls] == ["intent-classify", "scope-gate"]


# ── BUG-020: weak matches are answered, not refused ─────────────────────────
IDEAS = [{"title": "Cheap outfits", "status": "validated", "priority": "medium"}]


def _prompt(intent, ideas):
    return rag_service._build_system_prompt({"intent": intent, "ideas": ideas, "count": len(ideas)})


def test_search_with_ideas_tells_the_model_the_scope_was_already_checked():
    prompt = _prompt("SEMANTIC_SEARCH", IDEAS)
    assert "SCOPE ALREADY CHECKED" in prompt
    assert "closest search matches" in prompt
    assert f'do NOT output "{SCOPE_REFUSAL}"' in prompt


def test_weak_match_note_still_forbids_answering_from_own_knowledge():
    prompt = _prompt("SEMANTIC_SEARCH", IDEAS)
    assert "Do NOT answer the question from your own knowledge" in prompt


def test_empty_search_keeps_only_the_no_matches_note():
    prompt = _prompt("SEMANTIC_SEARCH", [])
    assert "NO MATCHES FOUND" in prompt
    assert "SCOPE ALREADY CHECKED" not in prompt


@pytest.mark.parametrize("intent", ["LISTING", "CONVERSATIONAL", "COUNT", "OUT_OF_SCOPE"])
def test_other_intents_do_not_get_the_weak_match_note(intent):
    assert "SCOPE ALREADY CHECKED" not in _prompt(intent, IDEAS)


def test_the_hard_rules_are_unchanged_by_the_note():
    prompt = _prompt("SEMANTIC_SEARCH", IDEAS)
    assert STRICT_GUARDRAILS in prompt
    assert "NEVER write, generate, complete, or debug code" in prompt
    assert "NEVER answer general-knowledge questions" in prompt
    assert f'EXACTLY: "{SCOPE_REFUSAL}"' in prompt


def test_the_out_of_scope_prompt_still_forces_the_exact_refusal():
    prompt = _prompt("OUT_OF_SCOPE", [])
    assert f'Reply with EXACTLY this and nothing else: "{SCOPE_REFUSAL}"' in prompt

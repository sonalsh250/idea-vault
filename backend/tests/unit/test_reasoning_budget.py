"""BUG-017: the rewriter and summarizer must leave the model room to answer.

The FAST model is a reasoning model (gpt-oss): its thinking counts against
max_tokens. With a 60-token cap and default reasoning effort it used 58 tokens
thinking and returned an empty answer. These tests pin the fix: low reasoning
effort, a roomy budget, and a visible (logged + reported) fallback when the
answer is still empty. The LLM call itself is replaced.
"""

import logging

from app.ai import history_summarizer, query_rewriter
from tests.fakes import make_response

HISTORY = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]


def _capture(monkeypatch, module, reply):
    calls: list[dict] = []

    async def fake(messages, **kwargs):
        calls.append(kwargs)
        return make_response(reply)

    monkeypatch.setattr(module, "create_chat_completion", fake)
    return calls


def _capture_sentry(monkeypatch, module):
    reported: list[str] = []
    monkeypatch.setattr(module.sentry_sdk, "capture_message", lambda msg, *a, **k: reported.append(msg))
    return reported


async def test_rewriter_asks_for_low_reasoning_and_a_roomy_budget(monkeypatch):
    calls = _capture(monkeypatch, query_rewriter, "weight loss ideas")
    await query_rewriter.rewrite_query(HISTORY, "which relate to it?")
    assert calls[0]["reasoning_effort"] == "low"
    assert calls[0]["max_tokens"] >= 256


async def test_summarizer_asks_for_low_reasoning_and_a_roomy_budget(monkeypatch):
    calls = _capture(monkeypatch, history_summarizer, "They discussed clothing ideas.")
    await history_summarizer.summarize_history(None, HISTORY)
    assert calls[0]["reasoning_effort"] == "low"
    assert calls[0]["max_tokens"] >= 256


async def test_empty_rewrite_falls_back_but_is_logged_and_reported(monkeypatch, caplog):
    _capture(monkeypatch, query_rewriter, "")
    reported = _capture_sentry(monkeypatch, query_rewriter)
    with caplog.at_level(logging.WARNING, logger="app.chat"):
        result = await query_rewriter.rewrite_query(HISTORY, "what about it?")
    assert result == "what about it?"  # still falls back to the original message
    assert any("empty" in r.getMessage() for r in caplog.records)
    assert len(reported) == 1


async def test_empty_summary_is_logged_and_reported(monkeypatch, caplog):
    _capture(monkeypatch, history_summarizer, "")
    reported = _capture_sentry(monkeypatch, history_summarizer)
    with caplog.at_level(logging.WARNING):
        result = await history_summarizer.summarize_history(None, HISTORY)
    assert result is None
    assert any("empty" in r.getMessage() for r in caplog.records)
    assert len(reported) == 1


async def test_a_normal_rewrite_is_not_reported(monkeypatch):
    _capture(monkeypatch, query_rewriter, "weight loss ideas")
    reported = _capture_sentry(monkeypatch, query_rewriter)
    assert await query_rewriter.rewrite_query(HISTORY, "which relate to it?") == "weight loss ideas"
    assert reported == []

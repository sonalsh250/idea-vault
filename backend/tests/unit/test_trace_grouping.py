"""One Langfuse trace per chat message.

Every LLM step of one message (rewrite, intent classify, answer) must carry the
message's single trace_id, so a bad answer can be followed through its steps.
The LLM call itself is replaced; what is under test is that the id is passed on.
"""

from types import SimpleNamespace

from app.ai import chat_pipeline, query_decomposer, query_rewriter
from app.services import intent_classifier
from tests.fakes import make_response


def _capture(monkeypatch, module, reply):
    """Replace create_chat_completion in *module*; return the list of call kwargs."""
    calls: list[dict] = []

    async def fake(messages, **kwargs):
        calls.append(kwargs)
        return make_response(reply)

    monkeypatch.setattr(module, "create_chat_completion", fake)
    return calls


async def test_rewriter_passes_trace_id_and_step_name(monkeypatch):
    calls = _capture(monkeypatch, query_rewriter, "ideas about weight loss")
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    await query_rewriter.rewrite_query(history, "which relate to it?", trace_id="t-1")
    assert calls[0]["trace_id"] == "t-1"
    assert calls[0]["generation_name"] == "query-rewrite"


async def test_intent_classifier_passes_trace_id_and_step_name(monkeypatch):
    calls = _capture(monkeypatch, intent_classifier, "LISTING")
    await intent_classifier.classify_intent("list my ideas", trace_id="t-1")
    assert calls[0]["trace_id"] == "t-1"
    assert calls[0]["generation_name"] == "intent-classify"


async def test_trace_id_is_optional(monkeypatch):
    calls = _capture(monkeypatch, intent_classifier, "LISTING")
    await intent_classifier.classify_intent("list my ideas")
    assert calls[0]["trace_id"] is None


async def test_decomposer_passes_trace_id_to_every_classification(monkeypatch):
    seen: list[str | None] = []

    async def fake_classify(query, *, trace_id=None):
        seen.append(trace_id)
        return intent_classifier.QueryIntent.LISTING

    async def fake_route(query, intent, user_id, db):
        return {"intent": intent.value, "ideas": []}

    monkeypatch.setattr(query_decomposer, "classify_intent", fake_classify)
    monkeypatch.setattr(query_decomposer, "route_query", fake_route)
    monkeypatch.setattr(query_decomposer, "_split_query", lambda q: ["a", "b"])
    await query_decomposer.decompose_and_route("a and b", "u1", None, trace_id="t-1")
    assert seen == ["t-1", "t-1"]


async def test_pipeline_gives_the_same_trace_id_to_rewrite_and_classify(monkeypatch):
    seen: dict = {}

    async def fake_rewrite(history, message, *, trace_id=None):
        seen["rewrite"] = trace_id
        return message

    async def fake_decompose(*, query, user_id, db, trace_id=None):
        seen["decompose"] = trace_id
        return {"intent": "OUT_OF_SCOPE"}  # ends the pipeline early, no answer call

    monkeypatch.setattr(chat_pipeline, "new_trace_id", lambda: "t-1")
    monkeypatch.setattr(chat_pipeline, "rewrite_query", fake_rewrite)
    monkeypatch.setattr(chat_pipeline, "decompose_and_route", fake_decompose)

    history = [{"role": "user", "content": "hi"}]
    async for _ in chat_pipeline.stream_rag_sse("and that?", "u1", SimpleNamespace(), history=history):
        pass
    assert seen == {"rewrite": "t-1", "decompose": "t-1"}

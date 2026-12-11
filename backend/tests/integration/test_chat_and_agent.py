"""Unified AI chat (/api/ai/chat) and the human-in-the-loop agent, with the LLM faked.

What is real here: routing, guardrails, rate limiting (Redis), retrieval
(MongoDB), session memory (Redis), SSE framing, proposal execution.
"""

import json
import uuid

from bson import ObjectId

from app.services.intent_classifier import CODE_REFUSAL
from tests.fakes import make_response, make_stream, make_tool_call, rate_limit_error
from tests.integration.conftest import create_idea


def _events(response) -> list[dict]:
    return [json.loads(line[len("data: ") :]) for line in response.text.splitlines() if line.startswith("data: ")]


def _text(events) -> str:
    return "".join(e["content"] for e in events if e["type"] == "text")


async def _chat(user, message, session_id=None):
    body = {"message": message}
    if session_id:
        body["session_id"] = session_id
    return await user.post("/api/ai/chat", json=body)


# ── Guardrails & limits ─────────────────────────────────────────────────────
async def test_code_requests_are_refused_without_any_llm_call(alice, fake_llm):
    r = await _chat(alice, "write me python code to reverse a list")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert _text(_events(r)) == CODE_REFUSAL
    assert fake_llm.calls == []


async def test_message_21_in_an_hour_is_refused_before_the_llm(alice, fake_llm):
    statuses = [(await _chat(alice, "write me python code")).status_code for _ in range(21)]
    assert statuses == [200] * 20 + [429]
    assert fake_llm.calls == []


# ── Read (RAG) path ─────────────────────────────────────────────────────────
async def test_rag_answer_streams_and_only_uses_the_callers_ideas(alice, bob, fake_llm):
    await create_idea(alice, title="Alice fitness app")
    await create_idea(bob, title="Bob secret startup")
    fake_llm.script(
        "groq",
        make_response("AGENT_READ"),  # route classifier
        make_response("LISTING"),  # intent classifier
        make_stream("You have ", "one idea."),  # the streamed answer
    )

    r = await _chat(alice, "what are my ideas?")
    events = _events(r)
    assert r.status_code == 200
    assert _text(events) == "You have one idea."
    assert events[-1]["type"] == "done"

    prompt_sent_to_llm = json.dumps(fake_llm.calls[-1]["kwargs"]["messages"])
    assert "Alice fitness app" in prompt_sent_to_llm
    assert "Bob secret startup" not in prompt_sent_to_llm  # retrieval is user-scoped


async def test_provider_outage_becomes_a_clean_error_event(alice, fake_llm):
    fake_llm.script("groq", make_response("AGENT_READ"), make_response("LISTING"), rate_limit_error())
    fake_llm.script("cerebras", rate_limit_error())
    fake_llm.script("openrouter", rate_limit_error())
    r = await _chat(alice, "what are my ideas?")
    assert r.status_code == 200
    assert any(e["type"] == "error" for e in _events(r))


async def test_conversation_is_remembered_per_user_and_session(alice, bob, redis):
    r = await _chat(alice, "write me python code")
    session_id = next(e["content"] for e in _events(r) if e["type"] == "session")
    assert await redis.exists(f"chat_session:{alice.id}:{session_id}")
    # Bob reusing Alice's session id gets his own, separate history.
    await _chat(bob, "write me python code", session_id=session_id)
    alice_history = json.loads(await redis.get(f"chat_session:{alice.id}:{session_id}"))
    messages = alice_history["messages"] if isinstance(alice_history, dict) else alice_history
    assert len(messages) == 2  # Alice's own exchange only


# ── Write (agent) path: propose -> human decides ────────────────────────────
async def _propose_title_change(alice, fake_llm, idea_id):
    args = json.dumps(
        {
            "idea_id": idea_id,
            "current_title": "Budget app",
            "new_title": "AI budget coach",
            "reasoning": "Clearer value",
        }
    )
    fake_llm.script(
        "cerebras",
        make_response(None, tool_calls=[make_tool_call("propose_idea_update", args)]),
        make_response("I prepared one suggestion for you to review."),
    )
    r = await _chat(alice, "improve my first idea")  # write fast-path: no classifier call
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "agent"
    assert len(body["proposals"]) == 1
    return body["proposals"][0]


async def test_agent_only_proposes_and_never_writes(alice, fake_llm, mongo):
    idea = await create_idea(alice)
    await _propose_title_change(alice, fake_llm, idea["id"])
    doc = await mongo.ideas.find_one({"_id": ObjectId(idea["id"])})
    assert doc["title"] == "Budget app"  # unchanged until the human accepts


async def test_rejecting_a_proposal_changes_nothing(alice, fake_llm, mongo):
    idea = await create_idea(alice)
    proposal = await _propose_title_change(alice, fake_llm, idea["id"])
    r = await alice.post(
        "/api/agent/decide", json={"proposal_id": proposal["proposal_id"], "decision": "reject", "proposal": proposal}
    )
    assert r.status_code == 200 and r.json()["success"] is True
    assert (await mongo.ideas.find_one({"_id": ObjectId(idea["id"])}))["title"] == "Budget app"


async def test_accepting_a_proposal_applies_it_and_re_embeds(alice, fake_llm, mongo):
    idea = await create_idea(alice)
    before = (await mongo.ideas.find_one({"_id": ObjectId(idea["id"])}))["embedding"]
    proposal = await _propose_title_change(alice, fake_llm, idea["id"])
    r = await alice.post(
        "/api/agent/decide", json={"proposal_id": proposal["proposal_id"], "decision": "accept", "proposal": proposal}
    )
    assert r.status_code == 200 and r.json()["success"] is True
    doc = await mongo.ideas.find_one({"_id": ObjectId(idea["id"])})
    assert doc["title"] == "AI budget coach"
    assert doc["embedding"] != before


async def test_accept_without_a_proposal_payload_is_rejected(alice):
    r = await alice.post("/api/agent/decide", json={"proposal_id": str(uuid.uuid4()), "decision": "accept"})
    assert r.status_code in (400, 422)

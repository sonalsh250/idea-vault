"""Agent proposal building and provider-agnostic tool-call parsing.

Different free models return tool calls in different shapes (structured
`tool_calls`, or inline `<function(...)>` text). The agent must turn both into
typed, pending proposals and never leak raw markup into the chat.
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.agent import IdeaCreationProposal, IdeaUpdateProposal, ProposalStatus, TaskCreationProposal
from app.services.agentic_ai import agent_service as agent
from tests.fakes import make_tool_call

UPDATE_ARGS = {
    "idea_id": "65f0c0ffee0000000000abcd",
    "current_title": "Fitness app",
    "new_title": "AI fitness coach",
    "reasoning": "Clearer value proposition",
}


# ── _build_proposal ─────────────────────────────────────────────────────────
def test_update_proposal_is_typed_and_pending():
    proposal = agent._build_proposal("propose_idea_update", UPDATE_ARGS)
    assert isinstance(proposal, IdeaUpdateProposal)
    assert proposal.status is ProposalStatus.pending
    assert proposal.new_title == "AI fitness coach"


def test_creation_proposal_applies_safe_defaults():
    proposal = agent._build_proposal(
        "propose_idea_creation", {"title": "Budget app", "description": "Track spending", "reasoning": "asked"}
    )
    assert isinstance(proposal, IdeaCreationProposal)
    assert (proposal.proposed_status.value, proposal.proposed_priority.value, proposal.tags) == ("raw", "low", [])


def test_task_proposal_is_built():
    proposal = agent._build_proposal(
        "propose_task_creation",
        {"idea_id": "x", "idea_title": "Budget app", "task_title": "Sketch UI", "reasoning": "next step"},
    )
    assert isinstance(proposal, TaskCreationProposal)


def test_every_proposal_gets_a_unique_server_side_id():
    ids = {agent._build_proposal("propose_idea_update", UPDATE_ARGS).proposal_id for _ in range(20)}
    assert len(ids) == 20


def test_unknown_tool_is_rejected():
    with pytest.raises(ValueError):
        agent._build_proposal("delete_all_ideas", {})


def test_missing_required_argument_is_rejected():
    with pytest.raises(KeyError):
        agent._build_proposal("propose_idea_update", {"idea_id": "x"})


def test_invalid_status_from_the_model_is_rejected():
    with pytest.raises(ValidationError):
        agent._build_proposal("propose_idea_update", {**UPDATE_ARGS, "new_status": "done"})


# ── Inline (text) tool calls ────────────────────────────────────────────────
def test_both_inline_function_syntaxes_are_recovered():
    content = (
        'Sure! <function(propose_idea_creation)>{"title": "A"}</function> and '
        '<function=search_ideas>{"query": "fitness"}</function>'
    )
    calls = agent._extract_text_tool_calls(content)
    assert [(c.name, c.arguments) for c in calls] == [
        ("propose_idea_creation", '{"title": "A"}'),
        ("search_ideas", '{"query": "fitness"}'),
    ]


def test_plain_text_has_no_tool_calls():
    assert agent._extract_text_tool_calls("Just chatting.") == []
    assert agent._extract_text_tool_calls(None) == []


def test_inline_markup_is_stripped_from_the_visible_reply():
    content = 'Here you go. <function(search_ideas)>{"query": "x"}</function>'
    assert agent._strip_function_text(content) == "Here you go."


def _choice(content=None, tool_calls=None):
    return SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tool_calls))


def test_structured_tool_calls_take_precedence():
    choice = _choice(
        content='<function(search_ideas)>{"query": "ignored"}</function>',
        tool_calls=[make_tool_call("search_ideas", '{"query": "real"}')],
    )
    calls, from_text = agent._normalize_tool_calls(choice)
    assert from_text is False
    assert calls[0].arguments == '{"query": "real"}'


def test_text_calls_are_used_when_no_structured_calls_exist():
    calls, from_text = agent._normalize_tool_calls(_choice(content='<function=search_ideas>{"q": 1}</function>'))
    assert from_text is True
    assert calls[0].name == "search_ideas"


def test_no_calls_at_all():
    assert agent._normalize_tool_calls(_choice(content="hello")) == ([], False)


# ── Defensive JSON / helpers ────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"a": 1}', {"a": 1}),
        ("[1, 2]", {"_raw": [1, 2]}),
        ("not json", {"_invalid_json": "not json"}),
    ],
)
def test_tool_arguments_are_parsed_without_crashing(raw, expected):
    assert agent._safe_json_loads(raw) == expected


def test_summary_is_capped_at_190_words():
    summary = agent._summary_from_description(" ".join(["word"] * 300))
    assert len(summary.split()) == 190
    assert agent._summary_from_description("   ") == ""


def test_nested_datetimes_are_serialised():
    when = datetime(2026, 1, 2, tzinfo=timezone.utc)
    assert agent._serialize_for_json({"a": [when], "b": {"c": when}, "d": 1}) == {
        "a": [when.isoformat()],
        "b": {"c": when.isoformat()},
        "d": 1,
    }

"""Deterministic (regex) guardrails — zero LLM calls.

The code-generation detector is deliberately HIGH PRECISION: it must never fire
on someone discussing a technical *idea*. False positives here would refuse
legitimate questions about the user's own vault (incident I-4 in pipeline.md).
Cases are drawn from the rules and examples documented in intent_classifier.py
and Readme/steps_v5.md.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.services.intent_classifier import is_code_generation_request
from app.services.vector_search import query_targets_completed

# ── Code-generation detector ────────────────────────────────────────────────
CODE_REQUESTS = [
    "write me python code to reverse a number",
    "give me some code",
    "can you write code for a login page",
    "show the code",
    "generate javascript code for a todo app",
    "I need a python script that sorts a list",
    "bash code to rename files",
    "code to reverse a string",
    "code that validates email addresses",
    "write a sql snippet to count rows",
    "show me c# code for a calculator",
    "a c++ program that prints primes",
    "give me a one-liner to sum a list",
    "write pseudocode for binary search",
    "debug my code",
    "refactor this function",
    "optimise my script",
    "WRITE ME PYTHON CODE",  # case-insensitive
]

IDEA_CONVERSATIONS = [
    "do I have any coding ideas?",
    "what should I build for my app idea?",
    "I have an idea for a JavaScript learning app",
    "I want a script for a short film idea",
    "show my ideas about python",
    "my idea is a QR code generator app",
    "ideas related to code review tools",
    "give me feedback on my coding bootcamp idea",
    "summarize my python learning idea",
    "add a task to write the landing page copy",
    "list my ideas",
    "how many ideas do I have?",
    "build a budgeting app",
]


@pytest.mark.parametrize("query", CODE_REQUESTS)
def test_explicit_code_requests_are_caught(query):
    assert is_code_generation_request(query) is True


@pytest.mark.parametrize("query", IDEA_CONVERSATIONS)
def test_idea_conversations_are_not_flagged(query):
    assert is_code_generation_request(query) is False


def test_input_is_length_capped_before_matching():
    # Only the first 200 chars are inspected (bounds work on hostile input).
    assert is_code_generation_request("a" * 250 + " write me python code") is False
    assert is_code_generation_request("   write me python code   ") is True


@given(st.text(max_size=2000))
def test_detector_never_raises_on_arbitrary_text(text):
    assert isinstance(is_code_generation_request(text), bool)


# ── "Completed ideas" query detector (controls status-aware ranking) ────────
@pytest.mark.parametrize(
    "query",
    [
        "what fitness ideas did I ship?",
        "show my shipped ideas",
        "have I ever had a fitness idea?",
        "ideas I abandoned",
        "what have I already built?",
        "my past ideas about travel",
    ],
)
def test_queries_about_completed_work_are_detected(query):
    assert query_targets_completed(query) is True


@pytest.mark.parametrize(
    "query",
    [
        "do I have any fitness ideas?",
        "show my ideas about relationships",  # "ship" inside a word must not match
        "list my ideas",
        "",
    ],
)
def test_ordinary_queries_are_not_treated_as_completed(query):
    assert query_targets_completed(query) is False


def test_completed_detector_tolerates_none():
    assert query_targets_completed(None) is False

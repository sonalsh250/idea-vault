"""Cross-provider LLM failover (app/core/llm_client.py).

This is the logic behind incident I-1: when free-tier models are retired or
rate-limited, the chain must move to the next provider, and only surface an
error when every provider has failed.
"""

import pytest

from app.core import llm_client
from app.core.config import settings
from app.core.llm_config import LLMProvider, ModelTier, llm_config
from tests.fakes import (
    bad_request_error,
    connection_error,
    make_empty_response,
    make_response,
    not_found_error,
    rate_limit_error,
    server_error,
    timeout_error,
)

MESSAGES = [{"role": "user", "content": "hi"}]


def _providers(tier: ModelTier) -> list[str]:
    return [ep.provider for ep in llm_client._resolve_chain(tier)]


# ── Chain construction ──────────────────────────────────────────────────────
def test_fast_tier_order_is_groq_cerebras_openrouter():
    assert _providers(ModelTier.FAST) == ["groq", "cerebras", "openrouter"]


def test_standard_tier_order_is_cerebras_groq_openrouter():
    assert _providers(ModelTier.STANDARD) == ["cerebras", "groq", "openrouter"]


def test_each_provider_uses_its_tier_specific_model():
    fast = {ep.provider: ep.model for ep in llm_client._resolve_chain(ModelTier.FAST)}
    assert fast["groq"] == settings.LLM_GROQ_MODEL_FAST
    assert fast["cerebras"] == settings.LLM_CEREBRAS_MODEL_FAST
    assert fast["openrouter"] == settings.LLM_OPENROUTER_MODEL_FAST
    standard = {ep.provider: ep.model for ep in llm_client._resolve_chain(ModelTier.STANDARD)}
    assert standard["groq"] == settings.LLM_GROQ_MODEL_STANDARD
    assert standard["cerebras"] == settings.LLM_CEREBRAS_MODEL_STANDARD
    assert standard["openrouter"] == settings.LLM_OPENROUTER_MODEL_STANDARD


# BUG-013: model names and chain order are set in Render's environment, so a
# retired or now-paid model can be swapped without a code change or deploy.
def test_openrouter_models_are_read_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "LLM_OPENROUTER_MODEL_FAST", "vendor/fast-model:free")
    monkeypatch.setattr(settings, "LLM_OPENROUTER_MODEL_STANDARD", "vendor/big-model:free")
    fast = {ep.provider: ep.model for ep in llm_client._resolve_chain(ModelTier.FAST)}
    standard = {ep.provider: ep.model for ep in llm_client._resolve_chain(ModelTier.STANDARD)}
    assert fast["openrouter"] == "vendor/fast-model:free"
    assert standard["openrouter"] == "vendor/big-model:free"


def test_chain_order_is_read_from_settings(monkeypatch):
    # Keeps a failing provider (e.g. Cerebras asking for payment) as the last backup.
    monkeypatch.setattr(settings, "LLM_CHAIN_ORDER_STANDARD", ["groq", "openrouter", "cerebras"])
    monkeypatch.setattr(settings, "LLM_CHAIN_ORDER_FAST", ["openrouter", "groq", "cerebras"])
    assert _providers(ModelTier.STANDARD) == ["groq", "openrouter", "cerebras"]
    assert _providers(ModelTier.FAST) == ["openrouter", "groq", "cerebras"]


def test_provider_left_out_of_the_order_is_not_used(monkeypatch):
    monkeypatch.setattr(settings, "LLM_CHAIN_ORDER_FAST", ["groq", "openrouter"])
    assert _providers(ModelTier.FAST) == ["groq", "openrouter"]


# ── Gemini: third option, before the parked Cerebras ───────────────────────────
FOUR = ["groq", "openrouter", "gemini", "cerebras"]


@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(settings, "LLM_GEMINI_MODEL_FAST", "gemini-fast-model")
    monkeypatch.setattr(settings, "LLM_GEMINI_MODEL_STANDARD", "gemini-standard-model")
    monkeypatch.setattr(settings, "LLM_CHAIN_ORDER_FAST", FOUR)
    monkeypatch.setattr(settings, "LLM_CHAIN_ORDER_STANDARD", FOUR)


def test_gemini_is_left_out_without_its_key(gemini, monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    assert _providers(ModelTier.FAST) == ["groq", "openrouter", "cerebras"]


def test_gemini_sits_where_the_order_puts_it(gemini):
    assert _providers(ModelTier.FAST) == FOUR
    assert _providers(ModelTier.STANDARD) == FOUR


def test_gemini_uses_googles_openai_compatible_endpoint_and_tier_models(gemini):
    fast = {ep.provider: ep for ep in llm_client._resolve_chain(ModelTier.FAST)}["gemini"]
    standard = {ep.provider: ep for ep in llm_client._resolve_chain(ModelTier.STANDARD)}["gemini"]
    assert fast.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert fast.api_key == "test-gemini-key"
    assert fast.model == "gemini-fast-model"
    assert standard.model == "gemini-standard-model"


async def test_failover_reaches_gemini_when_groq_and_openrouter_fail(gemini, fake_llm):
    fake_llm.script("groq", rate_limit_error())
    fake_llm.script("openrouter", not_found_error())
    fake_llm.script("gemini", make_response("from gemini"))
    response = await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.FAST)
    assert response.choices[0].message.content == "from gemini"
    assert fake_llm.providers_called() == ["groq", "openrouter", "gemini"]


async def test_failover_follows_the_configured_order(fake_llm, monkeypatch):
    monkeypatch.setattr(settings, "LLM_CHAIN_ORDER_STANDARD", ["groq", "openrouter", "cerebras"])
    fake_llm.script("groq", not_found_error())
    await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.STANDARD)
    assert fake_llm.providers_called() == ["groq", "openrouter"]


def test_provider_without_api_key_is_left_out_of_the_chain(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    assert _providers(ModelTier.FAST) == ["cerebras", "openrouter"]


def test_no_cloud_keys_falls_back_to_single_configured_endpoint(monkeypatch):
    for key in ("GROQ_API_KEY", "CEREBRAS_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setattr(settings, key, "")
    chain = llm_client._resolve_chain(ModelTier.FAST)
    assert [ep.provider for ep in chain] == ["openrouter"]


def test_ollama_uses_one_local_endpoint_with_thinking_disabled(monkeypatch):
    monkeypatch.setattr(llm_config, "provider", LLMProvider.ollama)
    chain = llm_client._resolve_chain(ModelTier.FAST)
    assert len(chain) == 1
    assert chain[0].provider == "ollama"
    assert chain[0].extra_body == {"think": False}


# ── Non-streaming failover ──────────────────────────────────────────────────
async def test_first_healthy_provider_short_circuits(fake_llm):
    response = await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.FAST)
    assert response.choices[0].message.content == "ok"
    assert fake_llm.providers_called() == ["groq"]


@pytest.mark.parametrize(
    "error_factory",
    [rate_limit_error, timeout_error, connection_error, server_error, not_found_error],
    ids=["429", "timeout", "connection", "5xx", "404-retired-model"],
)
async def test_failover_errors_move_to_the_next_provider(fake_llm, error_factory):
    fake_llm.script("groq", error_factory())
    await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.FAST)
    assert fake_llm.providers_called() == ["groq", "cerebras"]


async def test_bad_request_also_fails_over(fake_llm):
    # Documented choice (steps_v5.md): failover is deliberately broad because on
    # free tiers a "bad request" is often a provider-side model quirk.
    fake_llm.script("groq", bad_request_error())
    await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.FAST)
    assert fake_llm.providers_called() == ["groq", "cerebras"]


async def test_empty_choices_counts_as_a_failure(fake_llm):
    fake_llm.script("groq", make_empty_response())
    fake_llm.script("cerebras", make_response("from cerebras"))
    response = await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.FAST)
    assert response.choices[0].message.content == "from cerebras"


async def test_when_every_provider_fails_the_last_error_is_raised(fake_llm):
    fake_llm.script("groq", rate_limit_error())
    fake_llm.script("cerebras", server_error())
    fake_llm.script("openrouter", not_found_error())
    with pytest.raises(type(not_found_error())):
        await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.FAST)
    assert fake_llm.providers_called() == ["groq", "cerebras", "openrouter"]


async def test_all_empty_responses_raise_runtime_error(fake_llm):
    for provider in ("groq", "cerebras", "openrouter"):
        fake_llm.script(provider, make_empty_response())
    with pytest.raises(RuntimeError):
        await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.FAST)


async def test_unexpected_exceptions_are_not_masked_by_failover(fake_llm):
    # A genuine bug (not a provider error) must surface, not silently retry.
    fake_llm.script("groq", ValueError("bug in our code"))
    with pytest.raises(ValueError):
        await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.FAST)
    assert fake_llm.providers_called() == ["groq"]


async def test_caller_kwargs_are_forwarded_to_the_provider(fake_llm):
    await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.FAST, temperature=0, max_tokens=7)
    sent = fake_llm.calls[0]["kwargs"]
    assert sent["temperature"] == 0
    assert sent["max_tokens"] == 7
    assert sent["messages"] == MESSAGES


# ── Streaming failover (connect-time only) ──────────────────────────────────
async def test_stream_fails_over_at_connect_time(fake_llm):
    sentinel = object()
    fake_llm.script("cerebras", rate_limit_error())
    fake_llm.script("groq", sentinel)
    stream = await llm_client.create_chat_stream(MESSAGES, tier=ModelTier.STANDARD)
    assert stream is sentinel
    assert fake_llm.providers_called() == ["cerebras", "groq"]
    assert all(call["kwargs"]["stream"] is True for call in fake_llm.calls)


async def test_stream_raises_last_error_when_all_providers_fail(fake_llm):
    for provider in ("cerebras", "groq", "openrouter"):
        fake_llm.script(provider, rate_limit_error())
    with pytest.raises(type(rate_limit_error())):
        await llm_client.create_chat_stream(MESSAGES, tier=ModelTier.STANDARD)


# ── Provider-specific parameter handling ────────────────────────────────────
def _endpoint(model: str, extra_body=None) -> llm_client.LLMEndpoint:
    return llm_client.LLMEndpoint(provider="p", base_url="http://x", api_key="k", model=model, extra_body=extra_body)


def test_reasoning_effort_is_stripped_for_non_reasoning_models():
    kwargs = {"reasoning_effort": "low", "temperature": 0}
    filtered = llm_client._filter_unsupported_params(kwargs, _endpoint("llama-3.1-8b-instant"))
    assert filtered == {"temperature": 0}
    assert kwargs == {"reasoning_effort": "low", "temperature": 0}  # caller's dict untouched


def test_reasoning_effort_is_kept_for_gpt_oss_models():
    kwargs = {"reasoning_effort": "low"}
    assert llm_client._filter_unsupported_params(kwargs, _endpoint("openai/gpt-oss-120b")) == kwargs


async def test_classifier_style_call_strips_param_only_where_needed(fake_llm):
    fake_llm.script("groq", rate_limit_error())  # llama primary fails → gpt-oss backup
    await llm_client.create_chat_completion(MESSAGES, tier=ModelTier.FAST, reasoning_effort="low")
    groq_kwargs, cerebras_kwargs = (c["kwargs"] for c in fake_llm.calls)
    assert "reasoning_effort" not in groq_kwargs
    assert cerebras_kwargs["reasoning_effort"] == "low"


def test_endpoint_extra_body_is_merged_with_caller_extra_body():
    merged = llm_client._merge_extra_body({"extra_body": {"a": 1}}, _endpoint("m", extra_body={"think": False}))
    assert merged["extra_body"] == {"a": 1, "think": False}


def test_no_endpoint_extra_body_leaves_kwargs_unchanged():
    kwargs = {"temperature": 0}
    assert llm_client._merge_extra_body(kwargs, _endpoint("m")) is kwargs


def test_langfuse_kwargs_are_empty_when_langfuse_is_disabled():
    assert llm_client.LANGFUSE_ENABLED is False
    kw = llm_client._langfuse_kwargs(
        _endpoint("m"), ModelTier.FAST, trace_id="t", session_id="s", user_id="u", generation_name="g"
    )
    assert kw == {}

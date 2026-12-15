"""
Provider check: is every AI model the app is configured to use still reachable?

Usage (from the backend/ directory, with provider keys in the environment):
    python -m scripts.provider_check

Run by .github/workflows/provider-check.yml with repository secrets. For every
endpoint in the app's real failover chains (FAST and STANDARD) it:
    1. fetches the provider's model list (free, no tokens) and checks the model ID is listed;
    2. sends one tiny chat call (max_tokens=1) to see the model actually answers.
It then makes one embedding with the configured provider (local model or
Hugging Face), and lists the models each provider
offers right now (OpenRouter: free ones only) to help pick replacements.

Each failure is labelled: retired model (404), no credit (402), bad key (401/403),
rate limited (429), provider error (5xx) or network error. Key values are never
printed. Runs daily as the provider canary: it exits 1 only when users are affected
or about to be (a tier with no working model, a failing first choice, or failing
embeddings); a failing backup is a warning, and providers named in
PROVIDER_CHECK_PARKED are reported but never counted (scripts/provider_check_rules.py).

The chains come from app.core.llm_client, so this checks exactly what production
uses; model overrides come from the same env settings the app reads.
"""

import os
import sys

# The deployed app runs with LLM_PROVIDER=openrouter (the multi-provider chain).
os.environ.setdefault("LLM_PROVIDER", "openrouter")
# A GitHub Actions variable that is not set arrives as an empty string; drop those
# so the app's code defaults apply instead of an empty value.
for _name in [n for n, v in os.environ.items() if n.startswith(("LLM_", "EMBEDDING_")) and not v]:
    del os.environ[_name]

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.llm_client import LLMEndpoint, _cloud_chain  # noqa: E402
from app.core.llm_config import ModelTier  # noqa: E402
from app.services.embedding_service import _HF_MODEL  # noqa: E402
from scripts.provider_check_rules import (  # noqa: E402
    EndpointResult,
    evaluate,
    first_choice,
    is_listed,
    parse_parked,
    role,
)

_SECRETS = [
    settings.OPENROUTER_API_KEY,
    settings.GROQ_API_KEY,
    settings.CEREBRAS_API_KEY,
    settings.GEMINI_API_KEY,
    settings.HUGGINGFACE_API_TOKEN,
]

_STATUS_LABELS = {
    401: "bad key",
    402: "no credit",
    403: "bad key or no access",
    404: "model retired or not found",
    429: "rate limited",
}


def _scrub(text: str, limit: int = 160) -> str:
    """Remove any key value from an error message and shorten it."""
    for secret in _SECRETS:
        if secret:
            text = text.replace(secret, "***")
    text = " ".join(text.split())
    return text[:limit] + ("…" if len(text) > limit else "")


def _describe_error(exc: Exception) -> str:
    if isinstance(exc, APIStatusError):
        code = exc.status_code
        label = _STATUS_LABELS.get(code, "provider error" if code >= 500 else "request rejected")
        return f"{code} {label}: {_scrub(str(exc))}"
    if isinstance(exc, (APIConnectionError, APITimeoutError)):
        return f"network error: {type(exc).__name__}"
    return f"{type(exc).__name__}: {_scrub(str(exc))}"


# Model list per provider, fetched once: a list of model objects, or the error.
_MODEL_LISTS: dict[str, list | Exception] = {}


def _model_list(endpoint: LLMEndpoint, client: OpenAI) -> list | Exception:
    if endpoint.provider not in _MODEL_LISTS:
        try:
            _MODEL_LISTS[endpoint.provider] = list(client.models.list())
        except Exception as exc:  # report every failure, never stop the check
            _MODEL_LISTS[endpoint.provider] = exc
    return _MODEL_LISTS[endpoint.provider]


def _extra(model: object, name: str) -> object:
    """Read a provider-specific field (e.g. OpenRouter's pricing) from a model object."""
    value = getattr(model, name, None)
    if value is None:
        value = (getattr(model, "model_extra", None) or {}).get(name)
    return value


def _is_free_openrouter(model: object) -> bool:
    pricing = _extra(model, "pricing") or {}
    if not isinstance(pricing, dict):
        pricing = getattr(pricing, "__dict__", {})
    zero = {"0", "0.0", 0, 0.0}
    return model.id.endswith(":free") or (
        pricing.get("prompt") in zero and pricing.get("completion") in zero
    )


def _available_models_lines() -> list[str]:
    """Report section: the models each provider offers this key right now."""
    lines = ["### Models available now", ""]
    for provider, models in sorted(_MODEL_LISTS.items()):
        if isinstance(models, Exception):
            lines += [f"**{provider}**: could not fetch the list ({_describe_error(models)})", ""]
            continue
        if provider == "openrouter":
            # OpenRouter lists hundreds of paid models; show only the free ones.
            models = [m for m in models if _is_free_openrouter(m)]
            title = f"**openrouter** ({len(models)} free models; *tools* = supports tool calling)"
        elif provider == "gemini":
            # Gemini also lists embedding, image and audio models; show the chat ("gemini-") ones,
            # without the "models/" prefix, as they are written in LLM_GEMINI_MODEL_*.
            models = [m for m in models if m.id.removeprefix("models/").startswith("gemini-")]
            title = (
                f"**gemini** ({len(models)} Gemini models; the list does not say which are free — "
                "see Google AI Studio's rate-limit page)"
            )
        else:
            title = (
                f"**{provider}** ({len(models)} models; the list does not say which are free, "
                "so a listed model can still answer 402)"
            )
        names = []
        for m in sorted(models, key=lambda m: m.id):
            params = _extra(m, "supported_parameters") or []
            names.append(f"`{m.id.removeprefix('models/')}`" + (" *tools*" if "tools" in params else ""))
        lines += [title, "", ", ".join(names) if names else "(none)", ""]
    return lines


def _check_endpoint(endpoint: LLMEndpoint) -> tuple[str, str]:
    """Return (listed, call) results for one endpoint."""
    client = OpenAI(
        base_url=endpoint.base_url,
        api_key=endpoint.api_key,
        default_headers=endpoint.extra_headers or None,
        timeout=30,
        max_retries=0,
    )

    models = _model_list(endpoint, client)
    if isinstance(models, Exception):
        listed = f"FAIL, {_describe_error(models)}"
    else:
        listed = "yes" if is_listed(endpoint.model, {m.id for m in models}) else "NO, not in the model list"

    try:
        client.chat.completions.create(
            model=endpoint.model,
            messages=[{"role": "user", "content": "Say ok."}],
            max_tokens=1,
        )
        call = "ok"
    except Exception as exc:
        call = f"FAIL, {_describe_error(exc)}"

    return listed, call


def _check_embeddings() -> str:
    """Check the embedding provider the app is configured to use (EMBEDDING_PROVIDER)."""
    if settings.EMBEDDING_PROVIDER == "local":
        try:
            from app.services.embedding_service import generate_embedding

            vector = generate_embedding("ping")
            return f"ok ({len(vector)} dimensions, model run by the backend itself)"
        except Exception as exc:
            return f"FAIL, local model: {_scrub(str(exc))}"

    if not settings.HUGGINGFACE_API_TOKEN:
        return "FAIL, HUGGINGFACE_API_TOKEN is not set"
    try:
        from huggingface_hub import InferenceClient

        client = InferenceClient(provider="hf-inference", api_key=settings.HUGGINGFACE_API_TOKEN)
        vector = client.feature_extraction("ping", model=_HF_MODEL)
        return f"ok ({len(vector)} dimensions)"
    except Exception as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        label = f"{code} {_STATUS_LABELS.get(code, 'error')}: " if code else ""
        return f"FAIL, {label}{_scrub(str(exc))}"


def _listed(value: str) -> bool | None:
    """'yes' → True, 'NO, …' → False, 'FAIL, …' (list not fetched) → None."""
    if value == "yes":
        return True
    return False if value.startswith("NO") else None


def main() -> int:
    lines = ["## Provider check", ""]

    try:
        parked = parse_parked(os.environ.get("PROVIDER_CHECK_PARKED", ""))
    except ValueError as exc:
        print(f"::error::{exc}")
        return 1

    keys = {
        "Cerebras": settings.CEREBRAS_API_KEY,
        "Groq": settings.GROQ_API_KEY,
        "OpenRouter": settings.OPENROUTER_API_KEY,
        "Gemini": settings.GEMINI_API_KEY,
        "Hugging Face": settings.HUGGINGFACE_API_TOKEN,
    }
    missing = [name for name, key in keys.items() if not key]
    lines.append("Keys configured: " + ", ".join(n for n in keys if n not in missing))
    if missing:
        lines.append(f"Keys missing (skipped): {', '.join(missing)}")
    lines.append("Parked on purpose (reported, never a failure): " + (", ".join(sorted(parked)) or "none"))
    lines.append("")

    # Check every slot; the same model in both tiers is called once.
    checked: dict[tuple[str, str], tuple[str, str]] = {}
    rows: list[tuple[EndpointResult, str, str]] = []
    tiers = (ModelTier.FAST.value, ModelTier.STANDARD.value)
    for tier in (ModelTier.FAST, ModelTier.STANDARD):
        for position, endpoint in enumerate(_cloud_chain(tier), start=1):
            key = (endpoint.provider, endpoint.model)
            if key not in checked:
                checked[key] = _check_endpoint(endpoint)
            listed, call = checked[key]
            result = EndpointResult(
                tier.value, position, endpoint.provider, endpoint.model,
                listed=_listed(listed), answered=call == "ok",
            )
            rows.append((result, listed, call))

    results = [r for r, _, _ in rows]
    embeddings = _check_embeddings()
    verdict = evaluate(results, embeddings_ok=embeddings.startswith("ok"), parked=parked, tiers=tiers)

    lines += [
        "| Tier | Order | Role | Provider | Model | In model list | 1-token call |",
        "|---|---|---|---|---|---|---|",
    ]
    for tier in tiers:
        chain = [r for r in results if r.tier == tier]
        first = first_choice(chain, parked)
        tier_rows = [row for row in rows if row[0].tier == tier]
        if not tier_rows:
            lines.append(f"| {tier} | – | – | – | – | – | FAIL, chain is empty (no keys) |")
        for result, listed, call in tier_rows:
            lines.append(
                f"| {tier} | {result.position} | {role(result, first, parked)} | {result.provider} "
                f"| `{result.model}` | {listed} | {call} |"
            )

    lines += ["", f"**Embeddings** ({settings.EMBEDDING_PROVIDER}, `{_HF_MODEL}`): {embeddings}", ""]
    if verdict.ok:
        result_line = "✅ **Healthy**" + (f", with {len(verdict.warnings)} warning(s)" if verdict.warnings else "")
    else:
        result_line = "❌ **Action needed**: users are affected or about to be"
    lines += [f"**Result:** {result_line}", ""]
    for title, items in (("Failures", verdict.failures), ("Warnings", verdict.warnings), ("Parked", verdict.notes)):
        if items:
            lines += [f"**{title}**", ""] + [f"- {item}" for item in items] + [""]
    lines += _available_models_lines()

    report = "\n".join(lines)
    print(report)
    # GitHub Actions annotations: shown on the run page and in the failure email.
    for item in verdict.failures:
        print(f"::error::{item}")
    for item in verdict.warnings:
        print(f"::warning::{item}")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(report + "\n")
    return 0 if verdict.ok else 1


if __name__ == "__main__":
    sys.exit(main())

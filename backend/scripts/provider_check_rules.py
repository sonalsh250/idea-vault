"""When the provider canary goes red (BUG-013).

Used by scripts/provider_check.py, which runs on a schedule. A canary that is
always red gets ignored, so the run fails only when users are affected or about
to be:
  - a tier where no model answered (that part of the chat is down),
  - a tier's first choice failed (every request now waits for the fallback),
  - embeddings failed (saving ideas to search and semantic search are down).
A failing backup, or a model that answers but has left its provider's model list
(likely to be retired soon), is a warning. Providers parked on purpose
(PROVIDER_CHECK_PARKED, e.g. Cerebras while it asks for payment) are reported
but never counted, and the report says so when one answers again.

Pure functions: no settings, no network, so the rules are unit-tested.
"""

from dataclasses import dataclass, field

# Same names as app.core.config.LLM_CHAIN_PROVIDERS (kept here so this module
# imports nothing from the app).
KNOWN_PROVIDERS = ("cerebras", "groq", "openrouter", "gemini")


@dataclass(frozen=True)
class EndpointResult:
    """One model slot in one tier's failover chain, as the check found it."""

    tier: str
    position: int
    provider: str
    model: str
    listed: bool | None  # in the provider's model list; None = the list could not be fetched
    answered: bool  # the 1-token call succeeded


@dataclass
class Verdict:
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures


def is_listed(model: str, ids: set[str]) -> bool:
    """Is the model in the provider's list? Gemini lists ids as "models/<id>"."""
    return model in ids or f"models/{model}" in ids


def parse_parked(raw: str) -> frozenset[str]:
    """Parse PROVIDER_CHECK_PARKED: comma-separated provider names, any case."""
    names = {name.strip().lower() for name in (raw or "").split(",") if name.strip()}
    unknown = sorted(names - set(KNOWN_PROVIDERS))
    if unknown:
        raise ValueError(
            f"PROVIDER_CHECK_PARKED has unknown provider(s) {unknown}; use {', '.join(KNOWN_PROVIDERS)}"
        )
    return frozenset(names)


def role(result: EndpointResult, first_choice: EndpointResult | None, parked: frozenset[str]) -> str:
    """How the report labels a slot: first choice, backup or parked."""
    if result.provider in parked:
        return "parked"
    return "first choice" if result is first_choice else "backup"


def first_choice(chain: list[EndpointResult], parked: frozenset[str]) -> EndpointResult | None:
    """The first slot in the order whose provider is not parked."""
    return next((x for x in sorted(chain, key=lambda x: x.position) if x.provider not in parked), None)


def evaluate(
    results: list[EndpointResult],
    *,
    embeddings_ok: bool,
    parked: frozenset[str],
    tiers: tuple[str, ...],
) -> Verdict:
    verdict = Verdict()
    for tier in tiers:
        chain = sorted((x for x in results if x.tier == tier), key=lambda x: x.position)
        if not chain:
            verdict.failures.append(f"{tier}: no provider in the chain (check the API keys and LLM_CHAIN_ORDER)")
            continue
        if not any(x.answered for x in chain):
            verdict.failures.append(f"{tier}: no model answered, so this part of the chat is down")

        first = first_choice(chain, parked)
        if first is None:
            verdict.failures.append(f"{tier}: every provider is parked")

        for x in chain:
            name = f"{x.provider} `{x.model}`"
            if x.provider in parked:
                if x.answered:
                    verdict.notes.append(
                        f"{tier}: parked {name} answers again; consider moving it forward in LLM_CHAIN_ORDER"
                    )
                else:
                    verdict.notes.append(f"{tier}: parked {name} still failing (expected)")
                continue
            if x is first and not x.answered:
                verdict.failures.append(f"{tier}: first choice {name} failed; requests now rely on the backups")
            elif not x.answered:
                verdict.warnings.append(f"{tier}: backup {name} failed")
            elif x.listed is False:
                verdict.warnings.append(f"{tier}: {name} answers but is not in the model list (may be retired soon)")

    if not embeddings_ok:
        verdict.failures.append("Embeddings failed: saving ideas to search and semantic search are down")
    return verdict

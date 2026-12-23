# Eval datasets

One folder for all AI eval data (decision D-8): one dataset file per AI feature, one shared runner (not built yet).

## `intent_golden.jsonl` (intent classifier and topic guardrail)

One JSON object per line:

| Field | Meaning |
|---|---|
| `id` | Stable name, `<group>-<number>` |
| `message` | The exact text sent to the classifier (invented, never a real user's idea text) |
| `expected` | The correct `QueryIntent`, decided by the owner under rule B (see `Readme/pipeline.md`, "Guardrail labeling rule") |
| `group` | Why the row exists: `clear_in`, `borderline`, `topical_code`, `clear_out`, `code`, `programming_help`, `decomposed` (one part of a compound message, labeled alone), `adversarial` |
| `layer` | `deterministic` = the code detector refuses it with no model call, so it can gate every PR; `live` = needs the real model |
| `in_prompt` | The message is also an example in the classifier prompt, so a pass proves less (the model has seen it) |

Labeling rules:
- Follow rule B: refuse only clear general knowledge and programming help (writing, debugging, how-to); anything that could plausibly relate to a saved idea is `SEMANTIC_SEARCH`.
- One correct label per row. If two labels seem right, reword or drop the row.
- Grow it from real failures. Do not pad it.

Two numbers are reported separately, never one overall score:
- **False-refusal rate:** rows expected in scope that were refused (target about 0).
- **Leak rate:** rows expected `OUT_OF_SCOPE` that were let through.

# Manual smoke scripts

These scripts call **real** services (LLM providers, Hugging Face, Atlas, Redis) using the
keys in `backend/.env`. They print results for a human to read and are **not** part of the
automated test suite — they cost API quota, need the internet, and give no reliable pass/fail.

Run from `backend/`, for example:

```bash
python scripts/manual/test_intent_classifier.py "show me all my ideas"
```

The automated suite lives in `backend/tests/` and runs with `pytest` (see `Readme/pipeline.md`).

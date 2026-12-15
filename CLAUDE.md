# Idea Vault — start here

Idea Vault is a production web app for saving ideas and working on them with AI: a FastAPI backend
(Python 3.12; Postgres, MongoDB Atlas with vector search, Redis) and a Next.js 16 / React 19 frontend
that acts as a BFF (tokens live in httpOnly cookies, never in browser JS). AI features: intent
classifier + topic guardrails, query rewriter, RAG chat, history summarizer, and an agent that only
*proposes* edits a human accepts. LLM calls fail over across free providers. Hosted on Render (free
plan, Docker); monitored with Sentry and Langfuse.

**Current state:** testing, CI, CD and rollback are done (Phases 0–6), and the AI providers and
embeddings are fixed (BUG-013). **Next: Phase 7 — AI evals**, starting with "Before the evals" in
`Readme/pipeline.md` §7.

**AI setup today:** every chat model and the failover order per tier are Render environment
settings (`LLM_<PROVIDER>_MODEL_<TIER>`, `LLM_CHAIN_ORDER_<TIER>`), mirrored as GitHub repository
variables; change models there, not in code. Order: Groq → OpenRouter → Gemini → Cerebras
(parked on purpose, kept configured). Embeddings run inside the backend
(`EMBEDDING_PROVIDER=local`, all-MiniLM-L6-v2 built into the image). `provider-check.yml` runs
daily as a canary: red only when users are affected; parked providers are listed in the
`PROVIDER_CHECK_PARKED` repository variable.

## Read only what the task needs

| When you are… | Read |
|---|---|
| Starting any work | This file |
| Changing tests, CI, deploys, or planning Phase 7 | `Readme/pipeline.md` (current state, ~300 lines) |
| Touching a known bug, or you found a new one | The summary table at the top of `Readme/bugs.md`; the full entry only for that bug |
| Making a design or quality judgement | `Readme/engineering_quality_charter.md` (short) |
| Working in `frontend/` | `frontend/AGENTS.md` — this Next.js version differs from older ones; check `node_modules/next/dist/docs/` before writing Next.js code |
| Needing old detail (original plan, full log, resolved risks) | `Readme/pipeline-history.md` — archive, may be outdated |
| Needing feature history and design rationale | `Readme/steps_v2.md` … `steps_v5.md` |

## Working rules

- **Tests first.** A bug fix starts with a test that fails on the old code. Mock only at the system
  boundary (LLM providers, embeddings, Cloudinary, Resend); databases are real in integration tests.
- **Bugs:** log new ones in `Readme/bugs.md` in plain words (template at the bottom) and add a row to
  its table. Fix only when the owner approves; then add the Fix section and a before/after table.
- **Commits:** only when the owner asks. Stage files by explicit path and check the staged list.
- **Branches:** work on `idea-vault-dev-phase2`, open a PR into `main`; the owner merges. After a
  merge, fast-forward the branch to `origin/main`. Never delete that branch; never force-push `main`.
  A larger bug fix may get its own branch from `main`, named `fix/bug-<number>-<topic>`.
- **Public repo:** never commit secrets, `.env` files or personal/machine-specific setup. Every push
  must pass gitleaks (CI runs it on the full history).
- **Coverage only goes up:** floors are in `.github/workflows/ci.yml` (backend `--cov-fail-under`)
  and `frontend/vitest.config.mts`. Raise them when coverage rises; never lower them to pass.
- **Keep docs in step:** update the test counts in the header of `.github/workflows/ci.yml`, and
  `Readme/pipeline.md` (what changed, why, issues hit) when the pipeline or test setup changes.
- **Every AI feature gets its own eval suite** in the shared Phase 7 setup (decision D-8).

## Key charter rules (full text in the charter)

- Validate every field at the API boundary; scope every data access by `userId`.
- No secrets in code; no internal error details in client responses.
- No silent failures: log decision points (intent, model tier, fallback); keep logs free of PII.
- UI shows loading, success and error states.
- Every release has a rollback path; post-deploy smoke checks are mandatory.

## How to run things

From the repo root unless noted. Docker is needed for integration and E2E tests.

```bash
# Backend: everything (unit + integration on throwaway Postgres/Redis/Mongo), then clean up
docker compose -f docker-compose.test.yml run --rm tests
docker compose -f docker-compose.test.yml down -v

# Backend: one file or folder
PYTEST_ARGS="-q tests/unit" docker compose -f docker-compose.test.yml run --rm tests

# Backend lint, as CI runs it
cd backend && ruff check app --select F && ruff check tests && ruff format --check tests

# Frontend: tests, types, lint, coverage
cd frontend && npm test && npx tsc --noEmit && npm run lint && npm run test:coverage

# End-to-end: whole app in Docker, then Playwright, then clean up
docker compose -f docker-compose.e2e.yml up -d --build --wait
cd frontend && npm run test:e2e
docker compose -f docker-compose.e2e.yml down -v

# Read-only smoke checks against the live site
cd frontend && E2E_BASE_URL=https://<frontend-url> npm run test:smoke

# Local development stack
docker compose up --build        # frontend :3000, backend :8000/health
```

## How a change reaches production

PR → CI (Backend, Frontend, End-to-end, Secret scan required) → merge → CI again on `main` →
`.github/workflows/cd.yml` deploys only the Render services whose folder changed (deploy hooks pinned
to the commit), waits until `/health` and `/api/health` report that commit, then smoke-tests the live
site. Roll back with `git revert -m 1 <merge-commit>` through a PR (~7 min, rehearsed).

# Idea Vault — Pipeline history (archive)

> **Archive, not the current guide.** This is the original planning document for the testing and
> CI/CD work, kept exactly as it stood on 2026-12-13 when it was replaced by the shorter
> [`pipeline.md`](./pipeline.md). It holds the full plan as first written, every phase checklist,
> the complete progress log, resolved risks, measured baselines, the interview framing notes and the
> sources checked. Section links inside it point to its own sections. Facts here may be out of date;
> `pipeline.md` is the current state.

---

# Idea Vault — Testing, CI/CD & Release Pipeline

> **Living document.** This is the single source of truth for how Idea Vault is tested, integrated,
> deployed and verified. It is written *before* implementation and updated *as each step lands*
> (see [§13 Progress log](#13-progress-log) and the status boxes in [§9](#9-phased-implementation-plan)).
> It is governed by [`engineering_quality_charter.md`](./engineering_quality_charter.md); every control
> below is traced back to a charter rule in [§10](#10-charter-traceability).

| | |
|---|---|
| **Owner** | Solo engineer |
| **Status** | Plan approved for review — **no implementation started** |
| **Hard constraint** | Everything must be **free** (no paid plans, no paid services) |
| **Last updated** | 2026-12-11 |

---

## 1. Goals and the justification rule

**Goal.** Any change I make is automatically verified, and — once it is green on `main` — deployed and
smoke-checked without me opening the Render dashboard. Tests come **first**; deployment automation is
only trustworthy once the tests it depends on exist.

**The justification rule.** Every item in this document must answer: *"Which concrete risk or past
incident in this project does this protect against?"* If I cannot answer that in one sentence in an
interview, the item does not belong here. Items that fail this test are listed in
[§2.2 Deliberately not doing](#22-deliberately-not-doing) with the reason.

### 1.1 Incidents and risks this plan is built around

These are real events recorded in this repo's own `Readme/steps_*.md` files and in Sentry, not hypotheticals.

| # | What happened | Control in this plan |
|---|---|---|
| I-1 | Free LLM model IDs get retired (OpenRouter `:free` → 404; Cerebras Llama models removed) and the chat silently degrades | Scheduled **provider canary** (§8.3) + failover unit tests (§5.2) |
| I-2 | Embedding model loaded in-process pushed Render past its memory limit (OOM) | Docker build + container start + `/health` smoke in CI (§7) |
| I-3 | Hosted Postgres closed idle connections server-side | Regression test asserting `pool_pre_ping` (§5.2) |
| I-4 | Topic guardrail false positives ("do I have any coding ideas?") and misses (real code requests) | Parametrised guardrail table + **golden-dataset eval** (§5.5) |
| I-5 | Hydration mismatch in the UI (v4 fix) | E2E fails on browser console errors (§6.2) |
| I-6 | Env/config drift between local, docs and Render (OAuth redirect, CORS, Redis scheme) | `.env.example` + a test that keeps it in sync with `config.py` (§8.2) |
| I-7 | Cold-start on Render free tier (~50 s) | Keep-alive cron (already done) + smoke test with retry/backoff (§8.1) |
| I-8 | Cross-user data access is the highest-impact bug class for this app | **Isolation (IDOR) tests** on every ideas/tasks/collections/agent path (§5.3) |
| I-9 | The AI Agent must *never* write without approval | Write-gate tests: `/agent` is proposal-only, reject is side-effect free (§5.3) |

---

## 2. Scope

### 2.1 In scope
1. **Backend tests** — unit, integration (real Postgres/Redis/Mongo via containers), security, SSE streaming.
2. **Frontend tests** — unit/component (BFF routes, middleware, auth refresh), plus a small set of E2E journeys.
3. **AI evaluation** — a versioned golden dataset for intent routing + guardrails; scheduled live checks.
4. **CI** on GitHub Actions — lint, type-check, test, build, container build, security scans.
5. **CD** — auto-deploy to Render only when CI is green, followed by a post-deploy smoke test and a documented rollback.
6. **Documentation** — `.env.example` files, this document, README badges.

### 2.2 Deliberately not doing
Each of these is a common "résumé decoration" that I would not be able to justify for a solo, free-tier project.

| Item | Why not |
|---|---|
| Kubernetes / Terraform / Helm | The app is two Render services. Infra-as-code for that is ceremony, not value. |
| Separate staging environment | A second always-on Render service would burn the ~750 free instance-hours/month budget. `dev` branch + CI is the gate instead. |
| Mutation testing, 100 % coverage targets | Cost far exceeds the signal for this codebase size. Coverage is a floor that only ratchets up (§4.3). |
| Load / performance testing (k6, Locust) | Free-tier hosts and free LLM quotas make results meaningless and could burn API quota. |
| Visual-regression / screenshot testing | UI is still changing; high flake, low defect yield. |
| Full-UI E2E for every page | Slow, flaky; replaced by 4 critical journeys + component tests. |
| Live-LLM calls in PR checks | Free-tier rate limits (the exact thing the failover exists for) would make PRs flaky. Live checks run on a schedule, non-blocking. |
| Database migration tooling (Alembic) | Not adopted yet — see risk R-3. Add it at the first destructive schema change, not before. |
| mypy strict | Type hints exist but are not enforced anywhere; enabling strict now means a large untestable refactor. `ruff` + tests first. |

---

## 3. Current state (verified from the repo)

| Area | Fact |
|---|---|
| Backend | FastAPI, ~7.4k lines in `backend/app` (api, ai, core, db, models, schemas, services). Python 3.12. |
| Data | Postgres (identity) · MongoDB Atlas (ideas, tasks, vectors) · Redis (sessions, rate limits) |
| Frontend | Next.js 16 / React 19 / TypeScript. BFF route handlers in `app/api/**` (≈30 routes), `middleware.ts` with JWT + silent refresh. Only `eslint` is configured — **no test runner**. |
| Tests today | `backend/testFiles/*.py` — **manual smoke scripts** that need live services/keys and use ad-hoc `assert`/`print`. Not discoverable by `pytest`, not runnable in CI. |
| CI/CD today | **None.** No `.github/`, no `render.yaml`. Deploys are manual on Render. |
| Hosting | Render (backend + frontend, free), Neon Postgres, Atlas, Upstash Redis, Cloudinary, Resend, Sentry, Langfuse. |
| Branches (README) | feature → `dev` → `main` (production). |
| Quality rules | `engineering_quality_charter.md` — notably *"Post-deploy smoke checks are mandatory"* and *"Each release has rollback path"*. |

### 3.1 Why the existing smoke scripts are not enough
They require real API keys and network, give no pass/fail exit code in CI, and cannot run on a pull
request. They stay in the repo as **manual tools** (moved to `backend/scripts/manual/` in Phase 1) but are
not the test suite.

---

## 4. Testing strategy

### 4.1 Shape: a pyramid weighted to where the bugs are

```
            ┌──────────────┐   4 E2E journeys (Playwright)            slow, few
            │     E2E      │
          ┌─┴──────────────┴─┐ Backend integration (real DBs) +       medium
          │   Integration    │ BFF route-handler tests
        ┌─┴──────────────────┴─┐ Pure logic: guardrails, ranking,     fast, many
        │        Unit          │ security, tool-call parsing, failover
        └──────────────────────┘
   + AI eval (golden dataset)  — separate track, scheduled, non-blocking for live models
```

**Why this shape here:** the riskiest code is (a) authorisation/user-isolation, (b) LLM routing and
failover, and (c) the BFF auth-refresh path. All three are testable below the UI. E2E is kept to the
few journeys that prove the whole stack is wired together.

### 4.2 Principle: mock only at the system boundary
| Real in tests | Mocked / faked in tests |
|---|---|
| FastAPI app, routers, dependencies, Pydantic schemas | LLM providers (Cerebras / Groq / OpenRouter) |
| Postgres, Redis, MongoDB (real containers) | Hugging Face embeddings (deterministic fake 384-d vector) |
| JWT / password hashing / rate limiter | Cloudinary, Resend |
| Next.js route handlers and middleware | The backend, in frontend unit tests |

Atlas `$vectorSearch` **cannot** run on a plain Mongo container. `search_similar_ideas` is therefore
tested at its boundary (query construction + `rerank_by_status`), and real vector behaviour is covered
only by the manual script / scheduled canary. This limitation is stated, not hidden.

### 4.3 Coverage policy
- Measure with `pytest-cov` (backend) and Vitest's built-in coverage (frontend).
- **No arbitrary target.** After Phase 1 I record the baseline; CI then enforces *"coverage must not drop"*
  and I ratchet the floor up as tests are added. A number I picked in advance is a number I'd have to defend.
- Security-critical modules (`core/security.py`, `core/rate_limit.py`, `api/auth.py`, user-scoping in
  `api/ideas.py`, `agent_service.execute_proposal`) are reviewed for *branch* coverage explicitly, not just the headline %.

### 4.4 Tooling (all free, all open source)
| Concern | Tool | Why this one |
|---|---|---|
| Backend runner | `pytest`, `pytest-asyncio` | De-facto standard; the app is async end-to-end. |
| API tests | `httpx.AsyncClient` + `ASGITransport` | Exercises the real ASGI app with no server process. |
| Real databases | `docker-compose.test.yml` (throwaway Postgres, Redis, Mongo + test runner) | One command, identical locally and in CI; no Docker-in-Docker. *(Changed from testcontainers in Phase 2 — see §9.)* |
| Property tests | `hypothesis` (a handful, targeted) | Finds edge cases in regex guardrails and ranking that hand-written cases miss. |
| Lint/format | `ruff` | One fast tool; replaces flake8 + isort + black. |
| Frontend unit | `vitest` + `@testing-library/react` | Native TS/ESM, fast; works with Next 16 / React 19. |
| E2E | `playwright` | Multi-browser, auto-waiting, trace viewer; also reusable as the post-deploy smoke check. |
| Secret scan | `gitleaks` | Mandatory because the repo is going public. |
| Dependency audit | `pip-audit`, `npm audit` | Free, no accounts. |
| SAST | GitHub **CodeQL** | Free for public repos (verify in repo settings). |

---

## 5. Backend test plan

Layout: `backend/tests/{unit,integration,evals}/`, shared fixtures in `backend/tests/conftest.py`.
Run: `cd backend && pytest` (unit + integration), `pytest -m "not integration"` for the fast loop.

### 5.1 Fixtures (built once, reused everywhere)
- `databases` — points the app's own connection globals at the throwaway containers from `docker-compose.test.yml` and empties them before **every** test; schema created via the app's own `init_db()`.
- `app_client` — `httpx.AsyncClient` against the real `app.main:app`, with the three above injected.
- `make_user()` — creates a verified user and returns auth headers (two users in isolation tests).
- `fake_llm` — replaces `llm_client._client_for` with a scriptable fake (return text, raise `RateLimitError`, return empty `choices`, emit a tool call).
- `fake_embedding` — patches `embedding_service.generate_embedding` to a deterministic 384-float vector.
- Autouse guard: any test that tries a real outbound network call to a provider **fails** (prevents accidental key use / quota burn).

### 5.2 Unit tests (no I/O)
| Module | What is asserted | Incident |
|---|---|---|
| `core/security.py` | hash ≠ plaintext; verify true/false; JWT round-trip; **expired** token rejected; **tampered/wrong-secret** token rejected; `decode_access_token` returns `None`, never raises | — |
| `services/intent_classifier.is_code_generation_request` | **Parametrised table**: the ≈31-sentence matrix documented in `steps_v5.md` (all real code requests caught; "coding ideas"/"what should I build" *not* caught). Plus Hypothesis: arbitrary text never raises and input is length-capped | I-4 |
| `services/vector_search` | `query_targets_completed` cases; `rerank_by_status` — active ranks above shipped/abandoned at equal score, original `score` untouched, missing fields neutral. Hypothesis: output is a permutation of input, sorted by `adjusted_score` | — |
| `ai/query_decomposer._split_query` | compound queries split; single stays single; empty/whitespace safe | — |
| `services/session_service.history_window` | window bound honoured; ordering preserved | — |
| `services/agentic_ai/agent_service` | `_build_proposal` for each tool; unknown tool → `ValueError`; `_normalize_tool_calls` / `_extract_text_tool_calls` / `_safe_json_loads` across the provider shapes the docs describe (native tool_calls vs. function-text in content; malformed JSON) | — |
| `core/llm_client` | **Failover:** 429 → next provider; timeout → next; 5xx → next; empty `choices` → next; **all fail → last error raised**; success short-circuits; chain order differs by tier (FAST: Groq→Cerebras→OpenRouter, STANDARD: Cerebras→Groq→OpenRouter); providers without a key are excluded | I-1 |
| `core/config` | `ALLOWED_ORIGINS` accepts JSON array *and* comma string; defaults sane | I-6 |
| `db/postgres` | engine built with `pool_pre_ping=True` | I-3 |
| `schemas/*` | invalid payloads rejected (bad status/priority enums, oversize fields, bad email) | — |

### 5.3 Integration & security tests (real DBs, mocked boundaries)
Marked `@pytest.mark.integration`.

**Auth (`api/auth.py`)**
- signup → email-verification required → login → `/me`; duplicate email rejected.
- refresh issues a new access token; unknown / revoked refresh token rejected; logout and change-password revoke it. *(Phase 2 finding: refresh tokens are **not rotated** on use — a design choice today, not a bug; revisit if sessions become higher-risk.)*
- Refresh token is delivered **only** as an httpOnly cookie, never in the JSON body (README security claim → now enforced).
- Login attempts rate-limited after `RATE_LIMIT_MAX_ATTEMPTS`.
- Password-reset token is single-use. (Resend mocked.)

**User isolation — highest-value tests (I-8)**
For *every* ideas / tasks / collections / profile / agent endpoint: user B acting on user A's resource
ID gets `404`/`403`, **and** user A's data is unchanged afterwards. Parametrised over (endpoint × verb)
so a newly added route that forgets `userId` scoping is caught by adding one row.

**Ideas / tasks / collections** — CRUD happy paths; filters/search/status; collection filter incl. "uncategorised"; cross-user `collection_id` rejected on create/update (the code comment in `ideas.py` says this is enforced — prove it).

**Uploads** — wrong MIME disguised by extension rejected via magic bytes; oversize rejected; (Cloudinary mocked).

**AI endpoints (LLM + embeddings faked)**
- `/api/ai/chat`: SSE stream shape (status events → tokens → done); topic guardrail returns the fixed refusal **with zero LLM calls** (assert fake_llm call count == 0).
- **Rate limit:** message #21 in the window → `429` and the LLM was **not** called (token budget protection).
- Stop-generation / client disconnect halts the stream (documented behaviour).
- Conversation memory: history window + rolling summary invoked past the threshold.
- All providers failing → controlled error response, no stack trace leaked to the client.

**Agent write-gate (I-9)**
- `POST /agent` returns proposals and performs **no** DB write (assert Mongo unchanged).
- `POST /agent/decide` with `reject` → no side effects.
- `accept` for another user's `idea_id` → rejected (`execute_proposal` ownership check).
- `accept` requires the full proposal payload and a consistent `proposal_id`.
- Accepting an `idea_update` schedules a re-embed (background task invoked).

### 5.4 Health and startup
- `/health` returns `{"status":"ok", ...}`; app starts with Sentry/Langfuse **disabled** (no DSN) — locks in the "inert unless configured" promise.

### 5.5 AI evaluation (separate track — the differentiator)
The product's core is *routing*: which pipeline handles a message and whether it is in scope.
Unit tests cannot judge that, so it gets an evaluation harness.

- **Dataset:** `backend/tests/evals/intent_golden.jsonl` — `{query, expected_intent, expected_route, must_refuse_code}`.
  Seeded from the examples already in `intent_classifier.py` and `steps_v5.md`, then **grown from real
  misroutes found in Sentry/Langfuse** — each production failure becomes a permanent regression row.
  Start small; do not pad it to look big.
- **Deterministic layer (runs on every PR):** the regex fast-path guardrails are evaluated against the
  dataset with no network. Fails the build on any regression.
- **Live layer (scheduled, non-blocking):** `workflow_dispatch` + weekly cron runs the real classifier
  against the dataset using repo secrets, reports accuracy per intent, and fails **only** below a
  threshold I set after the first baseline run. Never runs on PRs from forks (secrets safety) and never
  blocks a deploy (free-tier flakiness).
- **Output:** a Markdown summary in the workflow run (accuracy, confusion list, misrouted queries).

**Shared eval setup, one suite per AI feature (decision D-8).** Phase 7 builds the eval *setup*
once; every AI feature (today's and every future one, such as new agents) plugs into it with its own
suite. Rule: **no AI feature ships without its own eval suite** — each new AI feature gets its own
"Phase 7".

| Built once (shared) | Added per AI feature |
|---|---|
| Runner: load cases → call the feature → score → compare with the saved baseline → fail CI on a drop | Golden dataset (inputs + expected outcomes), small and grown from real failures |
| Deterministic mode (every PR, no network, fakes) and live mode (scheduled, real models, non-blocking) | Scorers that fit the feature, e.g. retrieval hit-rate (RAG), correct edit/tool (agents), refusal (guardrails), rubric judged by an LLM where needed |
| Baseline storage + Markdown report in the workflow run | Its baseline numbers and its CI threshold |
| Cost / latency capture per case (from Langfuse or timing) | — |

Adding a feature must never require changing the runner or the workflows; if it does, the shared
part is fixed first. Existing AI features to cover in Phase 7, in a suggested order: intent
classifier + guardrails → query rewriter → RAG retrieval and answers → history summarizer → agent
proposals.

---

## 6. Frontend test plan

### 6.1 Unit / component (Vitest + Testing Library)
Tests live in `frontend/tests/` (mirroring `app/`, `lib/`, `components/`), not inside `app/`, so they can never be mistaken for routes. Run: `cd frontend && npm test`.

| Target | What is asserted | Why |
|---|---|---|
| `middleware.ts` | unauthenticated `/dashboard` → redirect to `/login`; valid JWT passes; expired JWT + valid refresh cookie → silent refresh sets new cookie; refresh failure → redirect; logged-in user hitting `/login` → redirect to dashboard; backend unreachable (cold start) handled | Auth gate is the front door |
| `lib/api.ts` / `lib/server-api.ts` | **401 → one refresh → one retry, never a loop**; `204` / empty / non-JSON bodies handled safely | Called out in v4/v5 readiness checklists |
| `app/api/**/route.ts` (BFF) | forwards to backend with the right method/headers; cookies are `httpOnly`, `sameSite`, `secure` in production; **refresh token never appears in response JSON**; backend error mapped without leaking internals | README security claims |
| `components/agent/DiffView`, `ProposalCard` | identical old/new renders nothing; Accept/Reject state transitions; idempotent double-click | Agent UX contract |
| `components/chat/*` | SSE chunk parsing; status indicator; stop button aborts; error state shown | Streaming is core UX |
| `LoginForm`, `SignupForm` | zod validation messages; submit disabled while pending | Charter: explicit loading/error states |

### 6.2 E2E (Playwright) — four journeys only
Run against the whole app built from its Dockerfiles on throwaway databases (`docker-compose.e2e.yml`, ports 3100/8100 so it never clashes with the dev stack). The backend's outgoing internet traffic goes to a dead proxy, so **no email, AI, embedding or image provider is ever called** and no keys are needed; the verification link is read from the backend log, like an inbox.

1. **Signup/login → logout**, and unauthenticated visit to `/dashboard` redirects.
2. **Create idea → appears on dashboard → edit → add task → delete.**
3. **Session refresh:** with an expired access cookie and valid refresh cookie, a protected page still loads.
4. **Agent proposal UI** is exercised through the existing `/dashboard/agent-preview` page (already in the repo for exactly this — no backend LLM needed).

Every E2E test **fails on any browser `console.error` / hydration warning** (I-5).
AI chat correctness is covered at the backend-integration and component levels, not E2E — deliberately.

The read-only subset of journey 1 doubles as the **post-deploy smoke test** (§8.1), so the work is reused, not duplicated.

---

## 7. CI design (GitHub Actions)

**Cost model.** Public repository: standard-runner minutes are free. If the repo stays private: the
GitHub Free allowance is 2,000 min/month (check the current billing docs). The workflows below are
designed to fit either way — path filters, dependency caching, and `concurrency` to cancel superseded runs.

**Planned workflows**

| File | Trigger | Purpose |
|---|---|---|
| `.github/workflows/ci.yml` | PR + push to `dev`, `main` | The gate (jobs below) |
| `.github/workflows/codeql.yml` | PR + weekly | SAST |
| `.github/workflows/cd.yml` | push to `main` (after CI green) | Deploy + smoke (§8) |
| `.github/workflows/evals.yml` | weekly cron + manual | Live AI eval + provider canary (§5.5, §8.3) |
| `.github/dependabot.yml` | — | Weekly dependency PRs (pip, npm, actions) |

**`ci.yml` jobs** (versions pinned to match the Dockerfiles: Python 3.12, Node 20)

| Job | Steps | Required check |
|---|---|---|
| `backend` | `ruff check` · `ruff format --check` · `docker compose -f docker-compose.test.yml run --rm tests` with coverage · upload coverage | ✅ |
| `frontend` | `npm ci` · `eslint` · `tsc --noEmit` · `vitest run --coverage` · `next build` (dummy env) | ✅ |
| `e2e` | needs `backend`+`frontend`; compose up; Playwright; upload trace on failure | ✅ |
| `docker` | build both images (no push) — catches Dockerfile breakage and dependency-install failures (I-2) | ✅ |
| `security` | `gitleaks` (full history) · `pip-audit` · `npm audit --omit=dev` | ✅ gitleaks; audits report-only at first |

**Branch protection on `main`:** require PR, require the ✅ checks, no direct pushes. *Availability note:*
GitHub documents protected branches/required checks for public repos on the Free plan; for private repos
it needs a paid plan. This is one more reason the public-repo decision matters (§11, D-1).

**CI never uses production secrets.** Tests use dummy env values and containers. The only secrets in
GitHub are the deploy hook(s) (CD) and provider keys (scheduled evals only).

---

## 8. CD, release verification and operations

### 8.1 Deploy flow
```mermaid
flowchart LR
  F[feature branch] -->|PR| D[dev]
  D -->|PR + required checks| M[main]
  M --> CI[CI green]
  CI --> R[Render deploys backend then frontend]
  R --> S[Post-deploy smoke test]
  S -->|fail| N[Fail run + notify → rollback]
  S -->|pass| OK[Release verified]
```

**Trigger options (decide in Phase 6, D-2):**
1. **Render auto-deploy gated on CI** — Render supports waiting for GitHub check results before deploying
   (`autoDeployTrigger: checksPass` / "After CI Checks Pass" in service settings). Zero secrets, least moving parts. *Whether this setting is available on the free plan must be confirmed in the dashboard.*
2. **Deploy hooks from `cd.yml`** — auto-deploy off in Render; after CI passes, the workflow calls each
   service's deploy-hook URL (stored as a GitHub secret). Fully under my control and plan-independent.

Preference: option 1 if available on free, else option 2. Both satisfy "never deploy red code".

**Post-deploy smoke test (charter: mandatory).** A job in `cd.yml` that, with generous timeout and
retry/backoff (Render cold start and build time are minutes, not seconds):
1. waits for backend `GET /health` → `200` and expected JSON;
2. checks frontend `/` (following its redirect to `/login`) and `/login` → `200`;
3. runs the read-only Playwright subset against production (login page renders, no console errors);
4. fails the run (→ GitHub notification) if any step fails.

### 8.2 Configuration reproducibility (charter: "production env reproducible and documented")
- Add `backend/.env.example` and `frontend/.env.example` — every variable, safe placeholder values, a comment on each, and which ones are required vs. optional. (None exist today.)
- A unit test loads `Settings` from `backend/.env.example` and fails if `config.py` gains a variable that the example does not document (I-6).
- `README` "Local Development" and this doc link to them. The existing README step "Add backend and frontend env values" becomes concrete.

### 8.3 Provider canary (I-1)
Weekly (and on demand) workflow: for each configured provider, call its **model-list endpoint** (no
tokens consumed) and assert that every model ID in `config.py` / `_MODEL_TIER_MAP` still exists.
On failure, the run goes red and I get notified **before** users hit a 404. This directly replaces the
manual checklist line *"OpenRouter model IDs are currently active (no 404)"* in the v4/v5 readiness
checklists.

### 8.4 Rollback (charter: "each release has a rollback path")
| Failure | Rollback |
|---|---|
| Bad code deploy | **Normal route (rehearsed, ~7 min):** `git revert -m 1 <merge-commit>` on the branch → PR → merge; CI + `cd.yml` redeploy the previous behaviour and smoke-test it. **Emergency route (outage only):** redeploy the previous build from the Render dashboard; faster, but skips CI and leaves `main` out of step with what runs, so follow it with the revert PR. |
| Bad env var | Revert the variable in Render; env changes are documented against `.env.example`. |
| Provider/model retired | Env-only fix (`LLM_*_MODEL_*` are already env-overridable except the OpenRouter tier map — see R-2). |
| Bad data/schema change | **Not covered** — see R-3. |

### 8.5 Observability tie-in
Sentry release is the commit SHA (`RENDER_GIT_COMMIT`, unless `SENTRY_RELEASE` is set) so every issue is attributable to a release (the setting already exists in `config.py`). Optional, low effort; included because it makes rollback decisions faster.

---

## 9. Phased implementation plan

Order is deliberate: **tests first, each proven locally; then CI runs the same commands; then CD.**
Each phase has an exit criterion and is only checked off when it is demonstrably true.

### Phase 0 — Ground rules & public-repo hygiene
- [x] Run `gitleaks` on **full git history**; confirm no secret ever committed — *done 2026-12-11: 5 findings, all placeholder `Bearer` tokens (≤17 chars) in old `steps.md` curl examples; no env/key/cert files in any commit or branch tip*
- [x] Confirm `.gitignore` covers `.env*`, `*.pem` — *confirmed; also fixed: root `.gitignore` explicitly ignored `.env.example`, replaced with `!.env.example` (root and `frontend/`)*
- [x] Add `backend/.env.example`, `frontend/.env.example` — *written; backend example covers every `Settings` field in `config.py` (checked by script); no real values*
- [x] Decide D-1…D-4 (§11) — D-1, D-4 assumed; D-2, D-3 confirmed in the Render dashboard; D-6 (canonical repo) decided
- **Exit:** scan clean ✅; examples documented ✅; decisions recorded ✅. Remaining small item: confirm Render is linked to `sonalsh250/idea-vault` and the frontend service is also Docker (before Phase 6). Changes are **uncommitted** pending owner's go-ahead.

### Phase 1 — Backend test foundation + unit tests
- [x] `pytest`, `pytest-asyncio`, `pytest-cov`, `hypothesis`, `ruff` in `backend/requirements-dev.txt`; config in `backend/pyproject.toml`
- [x] `backend/tests/` skeleton, `conftest.py` (env isolation from `.env.example` + dummy secrets; network guard), `tests/fakes.py` (`FakeLLM`, error/response builders), `fake_llm` + `fake_embedding` fixtures
- [x] Move manual smoke scripts to `backend/scripts/manual/` (+ README; run paths updated)
- [x] Unit tests per §5.2 + classifier parsing/fallback tests; `.env.example` sync test — 8 test modules
- [x] Record **coverage baseline** — see §13.1
- **Exit:** ✅ `pytest` green in ~3 s with no Docker services, no network, no keys (175 passed, 3 known-bug xfails). `ruff check` + `ruff format --check` clean **on `tests/`**; the existing app code has 24 ruff findings (14 long lines, 8 late imports, 1 undefined name, 1 unused import) — left untouched, decision deferred to Phase 5 (see F-4).
- **How to run** (Python 3.12): `cd backend && pip install -r requirements-dev.txt && pytest`. Without a local Python 3.12, run inside the backend image:
  `docker run --rm -v "$PWD/backend":/app -w /app idea-vault-backend sh -c "pip install -q -r requirements-dev.txt && pytest"`
- **Note:** the guardrail table in `tests/unit/test_guardrails.py` (18 code requests + 13 idea conversations) is rebuilt from the rules and examples in `intent_classifier.py` / `steps_v5.md`; the original 31 sentences mentioned in `steps_v5.md` are not in the repo.

### Phase 2 — Backend integration & security tests
- [x] Test databases: `docker-compose.test.yml` (throwaway Postgres 16, Redis 7, Mongo 7 on their own network, no published ports, no env files) + a `tests` runner service. **Changed from the plan's testcontainers**: the suite runs inside a container locally, and testcontainers would need Docker-in-Docker; compose gives one command that works the same in CI.
- [x] Fixtures in `tests/integration/conftest.py`: per-test empty databases, `make_user` (real register → captured verification link → login), `alice`/`bob`, captured email `outbox`, faked Cloudinary, fake LLM + embeddings always on; network guard allows only private/Docker-network hosts
- [x] Auth flow (17 tests), isolation matrix (11 attack routes + listing/search, cross-user collection filing, agent proposals, no-token access), ideas/tasks/collections CRUD (11), uploads (5), chat + agent (10: guardrail with zero LLM calls, 21st-message limit, user-scoped RAG context, outage → error event, per-user session memory, propose → reject/accept → re-embed)
- [x] Bugs found are logged in `bugs.md`, not fixed until approved → **BUG-006** (open)
- **Exit:** ✅ full suite **254 passed, 1 xfail (BUG-006)** in ~40 s (after the BUG-006 fix: **255 passed, 0 xfail**); isolation matrix covers every ideas/tasks/collections/agent route and **all attacks were refused with Alice's data unchanged**. Without the test databases, plain `pytest` runs the 197 unit tests and skips the 58 integration tests.
- **How to run:** `docker compose -f docker-compose.test.yml run --rm tests` (everything) · `PYTEST_ARGS="-q tests/integration" docker compose -f docker-compose.test.yml run --rm tests` (just integration) · `docker compose -f docker-compose.test.yml down -v` (clean up).

### Phase 3 — Frontend unit/component tests
- [x] Vitest 4 + Testing Library + jsdom + v8 coverage (dev-only); `npm test`, `npm run test:watch`, `npm run test:coverage`. Setup follows the Next.js 16 bundled Vitest guide; the `@/` alias uses Vite's built-in `resolve.tsconfigPaths` instead of an extra plugin. **Vitest 4, not 5:** v5 requires Node 22+ type definitions, while this app runs on Node 20 (Dockerfile) and pins `@types/node` 20; jest-dom is pinned to v6 for the same reason.
- [x] Tests per §6.1 — 73 tests in 7 files: `middleware.ts` (18: valid/expired/forged/`alg:none` tokens, silent refresh + cookie flags, backend down, redirects, matcher via `unstable_doesMiddlewareMatch`), BFF auth routes (12: httpOnly cookies, no tokens in bodies, error pass-through, logout clears cookies even if backend is down), `lib/server-api.ts` (9: one refresh, one retry, no loop, single refresh under concurrency), `lib/api.ts` (5: same for the browser axios client, redirect to `/login?error=session_expired`), DiffView/ProposalCard (8: no double-apply, stays actionable on failure), login/signup forms (11: validation, backend messages incl. the 72-byte limit), chat window (9: SSE split across chunks, malformed events skipped, session reuse, 429/401/error states, agent proposals, Stop keeps the partial answer, per-user history)
- [x] Bugs found are logged in `bugs.md`, not fixed until approved → **BUG-007** (open)
- **Exit:** ✅ `npm test` green: **71 passed, 2 expected-fail (BUG-007)** in ~3 s (after the BUG-007 fix: **87 passed, 0 expected-fail**), no backend, no Docker, no network. `tsc --noEmit` and `eslint` clean.
- **Notes:** Next.js 16 deprecates the `middleware.ts` file name in favour of `proxy.ts` (codemod: `npx @next/codemod@canary middleware-to-proxy .`). It still works; renaming is a small follow-up, not a bug. In jsdom, an aborted fetch's `DOMException` is not `instanceof Error` (different JS realm), so the chat Stop test uses a same-realm `Error` named `AbortError`, matching real browsers.

### Phase 4 — E2E journeys
- [x] `docker-compose.e2e.yml`: throwaway Postgres/Redis/Mongo + backend + frontend built from their Dockerfiles; no env files; backend internet blocked via a dead proxy (verified: outgoing calls fail in ~0.02 s)
- [x] Playwright (`@playwright/test`, Chromium) runs on the host against `http://localhost:3100`; `npm run test:e2e`
- [x] Four journeys (§6.2): sign up → verify (link from backend log) → log in → log out, plus the logged-out redirect; create → edit → add/remove task → delete with confirmation; silent session renewal after the access cookie disappears; agent proposal Accept/Reject on `/dashboard/agent-preview`
- [x] Console-error guard on every journey — proven to fail a deliberate `console.error` probe
- [x] Read-only `@smoke` subset (`npm run test:smoke`): login page loads cleanly, dashboard is protected. With `E2E_BASE_URL` set (a real deployment) only smoke runs; the journeys skip themselves so they can never create data on a live site
- **Exit:** ✅ 4 journeys + 2 smoke pass in ~7 s; **12/12 across 3 back-to-back runs**; `tsc` + `eslint` clean; no new bugs found.
- **Notes:** each journey starts from clean rate-limit counters on the throwaway Redis (the app's brute-force limit of 5 per IP per 15 min otherwise trips on repeated local runs; the limiter stays active within a journey). The Playwright browser cache (~590 MB: Chromium + headless shell + ffmpeg) lives outside the repo and can be deleted; `npx playwright install chromium` restores it.
- **How to run:** `docker compose -f docker-compose.e2e.yml up -d --build --wait` → `cd frontend && npm run test:e2e` → `docker compose -f docker-compose.e2e.yml down -v`.

### Phase 5 — CI
- [x] `ci.yml`: five parallel jobs: **Backend** (ruff + unit + integration tests on throwaway Postgres/Redis/Mongo, coverage), **Frontend** (lint, `tsc`, Vitest with coverage), **End-to-end** (Playwright on `docker-compose.e2e.yml`), **Secret scan** (gitleaks, full history), **Dependency audit** (pip-audit + npm audit; blocking since BUG-008 was fixed). Runs on PRs into `main`, on pushes to `main` (needed for Render's "deploy after CI passes"), and by hand. Branch pushes without a PR do not run CI. Earlier every job ran twice on a PR (once for the push, once for the PR), so that trigger was removed.
- [x] `codeql.yml` (Python + JavaScript/TypeScript) and `dependabot.yml` (pip, npm, GitHub Actions; weekly). The first run opened 10 PRs, because only minor/patch updates were grouped and each major update got its own PR. Now majors are grouped too, so there are at most two PRs per ecosystem a week, and `@types/node` majors are ignored so the types always match the Node version we run (now 24; see R-9).
- [x] Branch protection on `main` (ruleset `protect-main`): PR required (0 approvals, solo project), deletions and force pushes blocked, required checks **Backend, Frontend, End-to-end, Secret scan**. Verified through the GitHub API.
- [x] Coverage-must-not-drop gate: backend `--cov-fail-under=67`, frontend Vitest thresholds (statements 36 / branches 31 / functions 26 / lines 37). README CI + CodeQL badges.
- [x] Coverage badge **skipped**: it needs a third-party service. The gate already fails CI on a drop, and the number is printed in every CI log (justification rule, §1).
- **Exit:** ✅ First full run green on 2026-12-12 in **4 min 8 s** wall-clock. Gate proven: a throwaway branch with one deliberately wrong assertion turned **Backend red** while the other required jobs stayed green; the branch was then deleted.
- **Notes:**
  - The first CI run failed in Frontend: jsdom 31 needs Node 22+, and CI uses Node 20 (the Dockerfile's version), so 4 test files never started. Fixed by pinning jsdom `^29.1.1`, verified in a `node:20-alpine` container.
  - App-code lint: CI runs `ruff check app --select F` (real errors only); the 24 style findings from Phase 1 stay out of scope. Two React lint rules (`set-state-in-effect`, `static-components`) were set to *warn* for 11 existing findings. *Done:* all 11 fixed and both rules back to *error* (this found BUG-010).
  - The dependency audit found real advisories, logged as **BUG-008**. It was warn-only until the fix; it is now **fixed** and the audit is a real gate (fails on any vulnerable Python package or high/critical npm advisory). 5 moderate, build-time-only advisories in Sentry's build plugin remain until the Sentry 11 upgrade. The job is not yet in the ruleset's required checks; add it there if a failing audit should block merging.
  - A CI run failed once because the frontend build could not download a Google font (**BUG-009**). Fixed: fonts are now files in the repo, so builds never need the internet for fonts.
  - Next.js 16.5 added a lint rule (`no-location-assign-relative-destination`) that flags 3 deliberate full-page redirects (two to the backend's Google sign-in, one outside React). Each now has an inline comment giving the reason. Accepted warnings left: 9 × `<img>` instead of `next/image` (user uploads and avatars from external hosts; a performance change, not a fix) and 2 informational notes about react-hook-form.

### Phase 6 — CD, smoke, rollback
- [x] Choose trigger (D-2): **deploy hooks called from `cd.yml`** (Render Auto-Deploy Off). Both services re-linked to `sonalsh250/idea-vault` first (they still pointed at the repo's old name, so merges had stopped deploying). "After CI Checks Pass" was tried first and failed; see D-2.
- [x] Post-deploy smoke job (§8.1) — proven on real merges: deploy both services, deploy one, skip both, and red when a deploy never goes live
- [x] `SENTRY_RELEASE` from the commit SHA: the backend falls back to `RENDER_GIT_COMMIT` (set by Render on every deploy); the Sentry Node SDK reads the same variable on the frontend server
- [x] **Rehearse a rollback** once and record the time it took here — done 2026-12-13, **about 7 minutes** from decision to the old version serving users:

  | Step (UTC) | Time | Elapsed |
  |---|---|---|
  | Released "bad" `0.1.1` (merge `752e5fd`), live through CD | — | — |
  | Decided to roll back | 06:53:40 | 0:00 |
  | Revert committed and pushed (`89390b3`) | 06:53:47 | 0:07 |
  | PR merged after its CI went green (`f6679c5`) | 06:57:16 | 3:36 |
  | Live backend `/health` back on `0.1.0` | 07:00:54 (±15 s polling) | ~7:14 |
  | CD run green (smoke passed on the rolled-back site) | run took 1 min 44 s | — |

  Most of the time is CI running twice (on the PR, then on `main`); the Render build itself took about a minute. Exact CD finish time not recorded (GitHub API rate limit hit while polling).
- **Exit:** ✅ merge to `main` → deploys → smoke passes, with no dashboard visit; rollback rehearsed. **Phase 6 complete (2026-12-13).**
- **How the smoke job knows a deploy is live:** Render does not report deploys back to GitHub, so both services now say which commit they run: backend `GET /health` and frontend `GET /api/health` return `"commit"` (from `RENDER_GIT_COMMIT`, or `"unknown"` locally). `cd.yml` runs after CI passes on a push to `main`. For each service, `.github/scripts/needs-deploy.sh` compares the running commit with the merged one; if the service's folder changed (or the running commit can't be proven), the workflow calls that service's deploy hook with `&ref=<sha>` so Render builds exactly that commit. It then waits until each service reports the commit (`.github/scripts/wait-for-deploy.sh`, 25 min limit for slow free-tier builds), checks `/health`, `/` and `/login`, and runs the read-only `@smoke` Playwright tests against the live site. It refuses to deploy a commit that is no longer the newest on `main`, so re-running an old run can never roll the site back by accident.
- **Needs:** repository variables `BACKEND_URL` and `FRONTEND_URL` (public addresses), and repository secrets `RENDER_DEPLOY_HOOK_BACKEND` and `RENDER_DEPLOY_HOOK_FRONTEND` (anyone holding a hook URL can trigger a deploy).

### Phase 7 — AI evals & provider canary
- [ ] Shared eval setup (runner, deterministic + live modes, baselines, report) — built once, see §5.5 and D-8
- [ ] One eval suite per existing AI feature, in the §5.5 order (intent + guardrails first)
- [ ] Golden dataset v1 + deterministic eval in CI
- [ ] `evals.yml`: scheduled live eval + provider canary (needs repo secrets)
- **Exit:** first live baseline recorded; canary proven to go red when a model ID is made invalid.

### Phase 8 — Optional (only if time and justified)
- [ ] `schemathesis` fuzzing against the OpenAPI schema to assert "no 500 on malformed input" (charter: *validate every field at API boundary*). Skip if Phase 2 already shows no 5xx class bugs.

---

## 10. Charter traceability

| Charter rule | Where this plan satisfies it |
|---|---|
| Security first; enforce user isolation at query layer | §5.3 isolation matrix; gitleaks + CodeQL + audits (§7) |
| Never hardcode secrets; env vars / secret managers | §7 no prod secrets in CI; GitHub secrets only for deploy/evals; §8.2 `.env.example` |
| Store tokens in httpOnly cookies | §5.3 auth cookie test; §6.1 BFF cookie-flag test |
| Keep CORS minimal and explicit | §5.2 config test; Phase 0 review |
| Validate every field at API boundary | §5.2 schema tests; Phase 8 fuzzing |
| Avoid verbose internal errors in client responses | §5.3 "all providers fail → controlled error, no trace" |
| Correctness: no silent failure paths | §5.2 failover tests; §8.3 canary; Sentry release tagging |
| Reliability: graceful degradation | §5.2/§5.3 failover + rate-limit tests |
| Every critical flow has at least smoke coverage | §6.2 E2E + §8.1 post-deploy smoke |
| Regressions get tests that would have caught them | §1.1 incident table; §5.5 production misroutes → dataset rows |
| Validate auth, permissions, rate-limit behaviour explicitly | §5.3 |
| Production env reproducible and documented | §8.2 |
| Small, reviewable increments | §9 phases; PR-gated `main` |
| Each release has a rollback path | §8.4, rehearsed in Phase 6 |
| Post-deploy smoke checks mandatory | §8.1 |
| Observability: log decision points | §5.3 asserts intent/tier/fallback logs are emitted |

---

## 11. Decisions and assumptions

| ID | Question | Current assumption | Status |
|---|---|---|---|
| D-1 | Repo public? | **Yes** (stated: repo will be made public). Unlocks free branch protection and CodeQL. | ✅ assumed |
| D-2 | Deploy trigger: Render `checksPass` vs. deploy hooks | **Changed to deploy hooks (2026-12-13).** "After CI Checks Pass" was set first, but Render waits for *every* check on the commit, and the post-deploy smoke job is itself a check on that commit while it waits for the deploy: each waited for the other, and the first merge never deployed. Now Auto-Deploy is Off and `cd.yml` calls each service's deploy hook (with `ref=<sha>`) after CI passes. Same rule: red code never deploys. | ✅ changed 2026-12-13 |
| D-3 | Render services use Dockerfile or native runtime? | **Docker** — the backend service shows a "Docker" badge on the free plan (Render dashboard, 2026-12-11). So the CI `docker` job builds the exact artifact Render builds. Frontend service not yet checked. | ✅ backend confirmed |
| D-6 | Which GitHub repo is canonical? | **`sonalsh250/idea-vault`** (owner-confirmed; previously `ml-guppy-lab/idea-vault`). CI workflows and branch protection live here. The Render backend page still showed `ml-guppy-lab/idea-vault` on 2026-12-11, so confirm Render is re-linked to `sonalsh250/idea-vault` before Phase 6. | ✅ decided · ⏳ verify Render link |
| D-7 | Observed Render facts | All 30 past deploys have trigger **"Manual"** (auto-deploy is off); deploys take ~1–4 min; the free plan shows a **Rollback** button on earlier deploys, so one-click rollback exists (§8.4). | ✅ |
| D-8 | How are AI features evaluated, now and as more are added? | **One shared eval setup, one suite per AI feature.** Phase 7 builds the runner, modes, baselines and report once; each AI feature (existing ones first, then every new agent or AI feature) adds only its own golden dataset, scorers and baseline. No AI feature ships without its suite. Details in §5.5. | ✅ decided 2026-12-13 (owner) |
| D-4 | Is `dev` kept as an integration branch? | Yes (per README); CI runs on both `dev` and `main` | ✅ assumed |

---

## 12. Risks and known gaps (stated honestly)

| ID | Risk / gap | Mitigation / decision |
|---|---|---|
| R-1 | Atlas `$vectorSearch` can't be tested on a plain Mongo container | Test boundary + ranking; real behaviour only via manual script/canary. Accepted. |
| R-2 | OpenRouter tier models live in code (`_MODEL_TIER_MAP`), so a retirement needs a deploy, not just an env change | Canary detects early; consider making them env-overridable as a small separate change. |
| R-3 | No migration tool; schema is created via `create_all`. A rollback cannot undo a schema change | Add Alembic at the first destructive schema change. Until then, schema changes must be additive. |
| R-4 | Free-tier LLM flakiness makes live evals non-deterministic | Live evals are non-blocking; deterministic layer gates PRs. |
| R-5 | CI minutes if the repo stays private | Resolved: the repo is public, so GitHub Actions minutes are free. (For reference, a full run uses ~9.2 job-minutes.) |
| R-9 | Node 20 (used by the frontend Dockerfile and CI) is past end-of-life | **Resolved 2026-12-12:** Dockerfile, CI and `@types/node` moved to **Node 24** LTS (supported to April 2028). The Node-22-only Dependabot ignores were removed, so vitest/jsdom majors come through again. |
| R-6 | Render deploy takes minutes and the free service cold-starts | Smoke test uses long timeout + backoff; keep-alive cron already in place. |
| R-8 | With "After CI Checks Pass", Render deploys only when it *detects* CI checks on the commit and they pass (skipped/neutral count as passing). A commit that triggers **no** check will not deploy | **Resolved 2026-12-13:** no longer applies; deploys now go through deploy hooks from `cd.yml` (see D-2). Originally: do not path-filter the required CI workflow away entirely; verify behaviour on the first real deploy in Phase 6. Source: Render changelog (see §15). |
| R-10 | Most backend dependencies have no upper version limit (`>=` only), so a new major release reaches production in the next build without any pull request. Code that only runs in production (Sentry and Langfuse start only when their keys are set) is not exercised by CI, so a breaking change there shows up as a failed deploy. This is how **BUG-011** happened | Sentry is now capped (`<4`) and started in a test. Still open: cap or lock the rest (e.g. a pinned lock file updated by Dependabot), and start Langfuse in a test the same way. Render keeps the previous version when a deploy fails, and `cd.yml` turns red, so the impact is a blocked deploy, not an outage. |
| R-7 | Tests that need Docker will not run on a machine without Docker | Plain `pytest` skips the integration tests automatically; `npm test` works without Docker. |

---

### 12.1 Bugs found by the tests (open)

> The plain-language, owner-reviewed log is [`bugs.md`](./bugs.md) (IDs `BUG-00X`). Mapping:
> F-1 = BUG-001, F-4 = BUG-002, F-2 = BUG-003, F-3 = BUG-004. New bugs are logged in `bugs.md` first.
>
> **Status 2026-12-11:** F-1…F-4 are **fixed and verified end to end**; their strict-xfail tests became
> normal regression tests. **BUG-005** (login rate limit bypassable via a spoofed `X-Forwarded-For`
> header) was found during that verification and is now **fixed** too (per-account limit). The table below is kept as the record.
> Follow-up before Phase 6: verify Render's proxy headers on the live site so the per-IP layer can use the real client IP.

Each is pinned by a test so it cannot be forgotten: the three `xfail(strict=True)` tests will **fail the
suite** the moment the bug is fixed, which is the signal to turn them into normal tests.

| ID | Where | Bug | Impact | Pinned by |
|---|---|---|---|---|
| F-1 | `schemas/user.py` + `bcrypt>=5` | Passwords > 72 bytes make bcrypt raise `ValueError`; no schema caps password length | Signup / reset / change-password / login with a long password → **500** instead of a 422 | `test_schemas.py::test_overlong_password_is_rejected_at_the_api_boundary` |
| F-2 | `core/config.py` `ALLOWED_ORIGINS` | Comment says comma-separated works "from env"; pydantic-settings JSON-decodes env lists first → `SettingsError` | App **fails to start** if someone sets the comma form on Render (JSON form works; production uses JSON today) | `test_config_and_db_url.py::test_allowed_origins_comma_string_from_environment` |
| F-3 | `ai/query_decomposer._split_query` | `re.split` with a capturing group keeps the connective, so "and also" becomes its own sub-query | Extra classifier call per compound query; a junk sub-query merged into context | `test_ranking_and_splitting.py::test_split_on_explicit_connective_does_not_keep_the_connective` |
| F-4 | `api/auth.py:641` (verify-email error handler) | Uses `logger`, which is never defined in that module (ruff F821) | Any unexpected error during email verification raises `NameError` inside the handler: **no Sentry event**, raw 500 | ruff (`F821`); integration test planned in Phase 2 |

## 13. Progress log

*Updated at the end of every implementation step. Newest first.*

| Date | Phase | Change | Result / evidence |
|---|---|---|---|
| 2026-12-13 | 6 | **Phase 6 complete**: skip path + rollback rehearsal | Merge `94e4351`: CD skipped both deploys and went green in 44 s. Rehearsal: released `0.1.1`, then reverted it through the normal PR path; live back on `0.1.0` about **7 min** after deciding to roll back, CD green. Emergency route (Render dashboard redeploy) documented in §8.4. Files uncommitted. |
| 2026-12-13 | 6 | Backend deployed by the pipeline | Merge `20b9b08`: CD deployed only the backend (frontend skipped as unchanged); backend came up with the BUG-011 fix in ~1 min. The run then went red on **my own check**: `/` answers 307 (redirect to `/dashboard` → `/login`), and the check expected 200 without following redirects. Fixed to follow redirects and require 200 on the final page; verified against the live site, and a missing page still fails. Files uncommitted. |
| 2026-12-13 | 6 | First real deploy; fixed BUG-011 (owner-approved) | Deploy hooks worked: the frontend deployed `eccde0e` and passed `@smoke` live. The backend crashed on start: Sentry 3.0 removed `send_default_pii` and the open `>=2.0.0` range let 3.1.0 in (**BUG-011**). Render kept the old backend running, so no outage. Fixed: `data_collection` with every private category off, `sentry-sdk>=3.1,<4`, Sentry start-up test with a fake DSN (fails on the old code). Backend **265 passed**; image built from scratch starts Sentry. New risk R-10 (open-ended versions). Files uncommitted. |
| 2026-12-13 | 6 | Switched to deploy hooks | First merge after Phase 6 (`f8863c6`) did not deploy: Render's "After CI Checks Pass" waited on the smoke job, which waited on Render. `cd.yml` now triggers deploys itself through deploy hooks, only for services whose folder changed, pinned to the merged commit, never older than `main`. `needs-deploy.sh` checked in 8 cases and the deploy step against a fake hook server. Files uncommitted. |
| 2026-12-13 | 6 | Deploy gate + post-deploy smoke | Render re-linked to `sonalsh250/idea-vault` (the live site was 28 commits behind) and gated on CI. `/health` and new `/api/health` report the running commit; Sentry release falls back to it. `cd.yml` + `wait-for-deploy.sh` (6 cases checked against a local fake). Backend **261 passed**, frontend **98 passed**; `@smoke` passes against the live site. Not yet proven after a real merge. Files uncommitted. |
| 2026-12-12 | — | Housekeeping | Node 20 → 24 (Dockerfile, CI, types). `middleware.ts` → `proxy.ts` (Next 16 convention; the deprecation notice is gone). 11 React lint findings fixed and both rules back to *error*; this found and fixed **BUG-010**. Unused `POST /api/auth/session` removed (one less cookie-setting route). Frontend **94 passed**, coverage 36 % → 45 % (floors raised); E2E **6 passed** on Node 24 images. Files uncommitted. |
| 2026-12-12 | 5 | Fixed BUG-008 and BUG-009 (owner-approved) | BUG-008: python-jose → PyJWT (old tokens still accepted, tested); next-auth removed; shadcn → dev; next 16.5.1, Sentry 10.78, axios 1.22, zod 4.6.7. Audits: backend 3 → 0, frontend 32 → 5 moderate (build-time only); audit job now blocking. BUG-009: fonts bundled via `next/font/local`, build passes with the internet blocked. Backend **256 passed**, frontend **89 passed**, E2E **6 passed** on rebuilt images. Files uncommitted. |
| 2026-12-12 | 5 | CI, CodeQL, Dependabot, branch protection | All required jobs green in 4 min 8 s. Gate proven with a throwaway broken-test branch (Backend red, then branch deleted). `main` protected by ruleset `protect-main`, verified through the GitHub API. jsdom pinned to 29 for Node 20. **BUG-008** (dependency advisories) logged, open; audit job report-only. |
| 2026-12-12 | 4 | End-to-end journeys (Playwright) | `docker-compose.e2e.yml` + 4 journeys + 2 read-only smoke checks, all passing (~7 s), stable 12/12 over 3 runs; console-error guard proven. No new bugs. Files uncommitted. |
| 2026-12-12 | 3 | Fixed BUG-007 in code (owner-approved) | Shared guard `lib/same-site.ts` (JSON-only + same-origin) on login, session and oauth-token routes. Frontend suite **87 passed, 0 expected-fail**; the 4 cross-site tests fail on the old code. `tsc` + `eslint` clean. Verified end to end on the running app: cross-site requests `200 + cookie → 415, no cookie`; JSON from another site `403`; own login still `200`. Files uncommitted. |
| 2026-12-12 | 3 | Frontend unit/component tests | Vitest 4 + Testing Library; 73 tests (71 pass, 2 expected-fail pin **BUG-007**: cookie-setting BFF routes accept cross-site form posts). Coverage 35 % overall, critical auth paths 97–100 %. `tsc` + `eslint` clean. Files uncommitted. |
| 2026-12-11 | 2 | Fixed BUG-006 (owner-approved) | `reset_password` now revokes all of the user's refresh tokens in the same transaction. Reproduced and re-verified end to end on the local stack (old session `200 → 401`). Test fails on old code, passes on new. Full suite **255 passed, 0 xfail**. Files uncommitted. |
| 2026-12-11 | 2 | Backend integration & security tests | `docker-compose.test.yml` + 58 integration tests against real Postgres/Redis/Mongo. Full suite **254 passed, 1 xfail**, ~40 s, combined coverage **68 %** (API routes 75–96 %, `rate_limit` 100 %). Isolation matrix: all attacks refused. Found **BUG-006** (password reset keeps old sessions) — logged, open. Files uncommitted. |
| 2026-12-11 | 1 | Fixed BUG-005 (owner chose per-account limit) | Failed logins counted per email (SHA-256 key, unknown emails counted, reset on success); per-IP layer kept. Verified end to end through the real BFF with spoofed IPs (`401×5 → 429`, was `401×7`). 6 new tests (4 fail on old code). Suite **197 passed**. Residual: credential stuffing with spoofed IPs needs Render proxy-chain check (before Phase 6). Files uncommitted. |
| 2026-12-11 | 1 | Fixed BUG-001…004 (owner-approved) | Each reproduced on the running local stack first, then fixed and re-verified end to end (before/after tables in `bugs.md`). Suite: **191 passed, 0 xfail**, coverage 44 % (now also imports `app.main`). New: BUG-005 logged, open. `requirements.txt`: `pydantic-settings>=2.7.0`. Files uncommitted. |
| 2026-12-11 | 1 | Backend unit-test foundation | 175 passed, 3 xfail (known bugs F-1…F-3), ~3 s, coverage baseline 30 %. 4 real bugs found (§12.1); **none fixed yet — awaiting owner decision**. Files uncommitted. |
| 2026-12-11 | 0 | History scan, ignore-rule fix, `.env.example` files | gitleaks (Docker image, redacted): 152 commits scanned, 5 false-positive findings, 0 real secrets. Files uncommitted. |
| 2026-12-11 | — | Document created; plan reviewed against code and charter | No implementation yet |

### 13.1 Measured baselines *(filled in as they are known)*
| Metric | Value | Date |
|---|---|---|
| Backend coverage baseline (unit only, line+branch) | **30 %** total. Well-covered: `intent_classifier` 98 %, `schemas/idea` 98 %, `config` 96 %, `llm_client` 84 %, `schemas/agent` 86 %. 0 % by design until Phase 2: `api/*`, `main.py`, `rag_service`, `rate_limit`, DB layers | 2026-12-11 |
| Backend coverage, unit + integration | **68 %** total (from 44 % unit-only). Lowest: `auth.py` 46 % (Google OAuth flow untested), `profile.py` 49 %, `session_service` 50 % (rolling summary path) | 2026-12-11 |
| Frontend coverage after housekeeping | **44.8 %** statements, 45.9 % lines (from 35 %). Floors raised to 44 / 40 / 36 / 45 | 2026-12-12 |
| Frontend coverage baseline | **35 %** overall (statements). Critical paths: `middleware.ts` 100 %, `lib/server-api.ts` 100 %, `lib/api.ts` 97 %, auth BFF routes 95–100 %, `DiffView` 100 %. Untested so far: the thin ideas/tasks/profile proxy routes and most page components | 2026-12-12 |
| CI wall-clock (green run) | **4 min 8 s** (jobs in parallel: End-to-end 245 s, Backend 155 s, Frontend 114 s, Dependency audit 29 s, Secret scan 8 s) | 2026-12-12 |
| Rollback rehearsal time | — | — |
| Live intent-eval accuracy (v1) | — | — |

---

## 14. How to talk about this (interview framing)

Say only what is true and measured; fill the numbers from §13.1.

- **"I wrote the tests where the risk is."** Authorisation isolation, LLM failover, and the auth-refresh path — chosen from my own incident history, not to hit a coverage number.
- **"I test AI behaviour, not just AI plumbing."** A golden dataset for intent routing, grown from real production misroutes, with a deterministic gate in CI and a scheduled live evaluation.
- **"Releases are gated and verified."** Merge to `main` → CI → deploy → automated smoke test; rollback rehearsed and timed.
- **"I knew what not to build."** §2.2 — no staging cluster, no load tests, no mutation testing — each with a reason tied to a free-tier solo project.
- **"Reproducible by a stranger."** `.env.example`, one-command test runs, CI badges on a public repo.

---

## 15. Sources checked while writing this plan

- Render — CI-gated auto-deploy ("After CI Checks Pass" / `checksPass`): [Skip auto-deploying if CI checks fail](https://render.com/changelog/skip-auto-deploying-if-ci-checks-fail) · [Continuous deployment guide](https://render.com/articles/how-to-implement-continuous-deployment-in-your-development-workflow)
  *Not confirmed by these sources: availability on the free plan → D-2.*
- GitHub — Actions free usage (public free; private monthly allowance): [How use of GitHub Actions is measured](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
- GitHub — protected branches availability by plan: [About protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)
- LLM testing practice (offline golden datasets, mock the provider at the boundary, feed production failures back into the dataset, CI gating): [LangChain — How to Test LLMs and AI Agents](https://www.langchain.com/resources/llm-testing) · [MLflow — LLM Test Automation](https://mlflow.org/articles/llm-test-automation/)
  *These are vendor/community articles, used for general direction only; dataset size is a judgement call, not a standard.*
- Project-internal: `Readme/engineering_quality_charter.md`, `Readme/v4_readiness_checklist.md`, `Readme/v5_readiness_checklist.md`, `Readme/steps_v5.md`.

# Idea Vault — How it is tested and shipped

What we built to test, integrate, deploy and verify Idea Vault, **why** each piece exists, and the
**issues we hit** on the way. Governed by [`engineering_quality_charter.md`](./engineering_quality_charter.md).

- Bug details live only in [`bugs.md`](./bugs.md); this document links to them by ID.
- The original plan, every phase checklist, the full day-by-day log and resolved risks are kept in
  [`pipeline-history.md`](./pipeline-history.md).
- Commands for running everything: [`CLAUDE.md`](../CLAUDE.md#how-to-run-things).

| | |
|---|---|
| **Status** | Phases 0–6 done (tests, CI, CD, rollback); AI providers and embeddings fixed (BUG-013). **Next: Phase 7 — AI evals**, starting with "Before the evals" in §7 |
| **Hard constraint** | Everything is **free**: free GitHub Actions (public repo), free Render plan, no paid services |
| **Last updated** | 2026-12-15 |

---

## 1. The pipeline at a glance

```
branch ──PR──► CI on the PR  ──(required checks green)──► merge to main
                                                              │
                                              CI again on main│ (+ CodeQL)
                                                              ▼ green
                         cd.yml: deploy changed services ─► wait until live ─► smoke tests on the live site
                                                                                 │
                                                                     red → GitHub email → roll back (§3.6)
```

| Stage | Where | What runs | Blocks |
|---|---|---|---|
| Pull request | `ci.yml` | Backend, Frontend, End-to-end, Secret scan, Dependency audit | Merging (first four are required checks) |
| Pull request | `codeql.yml` | Security code scan (Python, TypeScript) | Nothing (findings appear in the Security tab) |
| Merge to `main` | `ci.yml` again | Same jobs on the merged code | `cd.yml` (only starts after a green run) |
| After CI on `main` | `cd.yml` | Deploy hooks → wait → live checks → `@smoke` Playwright | Nothing; a red run is the alarm |
| Every 10 min | `keepalive.yml` | Pings backend `/health`, retrying until it answers (wakes it if asleep) | — |
| Weekly | `dependabot.yml` | Grouped dependency PRs (pip, npm, GitHub Actions) | — |

**The justification rule.** Every control here answers *"which concrete risk or past incident does
this protect against?"* (§2). Things that fail that test are listed as deliberately not done.

---

## 2. Why: the risks it is built around

Real incidents from this project's history (`Readme/steps_*.md`, Sentry), not hypotheticals. Test
files refer to these IDs.

| # | What happened / what could go wrong | What protects against it now |
|---|---|---|
| I-1 | Free LLM model IDs get retired (OpenRouter `:free` → 404; Cerebras models removed); chat silently degrades | Failover unit tests; **daily provider canary** (`provider-check.yml`, BUG-013) |
| I-2 | In-process embedding model pushed Render over its memory limit | CI builds and starts the real Docker images (E2E job) |
| I-3 | Hosted Postgres closed idle connections | Test asserts `pool_pre_ping` |
| I-4 | Topic guardrail false positives and misses | Parametrised guardrail table; **golden-dataset eval in Phase 7** |
| I-5 | Hydration mismatch in the UI | Every E2E journey fails on any browser `console.error` |
| I-6 | Config drift between local, docs and Render | `.env.example` + a test that keeps it in sync with `config.py` |
| I-7 | Render free-tier cold start (~50 s) | Two independent keep-alive pingers (§3.7); smoke checks use long timeouts and retries |
| I-8 | Cross-user data access (highest-impact bug class) | Isolation matrix on every ideas/tasks/collections/agent route |
| I-9 | The AI agent must never write without approval | Write-gate tests: proposals only, reject has no side effects |

**Deliberately not doing** (each would be decoration for a solo, free-tier project): Kubernetes /
Terraform; a separate staging environment (burns the free instance hours); mutation testing or a
100 % coverage target; load testing (free hosts and LLM quotas make results meaningless);
visual-regression tests; full-UI E2E for every page; live LLM calls in PR checks (free-tier rate
limits would make PRs flaky); Alembic before the first destructive schema change (R-3); mypy strict.

---

## 3. What we built, area by area

### 3.1 Backend tests — 412 tests
**What.** `pytest` unit tests (no I/O) plus integration tests against real throwaway Postgres 16,
Redis 7 and Mongo 7 (`docker-compose.test.yml`). Only external boundaries are faked: LLM providers,
embeddings, Cloudinary, Resend. A network guard fails any test that tries to reach the internet.
Covered: password hashing and JWTs (expired, forged, `alg:none`), LLM failover (429, timeout, 5xx,
empty answer, all-fail), guardrails, ranking, config parsing, schemas; full auth flow; an
**isolation matrix** (user B attacks user A on every route, A's data must be unchanged); CRUD;
uploads (magic-byte checks); chat SSE, rate limit (21st message → 429 with zero LLM calls); agent
write-gate; Sentry start-up with a fake DSN.

**Why.** The riskiest code (user isolation, LLM routing/failover, auth) is all testable below the
UI, so most tests live here (testing pyramid).

**Issues we hit.**
- The tests found real bugs: **BUG-001** (long passwords → 500), **BUG-002** (error handler crashed
  itself), **BUG-003** (comma-separated `ALLOWED_ORIGINS` stopped start-up), **BUG-004** ("and also"
  split into its own query), **BUG-005** (login limit bypassable with a fake IP header), **BUG-006**
  (password reset kept old sessions). All fixed, each with a test that fails on the old code.
- Planned `testcontainers`, switched to Docker Compose: the suite runs inside a container, and
  testcontainers would need Docker-in-Docker.
- Atlas `$vectorSearch` cannot run on a plain Mongo container, so vector search is tested at its
  boundary only (R-1).
- 24 old style findings in app code (long lines, late imports) are left alone; CI checks app code
  for real errors only (`ruff --select F`) and tests fully.

### 3.2 Frontend tests — 107 tests
**What.** Vitest + Testing Library + jsdom: `proxy.ts` (auth gate, silent refresh, forged tokens),
BFF auth routes (httpOnly cookies, tokens never in response bodies), `lib/api.ts` and
`lib/server-api.ts` (one refresh, one retry, never a loop), agent `DiffView`/`ProposalCard`, forms,
chat streaming, dashboard, `/api/health`, and a guard that fonts are bundled.

**Why.** The BFF and its token handling are the front door; the README's security claims are now
enforced by tests.

**Issues we hit.**
- **BUG-007**: cookie-setting routes accepted cross-site form posts. Fixed with a same-site guard.
- **BUG-010**: switching collections quickly could show the wrong ideas, found when two React lint
  rules were moved back from *warn* to *error*. Fixed with the standard ignore-stale-response pattern.
- `middleware.ts` renamed to `proxy.ts` (Next.js 16 convention).
- jsdom quirk: an aborted fetch's `DOMException` is not `instanceof Error` (different realm), so the
  Stop test uses a same-realm error, matching real browsers.

### 3.3 End-to-end — 4 journeys + 2 smoke checks
**What.** Playwright against the whole app built from its Dockerfiles on throwaway databases
(`docker-compose.e2e.yml`, ports 3100/8100). The backend's outgoing internet goes to a dead proxy, so
no email, AI or image provider is ever called; the verification link is read from the backend log.
Journeys: sign up → verify → log in → log out; create → edit → tasks → delete; silent session
renewal; agent proposal Accept/Reject. Two read-only `@smoke` checks are reused against production.

**Why.** Proves the stack is wired together and catches UI console errors (I-5), with as few slow
tests as possible.

**Issues we hit.** Repeated local runs tripped the app's real login limit (5 per 15 min), so each
journey starts with clean rate-limit counters on the throwaway Redis; the limiter stays active within
a journey. With `E2E_BASE_URL` set, journeys skip themselves so they can never create data on a live
site.

### 3.4 CI and security scans
**What.** `ci.yml` runs five jobs in parallel on PRs into `main`, pushes to `main`, and by hand:
Backend (ruff + all tests, coverage floor), Frontend (lint, `tsc`, tests with coverage floors,
production build), End-to-end, Secret scan (gitleaks, full history), Dependency audit (pip-audit;
`npm audit` fails on high/critical). Plus CodeQL and weekly grouped Dependabot PRs. `main` is
protected by the ruleset `protect-main`: PR required, no force-push or deletion, required checks
Backend, Frontend, End-to-end, Secret scan. Coverage floors only ratchet up. Node 24 LTS everywhere.

**Why.** Every change is verified before it can reach `main`; the repo is public, so secret scanning
and dependency audits are mandatory.

**Issues we hit.**
- Every job ran twice per PR (push + PR triggers); push now runs on `main` only.
- jsdom 31 needed a newer Node than CI had; later the whole stack moved from Node 20 (end-of-life)
  to Node 24.
- **BUG-008**: the audit found known vulnerabilities (python-jose, next-auth and others). Fixed
  (PyJWT, old tokens still accepted); the audit became a blocking gate.
- **BUG-009**: a build failed because Google Fonts could not be downloaded. Fonts are now bundled.
- Dependabot opened 10 PRs at once; majors are now grouped too (at most two PRs per ecosystem a week).
- Gate proven with a deliberately broken test on a throwaway branch: Backend went red while the
  other jobs stayed green; the branch was then deleted.
- Coverage badge skipped: it needs a third-party service, and the gate already fails on a drop.

### 3.5 CD: deploy and post-deploy smoke
**What.** `cd.yml` runs only after CI is green on a push to `main`:
1. Refuses any commit that is no longer the newest on `main` (re-running an old run can never roll
   the site back by accident).
2. For each Render service, `.github/scripts/needs-deploy.sh` compares the commit it runs with the
   merged one; if its folder changed (or the running commit can't be proven), the workflow calls that
   service's **deploy hook with `ref=<sha>`**, so Render builds exactly that commit.
3. `.github/scripts/wait-for-deploy.sh` waits (up to 25 min) until each service reports the commit.
   Both report it: backend `GET /health` and frontend `GET /api/health` return `"commit"` from
   `RENDER_GIT_COMMIT`.
4. Checks `/health`, `/` (following its redirect to `/login`) and `/login`, then runs the `@smoke`
   Playwright tests against the live site. Any failure turns the run red and GitHub emails.

Needs repository variables `BACKEND_URL`, `FRONTEND_URL` and secrets `RENDER_DEPLOY_HOOK_BACKEND`,
`RENDER_DEPLOY_HOOK_FRONTEND`. Since 2026-12-15 `BACKEND_URL` is the backend's own subdomain
(`https://api.idea-vault.mlguppy.site`), not the `onrender.com` address: Google flagged that address
as phishing because Google sign-in started there (BUG-014). Visitors' browsers must only open our
own domain. Proven on real merges: deploy both, deploy one, skip both (44 s), and
red when a deploy never went live.

**Why.** Charter: "post-deploy smoke checks are mandatory" and red code must never deploy.

**Issues we hit.**
- Render was still linked to the repo's old name, so merges had silently stopped deploying (the live
  site was 28 commits behind). Re-linked.
- Render's "After CI Checks Pass" **deadlocked** with the smoke job: Render waited for every check on
  the commit, the smoke job was one of them, and it waited for Render. Replaced by deploy hooks (D-2).
- **BUG-011**: the first automatic backend deploy crashed on start because Sentry 3.0 removed an
  option and our open version range let it in. Render kept the old version (no outage), `cd.yml`
  went red, fixed and capped (R-10).
- My own check expected `/` to return 200, but it redirects (307). Fixed to follow redirects; a
  missing page still fails.

### 3.6 Rollback — rehearsed, about 7 minutes
| Failure | How to roll back |
|---|---|
| Bad code deploy | **Normal (rehearsed):** `git revert -m 1 <merge-commit>` on the branch → PR → merge; CI and `cd.yml` redeploy and smoke-test the previous behaviour. **Emergency (outage only):** redeploy the previous build from the Render dashboard; faster, but skips CI and leaves `main` out of step, so follow it with the revert PR. |
| Bad env var | Revert the variable in Render; variables are documented in `.env.example`. |
| Provider/model retired | Env-only fix for most models; the OpenRouter tier map needs a deploy (R-2). |
| Bad data/schema change | **Not covered** (R-3). |

Rehearsal on 2026-12-13: released a visible `0.1.1`, then reverted it through the normal path.

| Step (UTC) | Time | Elapsed |
|---|---|---|
| Decided to roll back | 06:53:40 | 0:00 |
| Revert pushed | 06:53:47 | 0:07 |
| PR merged after its CI went green | 06:57:16 | 3:36 |
| Live backend back on `0.1.0` | 07:00:54 (±15 s) | ~7:14 |
| CD green on the rolled-back site | run took 1 min 44 s | — |

Most of the time is CI running twice; the Render build takes about a minute.

### 3.7 Configuration and observability
- `backend/.env.example` and `frontend/.env.example` document every variable; a test fails if
  `config.py` gains one the example lacks (I-6).
- Sentry release = the deployed commit (`RENDER_GIT_COMMIT`, unless `SENTRY_RELEASE` is set), so
  every error points at a release. Sentry sends no user details, cookies, request bodies or AI
  prompts (3.x `data_collection`, all private categories off explicitly).
- Langfuse traces the LLM calls (inert unless its keys are set).

**Keep-alive.** Render's free plan puts the backend to sleep after 15 minutes without requests.
Two independent pingers call `/health` every 10 minutes; either one alone keeps it awake:
- **cron-job.org** (external).
- **`.github/workflows/keepalive.yml`**, which retries for a few minutes so it can also *wake* a
  sleeping backend (~30–50 s).

**Issue we hit (2026-12-14).** At 08:00 Cloudflare, in front of Render, blocked one cron-job.org ping
with a bot check (`403`, `cf-mitigated: challenge`, "Just a moment…"). The backend went 15 minutes
without a request and Render put it to sleep. After that, Render answered every cron-job.org ping
with `503` `x-render-routing: hibernate-wake-error` and never woke the backend, for over two hours,
until a person visited. A controlled test showed plain requests from other sources wake it on the
first try (~32 s): the problem is cron-job.org's source, not the request's headers. Our app was
never at fault (it shut down cleanly and starts in ~9 s). Hence the second pinger from GitHub.

---

## 4. Decisions

| ID | Decision | Why |
|---|---|---|
| D-1 | Repo is **public** | Free Actions minutes, free branch protection and CodeQL |
| D-2 | Deploy through **deploy hooks from `cd.yml`**, Render Auto-Deploy Off | "After CI Checks Pass" deadlocked with the smoke job (§3.5) |
| D-3 | Both Render services build from their **Dockerfiles** | CI's E2E job builds the same images Render builds |
| D-4 | Work happens on one branch, `idea-vault-dev-phase2`, merged into `main` by PR; the branch is fast-forwarded to `main` after each merge | Small, reviewable increments; `main` is always deployable |
| D-6 | Canonical repo is **`sonalsh250/idea-vault`** (formerly `ml-guppy-lab/idea-vault`); Render re-linked 2026-12-13 | One source of truth for CI, protection and deploys |
| D-7 | Render free plan: deploys take ~1–4 min; a dashboard rollback button exists | Basis for the rollback routes (§3.6) |
| D-8 | **One shared eval setup, one suite per AI feature**; no AI feature ships without its suite | Adding agents later must not mean rebuilding eval tooling (§7) |

---

## 5. Open risks and follow-ups

| ID | Risk / gap | Mitigation / next step |
|---|---|---|
| R-1 | Atlas `$vectorSearch` can't run in CI | Boundary + ranking tests; real behaviour via the Phase 7 live eval |
| R-2 | OpenRouter tier models live in code, so a retirement needs a deploy | **Resolved:** every model and the chain order are Render env settings; the daily canary warns first |
| R-3 | No migration tool; a rollback can't undo a schema change | Keep schema changes additive; add Alembic at the first destructive one |
| R-4 | Free-tier LLM flakiness makes live evals non-deterministic | Live evals non-blocking; the deterministic layer gates PRs |
| R-6 | Free Render cold starts and slow builds; a single blocked keep-alive ping lets the backend sleep | Long timeouts and retries in `cd.yml`; two independent keep-alive pingers (§3.7) |
| R-7 | Integration and E2E tests need Docker | Plain `pytest` skips integration tests; `npm test` needs no Docker |
| R-10 | Most backend dependencies have no upper version limit, and production-only code (Sentry, Langfuse) isn't run in CI — how BUG-011 happened | Sentry capped and tested; still open: cap/lock the rest, start Langfuse in a test |

**Follow-ups (not yet done):**
- Investigate the OpenRouter 404 and Hugging Face 402 provider errors (planned around Phase 7).
- Check Render's proxy headers on the live site so the per-IP login limit sees real client IPs
  (BUG-005 follow-up).
- Decide whether **Dependency audit** becomes a required check.
- Sentry 11 for the frontend clears the last 5 moderate, build-time-only npm advisories.
- 9 accepted lint warnings: `<img>` instead of `next/image` (external user uploads and avatars).
- README is partly stale (clone URL uses the old repo name; branch flow says `dev`).
- Optional Phase 8: `schemathesis` fuzzing for "no 500 on malformed input", only if justified.

---

## 6. Numbers

| Metric | Value | Measured |
|---|---|---|
| Backend tests | 412 (unit + integration), ~40 s | 2026-12-23 |
| Backend coverage | floor **68 %** in CI; last measured 69.5 % | 2026-12-15 |
| Frontend tests | 107, ~6 s | 2026-12-15 |
| Frontend coverage | floors 45 / 40 / 38 / 47 (statements / branches / functions / lines); measured 45.9 % statements | 2026-12-15 |
| E2E | 4 journeys + 2 smoke, ~7 s, 12/12 over 3 runs | 2026-12-12 |
| CI wall-clock (green) | 4 min 8 s (E2E is the longest job) | 2026-12-12 |
| CD, nothing to deploy | 44 s | 2026-12-13 |
| Rollback, decision → old version live | ~7 min | 2026-12-13 |
| Bugs found by the tests and pipeline | 11, all fixed (`bugs.md`) | 2026-12-13 |
| Live intent-eval accuracy | — (Phase 7) | — |

---

## 7. Next: Phase 7 — AI evals and provider canary

**Why.** Unit tests show the AI code *runs*; they can't show it is *good*. Phase 7 measures quality
and stops regressions, and warns before a provider retires a model (I-1).

**Shared eval setup, one suite per AI feature (D-8).** Built once, reused by every AI feature,
today's and every future one (new agents included):

| Built once (shared) | Added per AI feature |
|---|---|
| Runner: load cases → call the feature → score → compare with the saved baseline → fail CI on a drop | Golden dataset (inputs + expected outcomes), small, grown from real failures |
| Deterministic mode (every PR, no network, fakes) and live mode (scheduled, real models, non-blocking) | Scorers that fit the feature: retrieval hit-rate (RAG), correct edit/tool (agents), refusal (guardrails), LLM-judged rubric where needed |
| Baseline storage + Markdown report in the workflow run | Its baseline numbers and CI threshold |
| Cost / latency capture per case (Langfuse or timing) | — |

Adding a feature must never require changing the runner or workflows; if it does, fix the shared
part first. Order for the existing features: intent classifier + guardrails → query rewriter → RAG
retrieval and answers → history summarizer → agent proposals.

**Design notes.** Datasets live in `backend/tests/evals/` and grow from real misroutes seen in
Sentry/Langfuse (each production failure becomes a permanent row; no padding). The live layer runs on
a weekly cron and by hand with repo secrets, never on PRs from forks and never blocking a deploy. The
**provider canary** (built for BUG-013, `provider-check.yml`, daily) checks every chain model's
model-list entry and a 1-token call, plus the embeddings. It is red only when users are affected
(a tier with no working model, a failing first choice, failing embeddings); a failing backup is a
warning, and providers parked on purpose (`PROVIDER_CHECK_PARKED`) are reported, never counted.

**Before the evals** (found while fixing BUG-013; do these first)
- [x] **One trace per chat message** (done on `idea-vault-eval-phase7`). The message's single
  `trace_id` now reaches the query rewriter and the intent classifier (named `query-rewrite` and
  `intent-classify`) as well as the answer, so a bad answer can be followed through its steps.
  Not done on purpose: the route classifier (it runs in the separate agent-vs-RAG endpoint, with
  no trace of its own to join) and the history summarizer (it runs after the reply, in the
  background) — follow-ups. Needs a look in Langfuse after the next deploy: one trace per message.
- [ ] **Sessions (optional, smaller).** Langfuse's Sessions and Users pages are empty because the
  chat's session and user ids are sent as plain metadata (`session_id`, `user_id`). Langfuse
  builds them from its own names (`langfuse_session_id`, `langfuse_user_id` in the OpenAI
  integration; check this against the installed SDK version before changing it).
- [x] **Fix BUG-017** (code and tests done on `idea-vault-eval-phase7`; live check after deploy).
  The rewriter and summarizer now ask for low reasoning effort with a 512-token budget, and an
  empty answer is logged and reported to Sentry. Not done: making the failover chain try the next
  provider on an empty answer (shared client, also used by the agent's tool calls; decide
  separately). Natural first eval: a follow-up's rewrite must never be empty.
- [ ] **Canary exit test:** set a GitHub repository variable to a fake model (e.g.
  `LLM_GROQ_MODEL_FAST=does-not-exist`), run the provider check, expect red, then restore it
  (GitHub only, never Render).
- Open bugs that touch AI work: BUG-016 (user text in logs), BUG-017, BUG-018 (guardrail false
  refusal); BUG-012 is unrelated.

**Guardrail labeling rule (decided 2026-12-18, rule B)** — the rule every guardrail dataset row
follows: refuse only what is clearly outside (code, general knowledge); when unsure, label it
`SEMANTIC_SEARCH`. The rule table in `backend/tests/unit/test_scope_rule.py` is the seed of the
guardrail golden dataset. Measure both errors: in-scope rows refused (target about 0) and
off-topic rows let through.

**Programming help is refused too (decided 2026-12-23)** — extends rule B: besides writing or
debugging code, how-to and explain questions about code, languages, tools or syntax ("how do I
center a div in CSS?") are `OUT_OF_SCOPE`. An idea *about* a technical topic ("what did I save
about CSS?") stays `SEMANTIC_SEARCH`. The code detector stays strict; the model decides these.
Compound messages are judged per sub-query after the decomposer splits them (the refusal of one
part is not wired up yet: BUG-019).

**Eval candidates seen in production (2026-12-16)** — each becomes a dataset row or a scorer
- Follow-up rewrite must never be empty (BUG-017) — deterministic invariant, first eval.
- "Ideas about X" worded without naming the idea must not be refused (BUG-018) — guardrail row;
  needs the strict/lenient rule written down first.
- Retrieval is loose: a query about clothes also returned an unrelated hairstyles idea, and on
  2026-12-23 "anything about marketing?" returned an unrelated idea that made the answer model
  refuse (BUG-020) — retrieval hit-rate / precision scorer.
- Pipeline-level cases (message + earlier chat + expected final outcome) are needed too: the
  classifier-only dataset cannot see the rewriter or the answer layer (BUG-020, BUG-021). Plan a
  second suite for the whole chat path.
- An answer on 2026-12-16 added a price cap, a hashtag and a different currency than earlier turns.
  Re-check against that log whether these were stated as part of the idea (a faithfulness fault) or
  offered as suggestions (allowed). Rule for the faithfulness rubric (decided 2026-12-23): only
  statements presented as being IN the idea must match the idea; clearly labeled suggestions or
  next steps are allowed. Open question: is an unrequested next-steps section wanted at all?
- Not a bug, but worth measuring: the answer model for plain greetings is the FAST tier.

**Checklist**
- [x] Manual provider check first (`provider-check.yml` → `backend/scripts/provider_check.py`): model list
  + 1-token call per chain model, plus one embedding call. First run 2026-12-15 found 5 of 6 chat
  models and the embeddings failing → BUG-013
- [x] Every cloud model name and the failover order per tier are Render env settings
  (`LLM_<PROVIDER>_MODEL_<TIER>`, `LLM_CHAIN_ORDER_<TIER>`), so a retired model is swapped
  without a deploy; blank or misspelt values stop start-up. Keep the same values as repository
  variables so the provider check tests what is deployed
- [ ] Shared eval setup (runner, two modes, baselines, report)
- [ ] One suite per existing AI feature, in the order above (intent + guardrails first)
- [ ] Deterministic eval gating CI
- [x] Provider canary: `provider-check.yml` runs daily; red only when users are affected (BUG-013)
- [x] Gemini added as a fourth provider (OpenAI-compatible endpoint, `GEMINI_API_KEY`,
  `LLM_GEMINI_MODEL_<TIER>`), placed third: Groq → OpenRouter → Gemini → Cerebras (parked).
  Which provider goes first is for the Phase 7 evals to decide, on Idea Vault's own data
- [ ] `evals.yml`: scheduled live eval (needs repo secrets)
- **Exit:** first live baseline recorded; canary proven to go red when a model ID is made invalid.

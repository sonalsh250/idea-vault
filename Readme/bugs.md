# Idea Vault — Bugs Found by Testing

A running log of real bugs caught by the automated tests (see [`pipeline.md`](./pipeline.md)).
Each one is written in plain words: what breaks, who it affects, and how it was found.
Nothing here is fixed until the owner approves it.

**Status key:** 🔴 Open · 🟡 Approved, fix in progress · 🟢 Fixed (with the test that now guards it)

| ID | Short title | Severity | Status |
|---|---|---|---|
| BUG-001 | Very long passwords crash signup and login | High | 🟢 Fixed |
| BUG-002 | Error handler in email verification crashes itself | Medium | 🟢 Fixed |
| BUG-003 | Comma-separated `ALLOWED_ORIGINS` stops the app from starting | Medium | 🟢 Fixed |
| BUG-004 | "and also" gets treated as its own question | Low | 🟢 Fixed |
| BUG-005 | Login brute-force limit can be bypassed with a fake IP header | High | 🟢 Fixed |
| BUG-006 | Resetting a password doesn't log out existing sessions | High | 🟢 Fixed |
| BUG-007 | Another website can secretly sign a visitor into a different account | Medium | 🟢 Fixed |
| BUG-008 | Known security vulnerabilities in shipped dependencies | High | 🟢 Fixed |
| BUG-009 | Frontend build fails if Google Fonts can't be reached | Medium | 🟢 Fixed |
| BUG-010 | Switching collections quickly can show the wrong collection's ideas | Low | 🟢 Fixed |
| BUG-011 | Backend crashes on start in production after Sentry's 3.0 release | High | 🟢 Fixed |
| BUG-012 | One-time sign-in and email codes are written in full to the server logs | Low | 🔴 Open |
| BUG-013 | Most AI models the app uses no longer answer (retired or now paid); embeddings out of credit | High | 🟢 Fixed |
| BUG-014 | "Continue with Google" shows Chrome's red "Dangerous site" page (backend address flagged by Google) | High | 🟢 Fixed |
| BUG-015 | Forgot password, reset password and "resend verification email" call a Docker-only address in production | High | 🟢 Fixed |
| BUG-016 | Users' ideas and chat messages are written in plain text to the production logs | Medium | 🔴 Open |
| BUG-017 | Follow-up questions are no longer rewritten: the query rewriter gets an empty answer from the FAST model | Medium | 🟢 Fixed, checked live 2026-12-23 |
| BUG-018 | A message about the user's own saved ideas can be refused as "off-topic" (guardrail false refusal) | Medium | 🟡 Classifier part works live; the two remaining refusals are fixed in code under BUG-020 |
| BUG-020 | The answer model refuses in-scope questions when search returns loosely related ideas | Medium | 🟡 Fix done in code, not yet checked live |
| BUG-021 | The query rewriter turns off-topic questions into questions about the vault, so the classifier never refuses them | Medium | 🟡 Fix done in code, not yet checked live |
| BUG-019 | A refused part of a compound message is not refused: only the answer model's soft rules stop it | Medium | 🔴 Open |

---

## BUG-001 — Very long passwords crash signup and login

- **Severity:** High
- **Status:** 🟢 Fixed 2026-12-11
- **Found:** 2026-12-11, Phase 1 (unit tests)
- **Where:** `backend/app/schemas/user.py`, `backend/app/core/security.py`

**What happens**
If someone types a password longer than 72 bytes (roughly 72 characters) at signup, login,
password reset or change password, the server crashes with a 500 error instead of saying
"password is too long".

**Why**
The password-hashing library (`bcrypt`) changed in version 5: it now refuses passwords over
72 bytes instead of quietly cutting them short. Our `requirements.txt` allows any version from
4.0 upwards, so a fresh build installs version 5. None of our password fields set a maximum length,
so the long password reaches `bcrypt` and it throws an error.

**Who is affected**
Any user with a long password (password managers often generate long ones). Production is
affected as soon as Render rebuilds with `bcrypt` 5. *Not verified which version the current live
deploy has.*

**How it was found**
A test sends a 103-character password to the signup schema and expects a validation error.
It got through validation instead, and a direct check confirmed `bcrypt` 5.1.0 raises on it.

**Fix** (2026-12-11)
- Every place a user *sets* a password (signup, reset password, change password) now refuses
  anything over 72 bytes with a clear message: *"Password must be at most 72 bytes (about 72 characters)"*.
  It counts bytes, not characters, because letters like "é" take 2 bytes.
- At **login**, the password is cut to its first 72 bytes before checking it. That is exactly what
  the old `bcrypt` 4 always did, so login can never crash, and anyone who signed up with a long
  password in the past can still log in.

**Tested end to end** (local backend with `bcrypt` 5.1.0)
| Check | Before | After |
|---|---|---|
| Sign up with a 103-character password | 500 crash | 422 "at most 72 bytes" |
| Reset password with a long password | — | 422 |
| Log in with a long, wrong password | (would crash) | 401 "Invalid credentials" |
| Log in with the right normal password | — | 200 |
| Log in as a user who signed up with a long password under `bcrypt` 4 | — | 200 |

**Guarding tests:** `test_schemas.py` (signup/reset/change reject 73+ bytes, accept exactly 72,
count bytes not characters) and `test_security.py` (long password at login returns "no" instead
of crashing; old `bcrypt` 4 accounts still log in).

---

## BUG-002 — Error handler in email verification crashes itself

- **Severity:** Medium
- **Status:** 🟢 Fixed 2026-12-11
- **Found:** 2026-12-11, Phase 1 (code-quality check, `ruff`)
- **Where:** `backend/app/api/auth.py`, line 641

**What happens**
When something unexpected goes wrong while verifying a user's email, the code that is meant to
log the error and report it to Sentry crashes, because it uses a `logger` that was never set up
in that file. The user gets a bare 500 error and **the problem never reaches Sentry**, so it is
invisible to us.

**Why**
`auth.py` calls `logger.exception(...)` but never creates `logger`.

**Who is affected**
Users whose email verification hits an unexpected error. We would not know it happened.

**How it was found**
The `ruff` linter flagged "undefined name `logger`" (rule F821) when run over the backend.

**Fix** (2026-12-11)
Added the missing logger setup at the top of `auth.py` (one line plus the `import logging`).
Now the error handler works as intended: it logs the error, reports it to Sentry, and gives the
user a friendly message.

**Tested end to end** (local backend, database deliberately switched off during the request)
| | Before | After |
|---|---|---|
| What the user gets | bare "Internal Server Error" | `{"detail": "Something went wrong. Please try again."}` (500) |
| Backend log | `NameError: name 'logger' is not defined` | `ERROR app.api.auth — [auth] unexpected error during email verification` |

Sentry is switched off locally, so the Sentry event itself was not observed; the reporting line
runs right after the log line, which now succeeds.

**Guarding tests:** `test_auth_error_handling.py` (calls the real endpoint with a failing database
and expects the friendly 500) and `ruff` rule F821, which now reports no undefined names anywhere in `app/`.

---

## BUG-003 — Comma-separated `ALLOWED_ORIGINS` stops the app from starting

- **Severity:** Medium
- **Status:** 🟢 Fixed 2026-12-11
- **Found:** 2026-12-11, Phase 1 (unit tests)
- **Where:** `backend/app/core/config.py`

**What happens**
The code comment says `ALLOWED_ORIGINS` can be written either as a JSON list
(`["https://a.com","https://b.com"]`) or as a simple comma list (`https://a.com,https://b.com`).
The comma list actually **crashes the backend at startup** when it comes from an environment
variable (which is how Render provides it).

**Why**
The settings library tries to read list values from the environment as JSON *before* our own
parsing code gets a chance, and a comma list is not valid JSON.

**Who is affected**
Nobody today, because production uses the JSON form. But anyone following the code comment
would take the whole site down.

**How it was found**
A test sets `ALLOWED_ORIGINS=https://a.com,https://b.com` in the environment and loads the settings.

**Fix** (2026-12-11)
Told the settings library to hand this one field to our own parser untouched (`NoDecode`), and our
parser already understands both the JSON list and the comma list. Raised the minimum
`pydantic-settings` version to 2.7 in `requirements.txt`, because that is the first version with
this option.

**Tested end to end**
| Check | Before | After |
|---|---|---|
| Start the backend with `ALLOWED_ORIGINS=http://localhost:3000, http://example.test` | crash at startup (`SettingsError`) | starts, `/health` OK |
| Browser preflight from `http://example.test` (listed) | — | allowed |
| Browser preflight from `http://evil.test` (not listed) | — | refused (no allow-origin header) |
| Normal backend using the JSON form | works | still works |

**Guarding tests:** `test_config_and_db_url.py` (comma list from an environment variable, and
both forms from a `.env` file).

---

## BUG-004 — "and also" gets treated as its own question

- **Severity:** Low
- **Status:** 🟢 Fixed 2026-12-11
- **Found:** 2026-12-11, Phase 1 (unit tests)
- **Where:** `backend/app/ai/query_decomposer.py`, `_split_query`

**What happens**
When a user asks a two-part question like *"list my ideas and also count them"*, the chatbot splits
it into **three** parts instead of two: "list my ideas", "**and also**", "count them". The words
"and also" are then sent to the AI classifier as if they were a question.

**Why**
The splitting code uses a pattern that keeps the separator words in the result, and they are long
enough to pass the "ignore tiny fragments" filter.

**Who is affected**
Every compound question: one wasted AI call each time (slower, uses free-tier quota) and a junk
sub-question mixed into the context.

**How it was found**
A test checks that the example above splits into exactly two parts.

**Fix** (2026-12-11)
Changed the separator pattern so it no longer "remembers" the separator words (a non-capturing
group, `(?:...)`). The split now keeps only the real questions.

**Tested end to end** (inside the running backend, AI classifier stubbed so no AI call was made)
| | Before | After |
|---|---|---|
| Parts for *"list my ideas and also count them"* | `list my ideas` · `and also` · `count them` | `list my ideas` · `count them` |
| Times the AI classifier is asked | 3 | 2 |

**Guarding tests:** `test_ranking_and_splitting.py::test_split_on_explicit_connective_drops_the_connective`
("and also", "but also", and mixed upper/lower case).

---

## BUG-005 — Login brute-force limit can be bypassed with a fake IP header

- **Severity:** High (security)
- **Status:** 🟢 Fixed 2026-12-11
- **Found:** 2026-12-11, while testing the BUG-001 fix end to end
- **Where:** `backend/app/api/auth.py`, `check_rate_limit` (around line 133)

**What happens**
Login and signup allow only 5 tries per IP address in a time window, to stop password guessing.
But the code decides "which IP is this?" by reading the `X-Forwarded-For` header, which **the
caller can type anything into**. Sending a different made-up IP on each request means the limit
never kicks in, so an attacker can guess passwords without limit.

**Why**
The header is trusted as-is. It is only trustworthy when it is set by our own hosting proxy (Render).

**Who is affected**
Every account with a password. Production is likely affected too, *not yet verified on Render*:
Render's proxy adds the real IP to this header, but the code uses the whole header text, so a
fake value sent by the attacker still changes the counter key.

**How it was found**
End-to-end on the local backend: 7 wrong-password logins with no header were blocked after 5
(`401 ×5, then 429`). 7 logins each with a different fake `X-Forwarded-For` were **never** blocked
(`401 ×7`).

**Why the obvious fix wasn't used**
Reading "the real IP" correctly needs to know exactly which proxies Render puts in front of the
app, which hasn't been checked on the live site. Also, logins pass through the Next.js frontend
first, so the backend mostly sees the *frontend server's* IP. A naive "use the last IP" change
would have put **every user in one shared bucket**, letting five wrong guesses anywhere lock
everyone out. So the owner chose a fix that doesn't depend on IPs at all.

**Fix** (2026-12-11)
Added a second limit that counts **failed logins per account** (per email address) instead of per IP:
- After 5 wrong passwords for the same email within 15 minutes, that account's password login is
  paused for the rest of the window (HTTP 429 with a "try again in…" time). Changing IP or headers
  doesn't help, because the counter belongs to the account.
- A correct password resets the counter, so a real user's typos are forgiven.
- Unknown emails are counted exactly the same way, so the limit can't be used to find out which
  accounts exist.
- Redis stores only a scrambled fingerprint (SHA-256) of the email, never the email itself.
- The old per-IP limit is kept as an extra layer.

**Accepted trade-off:** someone who knows a user's email can pause that user's *password* login
for up to 15 minutes. (Google sign-in is unaffected.)

**Tested end to end** (local stack, requests sent through the real Next.js login route, a new
fake IP on every request)
| Check | Before | After |
|---|---|---|
| 7 wrong logins, each with a different fake IP | `401 ×7` (never blocked) | `401 ×5, then 429` |
| Right password while the account is paused | — | 429 (through the frontend and directly) |
| 4 typos → right password → 4 more typos | — | `401 ×4`, `200`, `401 ×4` (forgiven) |
| 6 wrong logins for an email that doesn't exist | — | `401 ×5, then 429` (same as real accounts) |
| Per-IP limit, no header, different emails | blocks 6th | still blocks 6th |
| What Redis holds | — | `ratelimit:login-account:<64-char hash>` only |

**What this does not cover (known, accepted for now)**
An attacker trying *one* password against *many different* accounts while faking IPs is still
only slowed by the per-account limit, not stopped by IP. Closing that needs the real client IP,
which means checking Render's proxy headers on the live site first. Planned before Phase 6.

**Guarding tests:** `test_login_rate_limit.py` (6 tests: spoofed IPs can't bypass, correct password
resets, unknown emails throttled, email case doesn't matter, other accounts unaffected, no raw
emails in Redis). Run against the old code, 4 of them fail, which proves they catch this bug.

---

## BUG-006 — Resetting a password doesn't log out existing sessions

- **Severity:** High (security)
- **Status:** 🟢 Fixed 2026-12-11
- **Found:** 2026-12-11, Phase 2 (integration tests, real Postgres)
- **Where:** `backend/app/api/auth.py`, `reset_password`

**What happens**
When a user resets their password through the "forgot password" email link, every device that
was already logged in **stays logged in** for up to 180 days (the refresh-token lifetime).

**Why**
`reset_password` saves the new password but never deletes the user's stored refresh tokens.
(Changing the password from the profile page *does* delete them — that path is correct.)

**Who is affected**
Anyone who resets their password because they think their account was taken over: the attacker's
session keeps working, which defeats the main reason people reset a password.

**How it was found**
An integration test logs a user in, saves their session cookie, resets the password through the
real API, and then tries the old session: the backend still issued a new access token (`200`
instead of `401`).

**Fix** (2026-12-11)
When a password is reset, the backend now also deletes **all** of that user's saved sessions
(refresh tokens), in the same database save as the new password. So either both happen or neither
does. This is the same thing "change password" on the profile page already did.

**Tested end to end** (local backend; the reset link was placed in the local database so no real
email was sent, then the real reset API was called)
| Step | Before | After |
|---|---|---|
| Log in (the session an attacker might hold) | 200 | 200 |
| That session refreshes before the reset | 200 | 200 |
| Owner resets the password | 200 | 200 |
| **Old session tries to refresh after the reset** | **200 (still works)** | **401 (logged out)** |
| Owner logs in with the new password | 200 | 200 |

**Guarding test:** `tests/integration/test_auth_flow.py::test_resetting_password_logs_out_existing_sessions`
— now a normal test. It also checks the owner can log in again and that **other users' sessions
are not affected**. Run against the old code, it fails, which proves it catches this bug.

---

## BUG-007 — Another website can secretly sign a visitor into a different account

- **Severity:** Medium (security, "login CSRF")
- **Status:** 🟢 Fixed 2026-12-12
- **Found:** 2026-12-12, Phase 3 (frontend route tests)
- **Where:** `frontend/app/api/auth/session/route.ts`, `frontend/app/api/auth/login/route.ts` and (found while fixing) `frontend/app/api/auth/oauth-token/route.ts`

**What happens**
These two frontend routes set the login cookies. They accept a request from **any website**,
including a plain HTML form whose body is sent as `text/plain` (browsers send that without asking
the server first). So a malicious page could make a visitor's browser:
- call `/api/auth/session` with the attacker's own token, or
- call `/api/auth/login` with the attacker's own email and password,

and the visitor would end up **logged into the attacker's account** without noticing. Anything
they then save (ideas, notes) goes into the attacker's account, where the attacker can read it.

**Why**
The routes never check where the request came from (the `Origin` header) or that the body is
really JSON. Next.js only adds that origin check automatically for Server Actions, not for route
handlers like these (stated in the Next.js 16 data-security docs).

**Who is affected**
Any visitor who opens a malicious page while using the site. It does **not** let an attacker
into the victim's own account; it pulls the victim into the attacker's.

**How it was found**
Route tests sent a cross-site request (`Origin: https://evil.example`, `Content-Type: text/plain`).
Both routes answered **200** and set the login cookie, for `/api/auth/session` with the
attacker-supplied token value. *Proven at the route level; the full attack in a real browser has
not been demonstrated.*

**Fix** (2026-12-12)
Added one small shared check, `frontend/lib/same-site.ts`, and put it at the top of every route that
sets login cookies: login, session, and the Google sign-in finish step (`oauth-token`, which had the
same weakness). The check does two things:
1. **The request must be JSON.** A hidden form on another website can only send plain text or
   form data, so it is refused (`415`) before anything else happens.
2. **If the browser says which site sent the request, it must be this site.** A request from any
   other site is refused (`403`). Behind a hosting proxy it compares against the public address.

The app's own login form and Google sign-in already send JSON from the same site, so they keep
working. Nothing in the app actually uses `POST /api/auth/session` (only logout uses `DELETE`); it is
guarded now and could be removed later. *(Update 2026-12-12: removed. The route now only offers
`DELETE`, which clears cookies; a test fails if a cookie-setting method comes back.)*

**Tested so far** (route level, plus the old-code check)
| Check | Before | After |
|---|---|---|
| Hidden cross-site form → `/api/auth/session` with an attacker token | 200, cookie set | 415, no cookie |
| Hidden cross-site form → `/api/auth/login` with attacker credentials | 200, cookies set | 415, backend never called |
| Hidden cross-site form → `/api/auth/oauth-token` | (accepted) | 415, backend never called |
| JSON request from another website | accepted | 403 |
| The app's own JSON login from the same site | 200 | 200 (still works) |
| Behind a proxy, request from the site's public address | — | allowed; any other site 403 |

Run against the old code, the 4 cross-site tests fail, which proves they catch this bug.

**Tested end to end** (local stack: the frontend image built before the fix, then rebuilt with it;
an "attacker" account in the local database; requests shaped exactly like a hidden form on another site)
| Request | Before | After |
|---|---|---|
| Cross-site form → `/api/auth/session` with an attacker token | **200, cookie = attacker's token** | **415, no cookie** |
| Cross-site form → `/api/auth/login` with attacker credentials | **200, attacker's session cookies set** | **415, no cookie** |
| Cross-site form → `/api/auth/oauth-token` | accepted, backend asked (400 only because the code was fake) | **415, backend never asked** |
| JSON login sent from another website | — | **403, no cookie** |
| The app's own login (same site, JSON) | 200 + cookies | 200 + cookies (still works) |
| Non-browser client (no Origin, JSON) | 200 + cookies | 200 + cookies (still works) |
| Login page loads | 200 | 200 |

**Guarding tests:** `frontend/tests/api/auth-routes.test.ts` (5 cross-site tests) and
`frontend/tests/lib/same-site.test.ts` (11 tests for the guard itself).

---

## BUG-008 — Known security vulnerabilities in shipped dependencies

- **Severity:** High (security; includes "critical" advisories)
- **Status:** 🟢 Fixed 2026-12-12 (5 moderate, build-time-only advisories remain; see below)
- **Found:** 2026-12-12, Phase 5 (the first CI run's dependency audit)
- **Where:** `backend/requirements.txt` and `frontend/package.json`

**What happens**
The libraries the app ships with have publicly known security problems. Nothing in our own code
is wrong, but attackers know about these and scan for them.

**What the audit found**
- **Backend (3 advisories):** `python-jose` 3.5.0, the library that creates and checks login
  tokens, and `ecdsa` 0.19.2, which it pulls in. **No fixed version exists** for either, so the fix
  is to switch to a maintained JWT library (for example `PyJWT`), not just to upgrade.
- **Frontend production dependencies (32 advisories: 5 critical, 15 high, 11 moderate, 1 low),
  all with fixes available.** The ones the app uses directly include `next` (16.2.4), `next-auth`,
  `@sentry/nextjs`, `axios` and `zod`.
- **Easy part:** `shadcn` is a command-line tool for adding UI components, but it is listed as a
  *production* dependency. It drags a whole server stack (`hono`, `express`, an MCP SDK and more)
  into production and accounts for many of the advisories. It belongs in dev dependencies.

**Who is affected**
Everyone using the live site, to different degrees per advisory. Not yet checked which advisories
actually apply to how this app uses each library.

**How it was found**
The `Dependency audit` job in CI (`pip-audit` and `npm audit --omit=dev`), reproduced locally.

**Fix**
- **Backend:** swapped `python-jose` for `PyJWT`, a maintained library that does the same job.
  Only `security.py` creates and checks login tokens, so the change is a few lines. The token
  format is identical (HS256), so **people who are already logged in stay logged in**. A new test
  proves it with a token made by the old library. `python-jose` and `ecdsa` are gone.
- **Frontend:**
  - Removed `next-auth`. It was installed but never used (only mentioned in two comments).
  - Moved `shadcn` to dev dependencies. It is only needed while building, for one CSS import, and
    the Docker build stage installs dev dependencies.
  - Upgraded within the same major versions: `next` 16.2.4 → 16.5.1 (and `eslint-config-next` to
    match), `@sentry/nextjs` → 10.78, `axios` → 1.22, `zod` → 4.6.7. Let `npm audit fix` update the
    rest of the libraries those pull in.
  - Cleared two Sentry deprecation notices the upgrade showed in `next.config.ts` (new import
    path, and the new name of the debug-logging option).
- **CI:** the `Dependency audit` job is now a real gate. It fails on any known-vulnerable Python
  package or any high/critical npm advisory, and always writes the full report to the run summary.

**What is left (accepted for now)**
5 *moderate* npm advisories, all inside Sentry's build plugin (`glob` / `minimatch` file matching).
That code runs only while building, on our own files, never in the live site. The only fix is the
Sentry 11 major upgrade, which is a separate, larger change.

**Tested end to end**

| Check | Before | After |
|---|---|---|
| `pip-audit` (backend) | 3 advisories, no fix available | **No known vulnerabilities** |
| `npm audit --omit=dev` (frontend) | 32: 5 critical, 15 high, 11 moderate, 1 low | **5 moderate** (build-time only), 0 high, 0 critical |
| Backend suite (unit + integration) | 255 passed | **256 passed** (+1: old-library token still accepted) |
| Frontend: lint errors / `tsc` / unit tests / build | 0 / clean / 87 passed / passes | 0 / clean / **89 passed** / passes (with no internet) |
| E2E journeys + smoke on rebuilt images | 6 passed | **6 passed** |
| Live backend: valid token / other secret / `alg: none` / expired / garbage | 200 / 401 / 401 / 401 / 401 | **200 / 401 / 401 / 401 / 401** |
| Runtime image contains `next-auth` / `shadcn` / `python-jose` | yes / yes / yes | **no / no / no** |

**Guarding check:** the CI `Dependency audit` job (now blocking), plus Dependabot's weekly update PRs.
`tests/unit/test_security.py` guards the token rules (forged, unsigned, expired, wrong algorithm, old tokens).

---

## BUG-009 — Frontend build fails if Google Fonts can't be reached
- **Severity:** Medium
- **Status:** 🟢 Fixed 2026-12-12
- **Found:** 2026-12-12, Phase 5 (CI `End-to-end` job)
- **Where:** `frontend/app/layout.tsx`, `frontend/app/dashboard/layout.tsx`,
  `frontend/app/(auth)/login/page.tsx`, `frontend/app/(auth)/signup/page.tsx` (`next/font/google`)

**What happens**
`npm run build` stops with "module not found" on the Plus Jakarta Sans font, and the whole
frontend image fails to build. The frontend code was unchanged, and the same build had passed on the
two runs before.

**Why**
`next/font/google` downloads the font files from Google's servers *during the build*. If that
download fails for any reason (a network blip, a slow or rate-limited connection), the build fails.
So every build depends on an outside service being up at that moment.

**Who is affected**
- CI: an unrelated, random red `End-to-end` job.
- Production: a Render deploy builds the same Dockerfile, so a deploy can fail the same way. The
  site that is already running keeps working, because the fonts are bundled once the build succeeds.

**How it was found**
The CI `End-to-end` job failed at "Start the whole app" on commit `a68f66f`. The log showed
`module-not-found` coming from the Plus Jakarta Sans font CSS.

**Fix**
The three fonts (Geist, Geist Mono, Plus Jakarta Sans) now live in the repo as files in
`frontend/app/fonts/`, together with their open-font licences. They are loaded with
`next/font/local` from one shared file, `frontend/app/fonts.ts`. Before, each page loaded Plus
Jakarta Sans from Google separately. Each file is a "variable" font that contains every weight the
pages use, so the pages look the same. The build no longer contacts Google at all, and visitors'
browsers don't either.

**Tested end to end**

| Check | Before | After |
|---|---|---|
| `npm run build` with the internet blocked | ❌ fails: "issue establishing a connection" for Geist, Geist Mono and Plus Jakarta Sans | ✅ builds; the three font files are bundled into the app |
| Login page in a browser | font from Google | Plus Jakarta Sans loaded from the app itself; **0** requests to Google |
| Guard test on the old code / new code | — | fails, listing the 4 files / passes |
| Frontend unit tests, lint, `tsc` | 87 passed, clean | 89 passed (+2 guard tests), clean |

**Guarding test:** `frontend/tests/lib/fonts.test.ts`. It fails if any source file uses
`next/font/google` again, or if a font file named in `app/fonts.ts` goes missing.

---

## BUG-010 — Switching collections quickly can show the wrong collection's ideas
- **Severity:** Low
- **Status:** 🟢 Fixed 2026-12-12 (found and fixed while clearing the React lint warnings, which were approved)
- **Found:** 2026-12-12, housekeeping (the `set-state-in-effect` lint rule pointed at the code; a new test proved it)
- **Where:** `frontend/components/DashboardClient.tsx`

**What happens**
On the dashboard, each click on a collection starts a request for that collection's ideas. If you
click a second collection before the first request answers, and the first answer arrives *last*,
the page shows the first collection's ideas under the second collection's name. There was also a
smaller annoyance: on first load the page flashed a loading skeleton, even though the server had
already sent the ideas.

**Why**
Every answer was written to the screen when it arrived, whether it was still the one you asked
for or not. The loading flag was also switched on at every first load.

**Who is affected**
Anyone on a slow connection who switches collections quickly. Nothing is lost or changed; it only
shows the wrong list until the next click or refresh.

**How it was found**
The newer React lint rule flagged the data loading in this component. A test that sends the
answers in the "wrong" order confirmed the bug on the old code.

**Fix**
The loading code now follows React's standard pattern for fetching data. Each request remembers
whether it is still the current one, and an answer that arrives after you have moved on is
ignored. The loading skeleton appears only when you actually switch collection; the first load
shows the server's ideas straight away.

**Tested end to end**

| Check | Before | After |
|---|---|---|
| Test: older answer arrives after the newer one | ❌ stale ideas shown | ✅ ignored, the right collection stays |
| Test: server-sent ideas visible before any request answers | ❌ skeleton shown | ✅ ideas shown |
| E2E journey 2 (create → edit → tasks → delete on the dashboard) | passes | passes |

**Guarding test:** `frontend/tests/components/dashboard.test.tsx`

---

## BUG-011 — Backend crashes on start in production after Sentry's 3.0 release
- **Severity:** High
- **Status:** 🟢 Fixed 2026-12-13 (live)
- **Found:** 2026-12-13, first automatic deploy from `cd.yml` (Phase 6)
- **Where:** `backend/app/main.py` (`sentry_sdk.init(...)`), `backend/requirements.txt` (`sentry-sdk[fastapi]>=2.0.0`)

**What happens**
The new backend build installs fine, then exits on start with
`TypeError: Unknown option 'send_default_pii'`. Render keeps serving the previous version, so the
live site stays up, but no backend change can be deployed until this is fixed.

**Why**
`requirements.txt` allows any Sentry SDK from 2.0 upwards. Sentry 3.0 (released 23 Nov 2026)
removed the `send_default_pii` option and replaced it with a new `data_collection` option. The
build picked up 3.1.0, and our start-up code still passes the old option.

**Who is affected**
Production only, because the crash happens only when `SENTRY_DSN` is set. Local runs, tests and CI
leave it empty, so Sentry is never started there. That is also why no test caught it.

**How it was found**
The first real run of the deploy pipeline: Render's deploy log showed the crash. Reproduced locally
in the backend image: `sentry_sdk.init(dsn=…, send_default_pii=False)` raises the same error on
3.1.0.

**Fix**
1. Sentry start-up moved into its own small file, `backend/app/core/sentry.py`, and switched to
   Sentry 3.x's `data_collection` option. One catch: in 3.x, anything left out of that option **is**
   collected, including request bodies and AI prompts. So every private category is switched off
   by name: no user details, no cookies, no request or response bodies, and no AI prompts or
   answers (they contain users' ideas). Headers and web-address parameters keep Sentry's built-in
   hiding of anything that looks like a token, password or session.
2. `requirements.txt` now allows only Sentry 3.x (`sentry-sdk[fastapi]>=3.1,<4`). Sentry 4 will
   arrive as a Dependabot pull request that has to pass CI, never by surprise in a deploy.
3. A new test starts Sentry for real with a fake address (nothing is sent) and checks the privacy
   settings Sentry actually ends up with. Before, Sentry was never started in any test, because it
   only switches on in production.

**Tested end to end**

| Check | Before | After |
|---|---|---|
| New test, old start-up code (Sentry 3.1.0) | ❌ `TypeError: Unknown option 'send_default_pii'` | — |
| New test, fixed code (Sentry 3.1.0) | — | ✅ 4 passed |
| Backend image built from scratch, server started with a Sentry DSN (like Render) | ❌ crashed on start (Render deploy log) | ✅ "Sentry initialised (environment=production)", start-up continues |
| Full backend suite | 261 passed | ✅ 265 passed |
| Live deploy through `cd.yml` | ❌ deploy failed, old version kept | ✅ deployed by itself; live `/health` reports `20b9b08` |

**Lesson:** an open-ended version range (`>=2.0.0`) let a new major release reach production
without any pull request. Every dependency that runs at start-up now needs either an upper limit or
a test that runs it the way production does; this one has both.

**Guarding test:** `backend/tests/unit/test_sentry_init.py`

---

## BUG-012 — One-time sign-in and email codes are written in full to the server logs
- **Severity:** Low
- **Status:** 🔴 Open (owner: fix later)
- **Found:** 2026-12-14, reading the live backend logs on Render while debugging the keep-alive job
- **Where:** the uvicorn access log (every request is logged with its full URL, query included);
  the routes `GET /api/auth/google/callback`, `GET /api/auth/google/token` and
  `GET /api/auth/verify-email` in `backend/app/api/auth.py`

**What happens**
Each request line in the backend log shows the whole web address, so three kinds of one-time
code appear in plain text:

| Route | Code in the address | How long it stays usable |
|---|---|---|
| `/api/auth/google/callback?code=…` | Google's sign-in code | One use, a few minutes (Google's rule) |
| `/api/auth/google/token?code=…` | Our own code that is swapped for the login tokens | One use, 60 seconds |
| `/api/auth/verify-email?token=…` | The email-verification token | One use, **24 hours** |

A comment in `auth.py` even says the Google code "never appears in server logs"; the code itself
keeps that promise, but the access log does not.

**Why**
uvicorn's access log prints the full request line. Nothing removes query values before it is
written.

**Who is affected**
Only someone who can read the backend logs (the Render dashboard, or any log export added later).
The Google and sign-in codes are used up within seconds, so a stolen copy is almost always already
worthless. The email-verification token is the one real exposure: until it is used, someone with
log access could use it to confirm that account's email address. The charter says logs must not
contain secrets, so this breaks that rule even though the practical risk is small.

**How it was found**
The Render backend logs for a Google sign-in on 2026-12-14 showed both `code=` values in full.

**Fix**
Not fixed yet. Suggested: hide query values in the access log for these routes (or for every
route), for example with a small logging filter that replaces `code=…` and `token=…` with
`code=[hidden]`, plus a test that sends such a request and checks the log line. Correct the
comment in `auth.py` at the same time.

**Tested end to end** — to do once fixed.
**Guarding test:** to do.

---

## BUG-013 — Most AI models the app uses no longer answer (retired or now paid); embeddings out of credit
- **Severity:** High
- **Status:** 🟢 Fixed 2026-12-15
- **Found:** 2026-12-15, first run of the manual provider check (`.github/workflows/provider-check.yml`)
- **Where:** model names in `backend/app/core/config.py` (Groq, Cerebras) and hardcoded in
  `backend/app/core/llm_config.py` (OpenRouter tier map); embeddings in
  `backend/app/services/embedding_service.py`

**What happens**
Five of the six model slots in the failover chains fail, and the embedding call fails:

| Tier | Order | Provider / model | Result | Meaning |
|---|---|---|---|---|
| FAST | 1 | Groq `llama-3.1-8b-instant` | 404, not in model list | Retired on Groq (or no access for this key) |
| FAST | 2 | Cerebras `gpt-oss-120b` | 402, listed | Model exists, but now needs payment |
| FAST | 3 | OpenRouter `openai/gpt-oss-20b:free` | 404, not in model list | Free version retired; only paid `openai/gpt-oss-20b` left |
| STANDARD | 1 | Cerebras `gpt-oss-120b` | 402, listed | Same as above |
| STANDARD | 2 | Groq `openai/gpt-oss-120b` | **OK** | The only working model |
| STANDARD | 3 | OpenRouter `openai/gpt-oss-120b:free` | 404, not in model list | Free version retired; only paid `openai/gpt-oss-120b` left |
| Embeddings | – | Hugging Face `all-MiniLM-L6-v2` | 402 | Free credit used up |

So the **FAST tier has no working model at all**, and the STANDARD tier hangs on a single
provider (Groq).

**Why**
Free AI providers change their offers without notice: models get retired, and "free" models
become paid. The app only notices when a call fails, and the OpenRouter model names are hardcoded,
so changing them needs a code change and a deploy (risks I-1 and R-2 in `pipeline.md`).

**Who is affected**
Every chat user in production, today:
- The intent and route classifiers use FAST. When it fails they fall back to a default
  (`SEMANTIC_SEARCH` / `AGENT_READ`), so greetings, listing and counting questions are no longer
  routed correctly.
- The query rewriter and history summarizer also use FAST, so they are skipped.
- `SEMANTIC_SEARCH` needs an embedding of the question, and embeddings fail, so search-based
  answers likely fail too. Saving ideas cannot add them to vector search.
- Agent replies (STANDARD) still work, through Groq only, with no backup.

These failures are caught and degraded quietly in code (and sent to Sentry), which is why the app
looked up while the AI behind it was mostly down.

**How it was found**
The first run of the provider check: for each chain model it reads the provider's model list and
sends a 1-token call, then sends one embedding call.

Side note: `config.py` also has `LLM_OPENROUTER_MODEL`, `LLM_OPENROUTER_FALLBACK_MODEL` and
`LLM_CLASSIFIER_MODEL_OPENROUTER`, but the failover chain never reads them (one log line in
`agent_service.py` prints the first). They look like they control OpenRouter models but do not.

**Fix**
Not fixed yet. Suggested:
1. Pick working free models from each provider's current model list (FAST needs a fast model;
   STANDARD needs tool calling), and set Groq/Cerebras through Render env vars.
2. Move the OpenRouter model names into env settings so a retirement no longer needs a deploy,
   and remove the unused OpenRouter settings.
3. Embeddings: add credit, or move to another free embedding provider with the same 384-dimension
   model (otherwise every stored idea must be re-embedded).
4. Add a test that fails if a tier chain is empty or a model name is blank, and run the provider
   check on a schedule (the Phase 7 provider canary).

**Progress (2026-12-15)**
- Tested replacements with the provider check: Groq `openai/gpt-oss-20b` answers (FAST works
  again). Cerebras returns 402 for every model (`qwen-3.8-27b` too), so its account needs payment.
  The owner keeps the Cerebras key, in case its free tier comes back.
- Every cloud model name, including OpenRouter's, and the failover order per tier are now
  environment settings (`LLM_<PROVIDER>_MODEL_<TIER>`, `LLM_CHAIN_ORDER_<TIER>`), changed in Render
  without a deploy. So Cerebras can stay configured but sit last in the order. A blank model name,
  an unknown provider or a repeated provider stops start-up with a clear error. The three unused
  OpenRouter settings were removed.
- Embeddings (branch `fix/bug-013-ai-providers`): the backend can now run the same
  all-MiniLM-L6-v2 itself (`EMBEDDING_PROVIDER=local`: ONNX via FastEmbed, no API, no credit).
  A benchmark on GitHub, in the production image capped at Render's 512 MB, measured: backend
  137 MB, with the model 318 MB, peak 384 MB while embedding 200 ideas; about 2 ms per embedding
  on 4 CPUs. Its vectors are identical to Hugging Face's (cosine 1.000000 on 10 texts, same
  search ranking), so stored ideas need no re-embedding. The model is downloaded at image build
  time and only read from disk at runtime; CI proves the image embeds with networking switched
  off. Hugging Face stays available as `EMBEDDING_PROVIDER=huggingface`.
- OpenRouter backups, tested with the provider check before going on Render: FAST
  `nvidia/nemotron-3.5-lightning:free`; STANDARD `nvidia/nemotron-3-ultra-550b-a55b:free` (tool
  calling listed). `z-ai/glm-5.3:free` was tried first but was rate-limited (429) on two runs.
- Provider canary: the provider check now runs daily (and by hand). It is red, and GitHub emails,
  only when users are affected or about to be: a tier with no working model, a failing first
  choice, or failing embeddings. A failing backup is a warning; providers parked on purpose
  (`PROVIDER_CHECK_PARKED`, here `cerebras`) are reported, never counted, and the report says
  when one answers again. The rules live in `backend/scripts/provider_check_rules.py`.

**Final setup (Render environment and matching GitHub repository variables)**

| Slot | 1st (first choice) | 2nd (backup) | 3rd (parked) |
|---|---|---|---|
| FAST | Groq `openai/gpt-oss-20b` | OpenRouter `nvidia/nemotron-3.5-lightning:free` | Cerebras `gpt-oss-120b` (402) |
| STANDARD | Groq `openai/gpt-oss-120b` | OpenRouter `nvidia/nemotron-3-ultra-550b-a55b:free` | Cerebras `gpt-oss-120b` (402) |
| Embeddings | Local `all-MiniLM-L6-v2` (`EMBEDDING_PROVIDER=local`) | – | – |

Known limit: a 1-token call proves a model answers, not that its tool calls work; the agent's
tool use on the backup is for the Phase 7 evals to measure.

**Tested end to end** (live site and provider check, 2026-12-15)

| Check | Before | After |
|---|---|---|
| FAST tier | No model answered (404, 402, 404) | Groq and OpenRouter answer |
| STANDARD tier | Only Groq answered | Groq and OpenRouter answer |
| "hi" in the chat | Classifier failed → defaulted to `SEMANTIC_SEARCH` | `CONVERSATIONAL`, answered on FAST by Groq |
| Saving an idea | Embedding failed (Hugging Face 402) | `Embedding stored … (384 dims)` by the local model |
| "do I have any ideas about body?" | Search could not embed the question | Found "skincare routine" (no shared words) |
| Changing a model | Code change + PR + deploy (OpenRouter) | Render environment variable |
| Provider check | Manual, red whenever anything failed | Daily; red only when users are affected |

**Guarding tests:** `tests/unit/test_provider_check_rules.py` (when the canary goes red),
`tests/unit/test_embedding_service.py` (local model), `test_openrouter_models_are_read_from_settings`,
`test_chain_order_is_read_from_settings`, `test_failover_follows_the_configured_order`,
`test_invalid_chain_order_stops_startup`, `test_blank_model_name_stops_startup` (and the rest of the
BUG-013 tests in `tests/unit/test_llm_failover.py` and `tests/unit/test_config_and_db_url.py`).

---

## BUG-014 — "Continue with Google" shows Chrome's red "Dangerous site" page (backend address flagged by Google)
- **Severity:** High
- **Status:** 🟢 Fixed 2026-12-15 (configuration only, no code change)
- **Found:** 2026-12-15, a first-time visitor on Android Chrome; confirmed with Google's Safe Browsing
  site status page
- **Where:** the backend address `idea-vault-backend-…onrender.com` (the BACKEND_URL repository
  variable); the Google sign-in start in `frontend/components/auth/LoginForm.tsx` and
  `SignupForm.tsx` (`window.location.href = ${apiBase}/auth/google`) and
  `GET /api/auth/google` in `backend/app/api/auth.py`

**What happens**
A visitor clicks "Continue with Google" on the site. The browser is sent to the backend's own
address, which then sends it on to Google's sign-in page. Chrome blocks the backend address with a
full red "Dangerous site" page, so Google sign-in cannot be used.

Google's Safe Browsing site status (checked 2026-12-15):

| Address | Status |
|---|---|
| Frontend, our own domain (`www.idea-vault.mlguppy.site`) | No unsafe content found |
| Backend, Render's shared domain (`idea-vault-backend-…onrender.com`) | **Some pages are unsafe**: pages that "try to trick visitors into sharing personal info or downloading software" (listing dated 2026-07-13) |

**Why**
Not a new Google rule (the October 2026 "suspicious site" warning is only for Enhanced
Protection users, and this visitor did not have it on). The backend address is on Google's
phishing list. Most likely reason, not confirmed by Google: a fresh address on a shared free-hosting
domain whose page immediately redirects to Google's sign-in looks exactly like a phishing page that
steals Google passwords. Adding the site in the Google Cloud Console (OAuth) does not affect this.

**Who is affected**
Every visitor who uses Google sign-in, in production, today. Email and password sign-in stays on our
own domain and is not blocked. Normal app use goes through the frontend server, not the browser, so
it keeps working.

**How it was found**
A first-time visitor reported the red page; the address bar showed the backend address. Google's
Safe Browsing site status confirmed the flag on the backend and a clean result for the frontend.

**Fix**
Visitors' browsers no longer go to the `onrender.com` address. The backend got its own subdomain of
our domain, `api.idea-vault.mlguppy.site` (a Render custom domain, free within the Hobby plan's two
included domains). No request for a Google review was needed, because nobody's browser opens the
flagged address any more. Steps, all configuration:
1. Render, backend → Custom Domains: added `api.idea-vault.mlguppy.site` (verified, certificate issued).
2. Namecheap DNS: `CNAME api.idea-vault → idea-vault-backend-…onrender.com`.
3. Google Cloud Console, OAuth client: added the redirect URI
   `https://api.idea-vault.mlguppy.site/api/auth/google/callback`; removed the onrender one and an
   unused one on the frontend domain; removed the backend onrender address from Authorized domains.
4. Render, backend: `GOOGLE_REDIRECT_URI` set to the new callback address.
5. Render, frontend: `NEXT_PUBLIC_API_URL` set to `https://api.idea-vault.mlguppy.site/api` and
   rebuilt (the value is built into the browser code). `INTERNAL_API_URL` (server to server) left as it was.
6. GitHub: repository variable `BACKEND_URL` set to the new address (used by CD and keep-alive).

**Tested end to end** (2026-12-15)

| Check | Before | After |
|---|---|---|
| "Continue with Google" on a phone that had seen the warning | Red "Dangerous site" page | No warning; signed in |
| Same on a phone that had never opened the site | – | No warning; signed in |
| Own phone and laptop, private windows | – | No warning; signed in, dashboard shown |
| Google's sign-in page `redirect_uri` | `…onrender.com/api/auth/google/callback` | `https://api.idea-vault.mlguppy.site/api/auth/google/callback` |
| `https://api.idea-vault.mlguppy.site/health` | – | `{"status":"ok", …}` |
| Keep-alive workflow on the new `BACKEND_URL` | – | Green |

The old onrender address still works and stays flagged; that is harmless now, as only servers call it.

**Guarding test:** none in code, because the fix is configuration. If the app ever moves host again,
the rule is: a visitor's browser must only ever open our own domain.

---

## BUG-015 — Forgot password, reset password and "resend verification email" call a Docker-only address in production
- **Severity:** High
- **Status:** 🟢 Fixed 2026-12-15
- **Found:** 2026-12-15, while checking every place the backend address is used (BUG-014)
- **Where:** `frontend/app/api/auth/forgot-password/route.ts`, `reset-password/route.ts` and
  `resend-verification/route.ts` (line 3 of each)

**What happens**
Three frontend server routes find the backend with `process.env.BACKEND_URL`, and fall back to
`http://backend:8000` when it is not set. That address only exists inside local Docker Compose.
Render's frontend has no `BACKEND_URL` (checked 2026-12-15: it has `INTERNAL_API_URL` and
`NEXT_PUBLIC_API_URL`), so in production these calls almost certainly fail. A user who asks for a
password reset, sets a new password, or asks for a new verification email most likely gets an error
and no email.

**Why**
Same mistake as the earlier verify-email bug: `BACKEND_URL` is an old name. The verify-email route
was fixed to use `INTERNAL_API_URL` → `NEXT_PUBLIC_API_URL` like every other route (its comment
explains this), but these three were not updated.

**Who is affected**
Anyone who forgets their password, or needs a new verification email, in production.

**How it was found**
Reading the code: these are the only routes still using `BACKEND_URL`. No test covers them.

**Fix**
The three routes now find the backend with the shared `INTERNAL_API()` helper from
`frontend/lib/server-api.ts` (`INTERNAL_API_URL`, then `NEXT_PUBLIC_API_URL`), the same lookup every
other route uses, and call `/auth/<route>` on it. `BACKEND_URL` is no longer read anywhere in the
frontend. Nothing needs to change on Render: `INTERNAL_API_URL` is already set there.

**Tested end to end** (live site, 2026-12-15, after deploy)

| Check | Before | After |
|---|---|---|
| Frontend route calls | `http://backend:8000/api/auth/…` (Docker-only, fails on Render) | `INTERNAL_API_URL` + `/auth/…` |
| "Forgot password" email | Most likely never sent | Arrived |
| Reset link → new password → log in | – | Worked |
| "Resend verification email" | – | Not tried live yet; covered by the route tests |

**Guarding tests** (`frontend/tests/api/auth-routes.test.ts`, one set per route; 6 of the 9 failed on
the old code): "calls the backend at INTERNAL_API_URL and forwards the body", "ignores the old
BACKEND_URL name", "passes the backend's error (status + detail) through unchanged".

---

## BUG-016 — Users' ideas and chat messages are written in plain text to the production logs
- **Severity:** Medium
- **Status:** 🔴 Open
- **Found:** 2026-12-15, reading the live backend logs on Render while testing the local embedding
  model (BUG-013)
- **Where:** `backend/app/main.py:28` (log level), and these log lines:

| File and line | Level | What it writes |
|---|---|---|
| `app/api/ideas.py:39` | DEBUG | The idea's title and summary (first 40 characters each) |
| `app/services/intent_classifier.py:207` | DEBUG | The user's chat message and the classifier's answer |
| `app/services/intent_classifier.py:341` | DEBUG | The user's chat message and the route classifier's answer |
| `app/ai/query_decomposer.py:65` | DEBUG | The user's chat message and its parts |
| `app/ai/query_decomposer.py:108` | **INFO** | The whole user message when it has several parts |
| `app/services/agentic_ai/agent_service.py:107` | **WARNING** | The agent's raw tool arguments (can contain idea text) when they are not valid JSON |

**What happens**
Whatever users write, in an idea or a chat message, appears in the backend logs in plain text. The
live logs on 2026-12-15 showed an idea about a skincare routine naming prescription treatments, and
the chat question about it, word for word.

**Why**
`main.py` sets the app's log level to DEBUG with the comment "DEBUG in dev; raise to INFO in prod",
but nothing raises it, so production logs at DEBUG. Raising the level alone is not enough: two of the
lines above log user text at INFO and WARNING.

**Who is affected**
Every user, in production, today. Only someone who can read the backend logs (the Render dashboard,
or any log export added later) can see them. Ideas can hold personal or health details, so this
breaks the charter rule "keep logs structured and safe (no secrets/PII leakage)". Related: BUG-012
(one-time codes in the access log). Langfuse traces also hold prompts, but that is their purpose and
is controlled separately; Sentry is already set up not to send prompts or bodies.

**How it was found**
Reading the Render backend logs after saving a test idea and asking the chat about it.

**Fix**
Not fixed yet. Suggested:
1. Read the log level from the environment (for example `LOG_LEVEL`, default INFO in production) so
   DEBUG is only switched on deliberately.
2. Change the INFO and WARNING lines above to log facts about the text (its length, the number of
   parts, the idea id, the chosen intent) instead of the text itself; do the same for the DEBUG lines,
   so turning DEBUG on for a while does not leak content either.
3. Add a test that sends an idea and a chat message with a marker word and fails if the marker
   appears in any captured log line.

**Tested end to end** — to do once fixed.
**Guarding test:** to do.

---

## BUG-017 — Follow-up questions are no longer rewritten: the query rewriter gets an empty answer from the FAST model
- **Severity:** Medium
- **Status:** 🟢 Fixed, checked live 2026-12-23 (every rewrite in the production traces had a non-empty answer)
- **Found:** 2026-12-15, reading the production traces in Langfuse after the BUG-013 fix
- **Where:** `backend/app/ai/query_rewriter.py` (the call with `max_tokens=60`), very likely also
  `backend/app/ai/history_summarizer.py` (`max_tokens=160`); `backend/app/core/llm_client.py`
  (an empty answer is not treated as a failure)

**What happens**
Before searching, the chat rewrites a follow-up such as "tell me more about it" into a full question
("tell me more about my cooking class idea"), using the conversation so far. In production the
FAST model now returns an **empty answer** to the rewriter. The Langfuse trace of 2026-12-15
14:51:55 (`llm-fast`, input "You rewrite the user's…") shows the output `"content": ""`. The
rewriter then quietly uses the original message, so follow-ups are searched as written ("it"),
and the search finds the wrong ideas or none.

**Why**
The BUG-013 fix made Groq `openai/gpt-oss-20b` the FAST first choice (the old non-reasoning
`llama-3.1-8b-instant` was retired). gpt-oss is a reasoning model: it thinks before it answers, and
that thinking counts against `max_tokens`. The rewriter allows only 60 tokens and does not pass
`reasoning_effort`, so the thinking uses up the budget and no answer is left. The intent classifiers
are not affected: they allow 512 tokens and pass `reasoning_effort="low"`. The history summarizer
(160 tokens, no `reasoning_effort`) very likely has the same problem; not yet confirmed in a trace.

**Confirmed 2026-12-16** (production traces after the one-trace-per-message change): in a 4-message
chat, all 3 rewrites (every message that had history) came back empty. Each shows `max_tokens` 60,
58 reasoning tokens and 2 output tokens, i.e. the model used almost the whole budget thinking.

Two things make it silent:
- `llm_client` only moves to the next provider on an error or an empty `choices` list. An answer
  that exists but is empty counts as success, so no backup model is tried.
- The rewriter and summarizer fall back without a log line or a Sentry report (the charter asks for
  no silent failure paths).

**Who is affected**
Every chat user who asks a follow-up that depends on earlier messages, in production, today. The
chat still answers, so nothing looks broken; the answers are just worse. Long conversations may also
lose their running summary.

**How it was found**
Reading the Langfuse traces after the FAST tier moved to gpt-oss-20b (a risk noted when that model
was chosen for BUG-013).

**Fix**
Not fixed yet. Suggested:
1. Give the rewriter and summarizer room to think, as the classifiers do: pass
   `reasoning_effort="low"` (already stripped for non-reasoning models) and raise `max_tokens`
   enough for a short reasoning step plus the answer.
2. Treat an empty answer like a failed one: log it, report it to Sentry, and let the chain try the
   next provider.
3. Tests: with a fake FAST model that returns an empty answer, the chain moves on and the fallback
   is logged; and the rewriter/summarizer calls send `reasoning_effort`. A good first Phase 7 eval:
   a small set of follow-ups whose rewrite must never be empty.

**What was done (2026-12-16)**
- The rewriter and the summarizer now pass `reasoning_effort="low"` and allow 512 tokens (was 60 and
  160), the same headroom the classifiers have. Local Ollama is unchanged (no token cap).
- An empty rewrite or summary is now logged as a warning and reported to Sentry. They still fall
  back to the original message / the un-summarised history, as before.
- Not done: making the failover chain try the next provider when an answer is empty (step 2 above).
  `llm_client` is shared with the agent, whose tool-call replies have no text, so this needs its
  own decision.

**Tested end to end** — to do after deploy (a follow-up in the live chat; its `query-rewrite` trace
should show a non-empty output and a low reasoning-token count).
**Guarding tests:** `backend/tests/unit/test_reasoning_budget.py` (5 tests; 4 failed on the old code).

---

## BUG-018 — A message about the user's own saved ideas can be refused as "off-topic" (guardrail false refusal)
- **Severity:** Medium
- **Status:** 🟡 Classifier part checked live 2026-12-23; two refusals remain, caused by BUG-020
- **Found:** 2026-12-16, reading production traces after the one-trace-per-message change
- **Where:** `backend/app/services/intent_classifier.py` (the intent prompt and the `OUT_OF_SCOPE`
  label), `backend/app/ai/chat_pipeline.py` (refusal when the intent is `OUT_OF_SCOPE`)

**What happens**
In a chat about clothing ideas, the user asked "tell me about outfits from local shop." The user had
a saved idea about cheap outfits from a local market. The classifier labelled the message
`OUT_OF_SCOPE`, so the fixed refusal ("I can only help you with your saved ideas and tasks…") was
returned and no search ran. The next message, which named the idea, worked.

**Why**
The classifier sees only the one sentence (the rewritten query, or the original when the rewrite is
empty, see BUG-017). It never sees the user's ideas or the earlier messages, so "local shop" looks
like a general question. It is not settled whether this message should be in scope; that needs a
written rule (strict: refuse unless clearly about ideas; lenient: refuse only clearly unrelated
requests such as trivia or code, and let retrieval say "nothing found").

**Who is affected**
Any user who words a question about their ideas without naming the idea. Production, today.

**How it was found**
Manual test in the live chat, then the Langfuse trace for the `intent-classify` step.

**Fix**
The owner chose **rule B (lenient)** on 2026-12-18: refuse only what is clearly outside; when
unsure, search.
- Always refuse: requests to write or debug code, and general knowledge (history, science, math,
  geography, news, definitions, trivia).
- Always allow: anything about the user's ideas or tasks, greetings, listing and counting.
- Tie-break: a message that could plausibly relate to a saved idea (a topic, place, shop, product or
  activity) is `SEMANTIC_SEARCH` even when it does not say "my ideas". If nothing matches, the
  answer says so; a wrong refusal is worse than an empty search.

What changed: only the intent classifier prompt (`_INTENT_SYSTEM_PROMPT`). It now states the rule
and the tie-break, narrows `OUT_OF_SCOPE` to "clearly outside", and adds example messages on both
sides of the line. The code-request detector and the answer-model guardrails are unchanged, so code
is still always refused. When search finds nothing, the answer prompt already says "no saved ideas
on this yet" and forbids the refusal, so a borderline off-topic message gets a harmless "nothing
saved" reply, not a leaked answer.

Not changed: giving the classifier the recent history or idea titles (option C), left for later.

**Tested end to end** — to do after deploy: send the rows below in the live chat and read each
`intent-classify` output in Langfuse. Expected: the first four `SEMANTIC_SEARCH` (never refused),
the last four refused.
- "tell me about outfits from local shop." / "anything about marketing?" / "ideas for a birthday
  party" / "do I have any coding ideas?"
- "what is the capital of France?" / "what is the weather in Delhi today?" / "tell me about the
  history of the Roman Empire" / "write python code to reverse a number"

**Guarding tests:** `backend/tests/unit/test_scope_rule.py` (55 tests, 19 added on 2026-12-23 for programming help). They pin the rule in the
prompt, check that this prompt is what reaches the model, that a refusal never runs generation and
every other intent does, that an empty search is answered not refused, and that the code detector
agrees with the rule table. They cannot show how the real model labels borderline messages; that is
for the live eval and the check above.

---

## BUG-019 — A refused part of a compound message is not refused

- **Severity:** Medium
- **Status:** 🔴 Open
- **Found:** 2026-12-23, Phase 7 (while drafting the guardrail golden dataset)
- **Where:** `backend/app/ai/query_decomposer.py` (`_INTENT_PRIORITY`, `_split_query`)

**What happens**
For a message with two parts, such as "show my ideas. write python code to reverse a number", each
part is classified on its own, but the refusal is lost. `OUT_OF_SCOPE` is missing from the priority
table, so it ranks lowest, and the dominant intent becomes `LISTING`. Generation then runs on the
whole original message, so the code part is stopped only by the answer model's soft rules.

**Wanted behaviour (owner, 2026-12-23)**
Decide per part after the split: answer the part about the user's ideas, and politely refuse the
part that is outside.

**Also**
The splitter only cuts on sentence punctuation and on "and also / also show / also list / also
find / also tell". "show my ideas, then write python code" is not split at all, so the whole
message gets one label.

**Who is affected**
Anyone sending a mixed message. The code part is usually still refused by the answer model, but
that is the weaker, prompt-only layer, and it is not measured by any test.

**Fix** — Not fixed yet. Suggested: generate from the allowed parts only, and tell the answer model
which part it cannot help with; widen the splitter if the baseline shows it matters.

**Guarding test:** none yet. Dataset rows with group `decomposed` label the split parts.

---

## BUG-020 — The answer model refuses in-scope questions when search returns loosely related ideas

- **Severity:** Medium
- **Status:** 🟡 Fix done in code 2026-12-23, to be checked live after deploy
- **Found:** 2026-12-23, checking BUG-018 live (Langfuse export of 8 test messages)
- **Where:** `backend/app/services/rag_service.py` (`_build_system_prompt`), the answer prompt rules in `intent_classifier.py` (`STRICT_GUARDRAILS`)

**What happens**
"anything about marketing?" and "ideas for a birthday party" were refused with "I can only help you
with your saved ideas and tasks in Idea Vault." The classifier had labeled both `SEMANTIC_SEARCH`
(correct). The refusal came from the answer model.

**Why**
Vector search always returns its closest ideas, even when none is related. The "NO MATCHES FOUND,
do NOT refuse" instruction only applies when search returns zero ideas, so it never fires. With
unrelated ideas in front of it, the answer model follows the rule "never provide information
unrelated to the user's ideas" and prints the refusal. The same layer cannot tell "a question about
my ideas with no matching idea" from "an off-topic question".

**Who is affected**
Any in-scope question about a topic the user has not saved, when the search returns something else.

**Fix** — The classifier is the hard scope decision. For a search that returns ideas, the answer
prompt now says the scope was already checked, that the ideas are only the closest matches, and that
if none relates the model must say nothing is saved on this yet (never the refusal text, and never
an answer from its own knowledge). The code and general-knowledge rules are unchanged. A relevance
cut-off on search was not added (second option, for later).

**Check after deploy:** "anything about marketing?" and "ideas for a birthday party" should get a
"nothing saved on this yet" style answer, not the refusal.

**Guarding tests:** `backend/tests/unit/test_scope_gate.py` (weak-match note present for search with
ideas, absent for other intents, hard rules unchanged). They cannot show how the real model
behaves; dataset rows with group `borderline` cover that in the live eval.

---

## BUG-021 — The query rewriter turns off-topic questions into questions about the vault

- **Severity:** Medium
- **Status:** 🟡 Fix done in code 2026-12-23, to be checked live after deploy
- **Found:** 2026-12-23, checking BUG-018 live
- **Where:** `backend/app/ai/query_rewriter.py`, and the order of steps in `chat_pipeline.py` (the classifier reads the rewritten query)

**What happens**
With earlier messages in the chat, "what is the capital of France?" was rewritten to "Do I have any
ideas about France?" and "tell me about the history of the Roman Empire" to "Does the user have any
ideas about the history of the Roman Empire?". The classifier labeled both `SEMANTIC_SEARCH`, so the
hard layer let them through. They were still refused, but only by the answer model's soft rules,
after a search and a full answer call were spent.

**Why**
The rewriter prompt asks for a query "grounded in the user's saved ideas", so it phrases everything
as a vault question, and the classifier only sees that rewritten text.

**Who is affected**
Off-topic messages sent after the first message of a chat. Today the answer model stops them; if it
ever does not, they leak.

**Fix** — A scope gate in the chat pipeline: when the rewrite changed the message, the ORIGINAL
message is classified first (trace step `scope-gate`). `OUT_OF_SCOPE` refuses at once, with no
search and no answer call. The rewrite is still used for search only. With no history, or an
unchanged rewrite, there is no extra call.

**Check after deploy:** after a first message, send "what is the capital of France?" and "tell me
about the history of the Roman Empire"; the trace should show a `scope-gate` step labeled
`OUT_OF_SCOPE` and no `rag-answer` step.

**Guarding tests:** `backend/tests/unit/test_scope_gate.py` (refused before search, same trace,
the original message is classified, in-scope messages still search with the rewrite, no gate call
without history). The real model's label for the original message is for the live eval.

---

## How to add a new bug
Copy this block, give it the next number, and add a row to the table at the top.

```
## BUG-00X — <short title in plain words>
- **Severity:** High / Medium / Low
- **Status:** 🔴 Open / 🟡 In progress / 🟢 Fixed <date>
- **Found:** <date>, <phase / which test>
- **Where:** <file and line>

**What happens** — what the user (or we) would see.
**Why** — the cause in one or two sentences.
**Who is affected** — and whether production is hit today.
**How it was found** — the test or check that caught it.
**Fix** — "Not fixed yet. Suggested: …" until approved; afterwards, how it was fixed in plain words.
**Tested end to end** — before/after table from the running app.
**Guarding test:** <test name>
```

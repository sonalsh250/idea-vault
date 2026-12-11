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
| BUG-005 | Login brute-force limit can be bypassed with a fake IP header | High | 🔴 Open |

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
- **Status:** 🔴 Open — logged, not fixed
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

**Fix**
Not fixed yet. Suggested: only trust the IP that Render's proxy adds (the last entry in the
header, or let uvicorn handle it with `--proxy-headers` and Render's address range), never the
whole header; then add a test that sends fake headers and expects a 429.

**Guarding test:** none yet; planned with the Phase 2 integration tests (needs Redis).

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

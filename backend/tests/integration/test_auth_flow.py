"""Account lifecycle through the real API: register, verify, login, refresh, logout,
password reset/change, and brute-force limits (real Redis)."""

from sqlalchemy import text

from tests.integration.conftest import DEFAULT_PASSWORD, fresh_ip


async def _register(client, email, password=DEFAULT_PASSWORD):
    return await client.post(
        "/api/auth/register", json={"email": email, "password": password}, headers={"X-Forwarded-For": fresh_ip()}
    )


async def _login(client, email, password=DEFAULT_PASSWORD, ip=None):
    return await client.post(
        "/api/auth/login", json={"email": email, "password": password}, headers={"X-Forwarded-For": ip or fresh_ip()}
    )


async def _refresh_with(new_client, refresh_token: str):
    """Try a refresh from a clean client holding only the given cookie."""
    client = new_client()
    client.cookies.set("refresh_token", refresh_token)
    return await client.post("/api/auth/refresh")


# ── Registration & verification ─────────────────────────────────────────────
async def test_login_is_blocked_until_email_is_verified(new_client, outbox):
    client = new_client()
    assert (await _register(client, "new@example.com")).status_code == 201
    assert (await _login(client, "new@example.com")).status_code == 403

    r = await client.get("/api/auth/verify-email", params={"token": outbox.verification["new@example.com"]})
    assert r.status_code == 200
    assert (await _login(client, "new@example.com")).status_code == 200


async def test_verification_link_works_only_once(new_client, outbox):
    client = new_client()
    await _register(client, "once@example.com")
    token = outbox.verification["once@example.com"]
    assert (await client.get("/api/auth/verify-email", params={"token": token})).status_code == 200
    assert (await client.get("/api/auth/verify-email", params={"token": token})).status_code == 400


async def test_garbage_verification_token_is_rejected(new_client):
    r = await new_client().get("/api/auth/verify-email", params={"token": "not-a-real-token"})
    assert r.status_code == 400


async def test_registering_a_verified_email_again_is_rejected(alice, new_client):
    assert (await _register(new_client(), alice.email)).status_code == 409


async def test_password_is_never_returned(new_client):
    r = await _register(new_client(), "secret@example.com")
    assert "hashed_password" not in r.json()
    assert DEFAULT_PASSWORD not in r.text


# ── Tokens & cookies ────────────────────────────────────────────────────────
async def test_refresh_token_only_travels_as_an_httponly_cookie(make_user):
    user = await make_user("cookie@example.com")
    r = await _login(user.client, user.email)
    assert set(r.json()) <= {"access_token", "token_type"}
    assert "refresh_token" not in r.text
    set_cookie = r.headers["set-cookie"].lower()
    assert "refresh_token=" in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie


async def test_refresh_issues_a_working_access_token(alice):
    r = await alice.client.post("/api/auth/refresh")
    assert r.status_code == 200
    me = await alice.client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.status_code == 200


async def test_refresh_without_or_with_unknown_cookie_is_rejected(new_client):
    client = new_client()
    assert (await client.post("/api/auth/refresh")).status_code == 401
    assert (await _refresh_with(new_client, "made-up")).status_code == 401


async def test_logout_revokes_the_refresh_token(alice, new_client):
    old_cookie = alice.client.cookies.get("refresh_token")
    assert (await alice.post("/api/auth/logout")).status_code == 200
    assert (await _refresh_with(new_client, old_cookie)).status_code == 401


async def test_protected_routes_reject_missing_or_bad_tokens(new_client):
    client = new_client()
    assert (await client.get("/api/auth/me")).status_code in (401, 403)
    assert (await client.get("/api/auth/me", headers={"Authorization": "Bearer nope"})).status_code == 401


async def test_disabled_account_is_refused_even_with_a_valid_token(alice, databases):
    async with databases["engine"].begin() as conn:
        await conn.execute(text("UPDATE users SET is_active = false WHERE email = :e"), {"e": alice.email})
    assert (await alice.get("/api/auth/me")).status_code == 403


# ── Password reset & change ─────────────────────────────────────────────────
async def test_password_reset_flow(alice, outbox, new_client):
    client = new_client()
    r = await client.post(
        "/api/auth/forgot-password", json={"email": alice.email}, headers={"X-Forwarded-For": fresh_ip()}
    )
    assert r.status_code == 200
    token = outbox.password_reset[alice.email]

    r = await client.post("/api/auth/reset-password", json={"token": token, "new_password": "Brand-new1"})
    assert r.status_code == 200
    assert (await _login(client, alice.email, DEFAULT_PASSWORD)).status_code == 401
    assert (await _login(client, alice.email, "Brand-new1")).status_code == 200
    # The reset link is single-use.
    r = await client.post("/api/auth/reset-password", json={"token": token, "new_password": "Another-1x"})
    assert r.status_code == 400


async def test_forgot_password_does_not_reveal_whether_an_email_exists(alice, new_client):
    client = new_client()
    known = await client.post(
        "/api/auth/forgot-password", json={"email": alice.email}, headers={"X-Forwarded-For": fresh_ip()}
    )
    unknown = await client.post(
        "/api/auth/forgot-password", json={"email": "nobody@example.com"}, headers={"X-Forwarded-For": fresh_ip()}
    )
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()


async def test_changing_password_logs_out_other_sessions(alice, new_client):
    old_cookie = alice.client.cookies.get("refresh_token")
    r = await alice.post(
        "/api/profile/change-password", json={"current_password": DEFAULT_PASSWORD, "new_password": "Changed-pw1"}
    )
    assert r.status_code == 200, r.text
    assert (await _refresh_with(new_client, old_cookie)).status_code == 401


async def test_resetting_password_logs_out_existing_sessions(alice, bob, outbox, new_client):
    # Regression for BUG-006: a stolen session must stop working once the owner resets the password.
    stolen_cookie = alice.client.cookies.get("refresh_token")
    bobs_cookie = bob.client.cookies.get("refresh_token")
    client = new_client()
    await client.post("/api/auth/forgot-password", json={"email": alice.email}, headers={"X-Forwarded-For": fresh_ip()})
    await client.post(
        "/api/auth/reset-password", json={"token": outbox.password_reset[alice.email], "new_password": "Brand-new1"}
    )
    assert (await _refresh_with(new_client, stolen_cookie)).status_code == 401
    # The owner can sign in again with the new password, and other users keep their sessions.
    assert (await _login(client, alice.email, "Brand-new1")).status_code == 200
    assert (await _refresh_with(new_client, bobs_cookie)).status_code == 200


# ── Brute-force limits (real Redis) ─────────────────────────────────────────
async def test_per_account_login_limit_ignores_spoofed_ips(alice, new_client):
    client = new_client()
    statuses = [(await _login(client, alice.email, "Wrong-pass1")).status_code for _ in range(6)]
    assert statuses == [401] * 5 + [429]
    # Other accounts are unaffected.
    assert (await _login(client, "someone@example.com", "Wrong-pass1")).status_code == 401


async def test_per_ip_limit_still_applies_without_spoofing(new_client):
    client = new_client()
    statuses = [
        (await _login(client, f"x{i}@example.com", "Wrong-pass1", ip="203.0.113.7")).status_code for i in range(6)
    ]
    assert statuses == [401] * 5 + [429]

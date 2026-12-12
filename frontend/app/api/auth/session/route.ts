import { NextResponse } from "next/server";

/**
 * DELETE /api/auth/session
 * Clears both auth cookies (used after deleting the account).
 *
 * This route can only clear cookies. A POST that set an access-token cookie
 * existed here but had no caller, so it was removed: one less route that can
 * write login cookies. Login cookies are set only by /api/auth/login,
 * /api/auth/oauth-token and /api/auth/refresh.
 */
export async function DELETE() {
  const res = NextResponse.json({ ok: true });
  res.cookies.delete("access_token");
  res.cookies.delete("refresh_token");
  return res;
}

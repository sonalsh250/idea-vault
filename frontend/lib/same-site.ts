/**
 * lib/same-site.ts
 *
 * Guard for BFF routes that SET login cookies (login, Google token exchange,
 * session). Without it, a page on another website could submit a hidden form
 * to these routes and silently sign the visitor into the attacker's account
 * ("login CSRF"). Next.js checks the Origin header automatically only for
 * Server Actions, not for route handlers, so these routes do it themselves.
 *
 * Two checks, either one is enough to block a cross-site form:
 *   1. The body must be JSON. HTML forms can only send text/plain,
 *      application/x-www-form-urlencoded or multipart/form-data, and a
 *      cross-site fetch with application/json triggers a CORS preflight that
 *      these routes never approve.
 *   2. If the browser sent an Origin header, its host must be this site's host.
 *      (Non-browser clients may omit Origin; they cannot carry a victim's
 *      cookies anyway, so they are not a CSRF risk.)
 */
import { NextRequest, NextResponse } from "next/server";

export function rejectCrossSite(req: NextRequest): NextResponse | null {
  const contentType = req.headers.get("content-type") ?? "";
  if (!contentType.toLowerCase().startsWith("application/json")) {
    return NextResponse.json({ error: "Unsupported content type" }, { status: 415 });
  }

  const origin = req.headers.get("origin");
  if (origin) {
    // Behind a proxy (e.g. Render) the public host arrives in X-Forwarded-Host.
    const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? req.nextUrl.host;
    let originHost: string | null = null;
    try {
      originHost = new URL(origin).host;
    } catch {
      originHost = null; // "null" or malformed Origin
    }
    if (!originHost || originHost !== host) {
      return NextResponse.json({ error: "Cross-site request refused" }, { status: 403 });
    }
  }

  return null;
}

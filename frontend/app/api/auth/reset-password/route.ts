import { NextRequest, NextResponse } from "next/server";

import { INTERNAL_API } from "@/lib/server-api";

/**
 * POST /api/auth/reset-password
 * Body: { token: string; new_password: string }
 *
 * Proxies to FastAPI. On success the user is redirected to /login.
 */
export async function POST(req: NextRequest) {
  const body = await req.json();

  const res = await fetch(`${INTERNAL_API()}/auth/reset-password`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  const data = await res.json();
  return NextResponse.json(data, { status: res.status });
}

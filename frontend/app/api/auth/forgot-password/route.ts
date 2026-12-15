import { NextRequest, NextResponse } from "next/server";

import { INTERNAL_API } from "@/lib/server-api";

/**
 * POST /api/auth/forgot-password
 * Body: { email: string }
 *
 * Proxies to FastAPI. Always returns 200 so the frontend can show a generic
 * "check your inbox" message without leaking whether the email is registered.
 */
export async function POST(req: NextRequest) {
  const body = await req.json();

  const res = await fetch(`${INTERNAL_API()}/auth/forgot-password`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  const data = await res.json();
  return NextResponse.json(data, { status: res.status });
}

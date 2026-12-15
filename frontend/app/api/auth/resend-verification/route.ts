import { NextRequest, NextResponse } from "next/server";

import { INTERNAL_API } from "@/lib/server-api";

/**
 * POST /api/auth/resend-verification
 * Body: { email: string }
 *
 * Proxies to FastAPI. Always returns 200 regardless of whether the email
 * is registered — prevents account-enumeration attacks.
 */
export async function POST(req: NextRequest) {
  const body = await req.json();

  const res = await fetch(`${INTERNAL_API()}/auth/resend-verification`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  const data = await res.json();
  return NextResponse.json(data, { status: res.status });
}

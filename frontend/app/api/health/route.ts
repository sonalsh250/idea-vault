import { NextResponse } from "next/server";

// Read the environment on every request, never at build time: Render sets
// RENDER_GIT_COMMIT when it starts the deployed container, and the post-deploy
// smoke job (.github/workflows/cd.yml) polls this until it shows the new commit.
export const dynamic = "force-dynamic";

export async function GET() {
  return NextResponse.json(
    { status: "ok", commit: process.env.RENDER_GIT_COMMIT || "unknown" },
    { headers: { "cache-control": "no-store" } },
  );
}

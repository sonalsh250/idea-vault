import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Setup follows Next.js 16's bundled guide (node_modules/next/dist/docs/01-app/02-guides/testing/vitest.md),
// except that the "@/..." path alias is resolved by Vite's built-in tsconfig support
// instead of the separate vite-tsconfig-paths plugin.
// Server-side files (middleware, route handlers) opt into the Node environment
// per file with a `// @vitest-environment node` comment.
export default defineConfig({
  plugins: [react()],
  resolve: { tsconfigPaths: true },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    include: ["tests/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    env: {
      // Same value the backend would use to sign tokens in tests; never a real secret.
      JWT_SECRET: "test-secret-key-not-for-production-0123456789abcdef",
      INTERNAL_API_URL: "http://backend.test/api",
    },
    coverage: {
      provider: "v8",
      include: ["middleware.ts", "lib/**", "app/api/**", "components/**"],
      exclude: ["components/ui/**"],
      // Coverage may only go up: floors are today's measured values rounded down
      // (Readme/pipeline.md §13.1). Raise them as tests are added.
      thresholds: { statements: 36, branches: 31, functions: 26, lines: 37 },
    },
  },
});

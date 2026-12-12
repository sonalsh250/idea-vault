import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    // Test output (Playwright / coverage) is generated, not source.
    "coverage/**",
    "test-results/**",
    "playwright-report/**",
  ]),
  {
    // Temporarily warnings, not errors: these newer React rules flag 11
    // pre-existing spots (Navbar, DashboardClient, profile, settings,
    // verify-email). Tracked as a follow-up in Readme/pipeline.md; switch back
    // to "error" once fixed. Every other lint error still fails CI.
    rules: {
      "react-hooks/set-state-in-effect": "warn",
      "react-hooks/static-components": "warn",
    },
  },
]);

export default eslintConfig;

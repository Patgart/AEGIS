import { defineConfig, globalIgnores } from "eslint/config";
import tseslint from "typescript-eslint";

export default defineConfig(
  globalIgnores(["dist", "playwright-report", "test-results"]),
  { files: ["**/*.js", "**/*.mjs"], rules: { "no-unused-vars": "error" } },
  { files: ["**/*.ts", "**/*.tsx"], extends: [tseslint.configs.recommended] },
);

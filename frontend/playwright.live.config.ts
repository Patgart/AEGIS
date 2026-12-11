import { defineConfig } from "@playwright/test";

const origin = process.env.AEGIS_LIVE_TEST_ORIGIN;
if (!origin || !/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(origin)) {
  throw new Error("Run the live suite with npm run test:live (isolated loopback Compose stack).");
}

const browserName = process.env.AEGIS_LIVE_TEST_BROWSER ?? "chromium";
if (browserName !== "chromium" && browserName !== "firefox") throw new Error("Unsupported live browser.");

export default defineConfig({
  testMatch: browserName === "firefox" ? "**/sign-in-firefox.spec.ts" : "**/administration.spec.ts",
  testDir: "./tests/live",
  workers: 1,
  timeout: 45_000,
  use: { browserName, baseURL: origin, viewport: { width: 360, height: 800 } },
});

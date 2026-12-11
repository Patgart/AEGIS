import { defineConfig } from "@playwright/test";

const origin = process.env.AEGIS_LIVE_TEST_ORIGIN;
if (!origin || !/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(origin)) {
  throw new Error("Run the live suite with npm run test:live (isolated loopback Compose stack).");
}

export default defineConfig({
  testDir: "./tests/live",
  workers: 1,
  timeout: 45_000,
  use: { baseURL: origin, viewport: { width: 360, height: 800 } },
});

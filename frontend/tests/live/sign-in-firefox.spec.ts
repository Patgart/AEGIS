import { expect, test } from "@playwright/test";
import type { Page, Response } from "@playwright/test";

const password = process.env.AEGIS_LIVE_TEST_PASSWORD;
if (!password) throw new Error("Run the Firefox suite with npm run test:live -- firefox.");

async function submitSignIn(page: Page) {
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.getByLabel("Login").fill("ac05-operator");
  await page.getByLabel("Password").fill(password!);
  const pending = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/v1/session" && response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Sign in" }).click();
  return pending;
}

async function record(response: Response, endpoint: string, browserVersion: string, configuredOrigin: string) {
  const observedOrigin = await response.request().headerValue("origin");
  const browserOrigin = new URL(response.url()).origin;
  console.log(JSON.stringify({
    browser: "Firefox", browserVersion, configuredOrigin, browserOrigin, observedOrigin,
    method: response.request().method(), endpoint, status: response.status(),
  }));
  return observedOrigin;
}

test("Firefox signs in at the configured origin and reads the selected tenant", async ({ page, browser, baseURL }) => {
  await page.goto("/");
  const login = await submitSignIn(page);
  const origin = await record(login, "/api/v1/session", browser.version(), baseURL!);
  expect(origin).toBe(baseURL);
  expect(login.status()).toBe(200);
  const tenantRead = page.waitForResponse((response) =>
    response.request().method() === "GET" && /^\/api\/v1\/tenants\/[^/]+\/(domains|memberships)$/.test(new URL(response.url()).pathname),
  );
  await page.getByLabel("Tenant").selectOption({ label: "AC05 Admin" });
  const response = await tenantRead;
  const endpoint = new URL(response.url()).pathname.replace(/\/tenants\/[^/]+/, "/tenants/{tenant_id}");
  await record(response, endpoint, browser.version(), baseURL!);
  expect(response.status()).toBe(200);
  await expect(page.getByText("No domains registered in this tenant.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Members" })).toBeVisible();
});

test("Firefox sign-in at a different loopback hostname is denied", async ({ page, browser, baseURL }) => {
  const alias = new URL(baseURL!);
  alias.hostname = "localhost";
  await page.goto(alias.href);
  const login = await submitSignIn(page);
  const origin = await record(login, "/api/v1/session", browser.version(), baseURL!);
  expect(origin).toBe(alias.origin);
  expect(login.status()).toBe(403);
  expect((await login.json()).error?.code).toBe("csrf_failed");
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByLabel("Tenant")).toHaveCount(0);
});

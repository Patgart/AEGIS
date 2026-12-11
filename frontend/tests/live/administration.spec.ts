import { writeFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const password = process.env.AEGIS_LIVE_TEST_PASSWORD;
const adminPassword = process.env.AEGIS_LIVE_TEST_ADMIN_PASSWORD;
const dnsFile = process.env.AEGIS_LIVE_TEST_DNS_FILE;
const operator = "ac05-operator";
const member = "ac05-member";
const adminTenant = "AC05 Admin";
const viewerTenant = "AC05 Viewer";
if (!password || !dnsFile || !adminPassword) throw new Error("Run the live suite with npm run test:live.");

async function signIn(page: Page) {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  for (let i = 0; i < 3; i++) await page.keyboard.press("Tab");
  await expect(page.getByLabel("Login")).toBeFocused();
  await page.keyboard.type(operator);
  await page.keyboard.press("Tab");
  await page.keyboard.type(password!);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Security workspace" })).toBeFocused();
  const sessionCookie = (await page.context().cookies()).find(({ name }) => name === "__Host-aegis_session");
  expect(sessionCookie?.secure).toBe(true);
  expect(sessionCookie?.httpOnly).toBe(true);
  await page.keyboard.press("Tab");
  const tenant = page.getByLabel("Tenant");
  await expect(tenant).toBeFocused();
  await tenant.press("Home");
  await tenant.press("ArrowDown");
  await expect(tenant.locator("option:checked")).toHaveText(adminTenant);
}

for (const change of ["demotion", "removal"] as const) {
  test(`refreshes tenant access after another administrator performs a ${change}`, async ({ page, browser, baseURL }) => {
    const tenantName = change === "demotion" ? "AC05 Demotion" : "AC05 Revocation";
    await signIn(page);
    await page.getByLabel("Tenant").selectOption({ label: tenantName });
    await expect(page.getByRole("button", { name: "Add domain" })).toBeEnabled();

    const admin = await browser.newContext({ baseURL });
    try {
      const other = await admin.newPage();
      await other.goto("/");
      await other.getByLabel("Login").fill("ac05-first-admin");
      await other.getByLabel("Password").fill(adminPassword!);
      await other.getByRole("button", { name: "Sign in" }).click();
      await other.getByLabel("Tenant").selectOption({ label: tenantName });
      if (change === "demotion") {
        await other.getByLabel(`Role for ${operator}`, { exact: true }).selectOption("viewer");
        await other.getByRole("button", { name: `Save role for ${operator}` }).click();
        await expect(other.getByText(`Updated the role for ${operator}.`)).toBeVisible();
      } else {
        other.once("dialog", (dialog) => void dialog.accept());
        await other.getByRole("button", { name: `Remove ${operator}` }).click();
        await expect(other.getByText(`Removed ${operator}.`)).toBeVisible();
      }

      await page.getByLabel("Domain name").fill("stale-access.example");
      await page.getByRole("button", { name: "Add domain" }).click();
      const notice = change === "demotion" ? "Your permissions for this tenant changed."
        : "You no longer have access to the selected tenant.";
      await expect(page.getByText(notice)).toBeVisible();
      await expect(page.getByRole("button", { name: "Add domain" })).toHaveCount(0);
      await expect(page.getByRole("button", { name: /Save role|Remove/ })).toHaveCount(0);
      await expect(page.getByText("stale-access.example", { exact: true })).toHaveCount(0);
      const options = page.getByLabel("Tenant").locator("option");
      if (change === "demotion") {
        await expect(page.getByLabel("Tenant").locator("option:checked")).toHaveText(tenantName);
        await expect(page.getByText("No domains registered in this tenant.")).toBeVisible();
      } else {
        await expect(options.filter({ hasText: tenantName })).toHaveCount(0);
        await expect(page.getByRole("heading", { name: "Domains" })).toHaveCount(0);
      }
    } finally {
      await admin.close();
    }
  });
}

async function addDomain(page: Page, name: string) {
  const input = page.getByLabel("Domain name");
  await expect(page.getByRole("button", { name: "Add domain" })).toBeEnabled();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Sign out" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(input).toBeFocused();
  await page.keyboard.type(name);
  await page.keyboard.press("Enter");
  const proof = page.getByRole("region", { name, exact: true });
  await expect(proof.getByRole("heading")).toBeFocused();
  return proof;
}

test("AC-05 signs in, verifies a domain with the live API, and manages membership", async ({ page }) => {
  await signIn(page);
  const name = "keyboard-proof.example";
  const proof = await addDomain(page, name);
  await page.keyboard.press("Tab");
  await expect(proof.getByRole("button", { name: "Generate TXT record" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(proof.getByText("Record value")).toBeVisible();
  const [record, type, value] = await proof.locator("dd code").allTextContents();
  expect(record).toBe(`_aegis-challenge.${name}`);
  expect(type).toBe("TXT");
  expect(Boolean(value)).toBe(true);

  const check = proof.getByRole("button", { name: "Check TXT record" });
  await page.keyboard.press("Tab");
  await expect(check).toBeFocused();
  for (const [answer, message] of [
    [[], "No TXT record was found."],
    [["synthetic-nonmatching-value"], "The TXT record does not match"],
    ["unavailable", "The DNS resolver is unavailable"],
    [[value], "Domain ownership verified."],
  ] as const) {
    await writeFile(dnsFile!, JSON.stringify({ [record]: answer }));
    await page.keyboard.press("Enter");
    await expect(page.getByText(message, { exact: false }).first()).toBeVisible();
  }
  await expect(proof.getByText("Record value")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);

  const role = (login: string) => page.getByLabel(`Role for ${login}`, { exact: true });
  await role(operator).selectOption("viewer");
  await page.getByRole("button", { name: `Save role for ${operator}` }).click();
  await expect(page.getByText("Keep at least one active administrator", { exact: false })).toBeVisible();
  await role(member).selectOption("tenant_admin");
  await page.getByRole("button", { name: `Save role for ${member}` }).click();
  await expect(page.getByText(`Updated the role for ${member}.`)).toBeVisible();
  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: `Remove ${member}` }).click();
  await expect(page.getByText(`Removed ${member}.`)).toBeVisible();
  await expect(role(member)).toHaveCount(0);

  await page.getByLabel("Tenant").selectOption({ label: viewerTenant });
  await expect(page.getByText("No domains registered in this tenant.")).toBeVisible();
  await expect(page.getByText(name, { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Add domain" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Save role|Remove/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByText("You signed out.")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

for (const exit of ["switch tenant", "sign out"] as const) {
  test(`AC-05 suppresses an actual backend response after ${exit}`, async ({ page }) => {
    if (exit === "sign out") {
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.emulateMedia({ colorScheme: "dark" });
    }
    await page.addInitScript(() => {
      const fetch = window.fetch.bind(window);
      window.fetch = (input, init) => typeof input === "string" && /\/domains(?:\?|$)/.test(input) && init?.method === "GET"
        ? fetch(input, { ...init, signal: undefined })
        : fetch(input, init);
    });
    await signIn(page);
    const name = exit === "switch tenant" ? "switch-isolation.example" : "logout-isolation.example";
    await addDomain(page, name);
    const tenant = page.getByLabel("Tenant");
    const adminId = await tenant.inputValue();
    await tenant.selectOption({ label: viewerTenant });
    await expect(page.getByText("No domains registered in this tenant.")).toBeVisible();

    let start!: () => void;
    let release!: () => void;
    const ready = new Promise<void>((resolve) => { start = resolve; });
    const holding = new Promise<void>((resolve) => { release = resolve; });
    const path = `/api/v1/tenants/${adminId}/domains`;
    await page.route((url) => url.pathname === path, async (route) => {
      const actual = await route.fetch();
      expect(actual.status()).toBe(200);
      const { items } = await actual.json();
      expect(items.some((item: { name: string }) => item.name === name)).toBe(true);
      start();
      await holding;
      await route.fulfill({ response: actual });
    }, { times: 1 });
    await tenant.selectOption(adminId);
    await ready;
    if (exit === "switch tenant") {
      await tenant.selectOption({ label: viewerTenant });
      await expect(page.getByText("No domains registered in this tenant.")).toBeVisible();
    } else {
      await page.getByRole("button", { name: "Sign out" }).click();
      await expect(page.getByText("You signed out.")).toBeVisible();
    }
    const late = page.waitForResponse((response) => new URL(response.url()).pathname === path);
    release();
    await (await late).finished();
    await expect(page.getByText(name, { exact: true })).toHaveCount(0);
    if (exit === "sign out") {
      await expect(page.locator(".app")).toHaveCSS("color-scheme", "dark");
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1440);
    }
  });
}

import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import type { Page, Route } from "@playwright/test";

type Scenario = {
  name: string;
  request: { body?: unknown; path_params?: Record<string, string>; query?: Record<string, string | number> };
  response: { status: number; body?: unknown; headers?: Record<string, string> };
};
type Operation = { operation: string; path: string; method: string; scenarios: Scenario[] };

function scenarios(name: string): Operation[] {
  return JSON.parse(readFileSync(new URL(`../../../contracts/phase1/fixtures/${name}.json`, import.meta.url), "utf8")).operations;
}

const [signIn, current, signOut] = scenarios("session");
const [listMembers, updateMember, deleteMember] = scenarios("memberships");
const domains = scenarios("domains");
const [listDomains, createDomain, , issueChallenge, verifyDomain] = domains;

function sample(operation: Operation, name: string): Scenario {
  const found = operation.scenarios.find((scenario) => scenario.name === name);
  if (!found) throw new Error(`Fixture ${operation.operation}/${name} unavailable`);
  return found;
}

const actor = sample(current, "success").response.body as {
  memberships: { tenant_id: string; tenant_name: string; role: string }[];
  csrf_token: string;
};
const admin = actor.memberships.find((membership) => membership.role === "tenant_admin")!;
const viewer = actor.memberships.find((membership) => membership.role === "viewer")!;
const credentials = sample(signIn, "success").request.body as { login: string; password: string };

function fixturePath(operation: Operation, example: Scenario) {
  return operation.path.replace(/\{([^}]+)\}/g, (_, key) => example.request.path_params?.[key] ?? "");
}

async function serve(route: Route, operation: Operation, name: string) {
  const example = sample(operation, name);
  const request = route.request();
  expect(new URL(request.url()).pathname).toBe(fixturePath(operation, example));
  expect(request.method()).toBe(operation.method);
  if (example.request.body != null) expect(request.postDataJSON()).toEqual(example.request.body);
  if (request.method() !== "GET" && operation !== signIn) {
    expect(await request.headerValue("x-csrf-token")).toBe(actor.csrf_token);
  }
  const cursor = example.request.query?.cursor;
  expect(new URL(request.url()).searchParams.get("cursor")).toBe(cursor === undefined ? null : String(cursor));
  await route.fulfill({
    status: example.response.status,
    headers: example.response.headers,
    ...(example.response.body != null ? { json: example.response.body } : {}),
  });
}

async function setup(page: Page, options: {
  initialSession?: boolean;
  verify?: string[];
  domainList?: string;
  createDomain?: string;
  onSessionGet?: () => void;
  onCreateDomain?: () => void;
  rejectFirstSignOut?: boolean;
  holdDomains?: Promise<void>;
  onDomainRequest?: () => void;
} = {}) {
  let loggedIn = options.initialSession ?? false;
  let rejectSignOut = options.rejectFirstSignOut;
  const verify = [...(options.verify ?? ["verified"])];
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    if (url.pathname === current.path) {
      if (method === "GET") {
        options.onSessionGet?.();
        return serve(route, current, loggedIn ? "success" : "expired");
      }
      if (method === "POST") {
        if (request.postDataJSON().password !== credentials.password) {
          return route.fulfill({ status: 401, json: sample(signIn, "invalid_credentials").response.body });
        }
        loggedIn = true;
        return serve(route, signIn, "success");
      }
      if (rejectSignOut) {
        rejectSignOut = false;
        return serve(route, signOut, "csrf_failed");
      }
      loggedIn = false;
      return serve(route, signOut, "success");
    }

    const [tenantId, area, item, action] = url.pathname.split("/").slice(4);
    if (area === "domains") {
      if (method === "GET" && !item) {
        const isAdmin = tenantId === admin.tenant_id;
        if (isAdmin && options.holdDomains) {
          options.onDomainRequest?.();
          await options.holdDomains;
        }
        const scenario = isAdmin
          ? (url.searchParams.has("cursor") ? "last_page" : options.domainList ?? "first_page")
          : "empty";
        if (scenario === "non_member_tenant") {
          return route.fulfill({ status: 404, json: sample(listDomains, scenario).response.body });
        }
        return serve(route, listDomains, scenario);
      }
      if (action === "challenge") return serve(route, issueChallenge, "success");
      if (action === "verify") return serve(route, verifyDomain, verify.shift() ?? "verified");
      options.onCreateDomain?.();
      return serve(route, createDomain, options.createDomain ?? "success_unicode");
    }
    if (area === "memberships") {
      if (method === "GET") return serve(route, listMembers,
        tenantId === viewer.tenant_id ? "viewer_reads" : url.searchParams.has("cursor") ? "last_page" : "first_page");
      if (method === "PATCH") return serve(route, updateMember,
        item === sample(updateMember, "success").request.path_params?.account_id ? "success" : "last_admin");
      return serve(route, deleteMember, "success");
    }
    throw new Error(`Unexpected fixture request ${method} ${url.pathname}`);
  });
}

test("keyboard sign-in, tenant selection and DNS proof work at 360 px", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await setup(page, { verify: ["pending", "mismatch", "dns_unavailable", "rate_limited", "expired", "verified"] });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  for (let i = 0; i < 3; i++) await page.keyboard.press("Tab");
  await expect(page.getByLabel("Login")).toBeFocused();
  await page.keyboard.type(credentials.login);
  await page.keyboard.press("Tab");
  await page.keyboard.type(credentials.password);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Security workspace" })).toBeFocused();
  // The heading takes focus as sign-in resolves; wait for the signed-in view to render
  // before tabbing, or a fast Tab can land in the outgoing sign-in form.
  await expect(page.getByLabel("Tenant")).toBeEnabled();
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Tenant")).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByLabel("Tenant")).toHaveValue(admin.tenant_id);
  await expect(page.getByText("example.com", { exact: true })).toBeVisible();
  await page.getByLabel("Domain name").focus();
  await page.keyboard.type((sample(createDomain, "success_unicode").request.body as { name: string }).name);
  await page.keyboard.press("Enter");
  const proof = page.getByRole("region", { name: "bücher.example" });
  await expect(proof.getByRole("heading")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(proof.getByRole("button", { name: "Generate TXT record" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(proof.getByText("Record value")).toBeVisible();
  const check = proof.getByRole("button", { name: "Check TXT record" });
  for (const text of [
    "No TXT record was found.", "The TXT record does not match", "The DNS resolver is unavailable",
    "Too many attempts. Try again in", "The TXT record challenge expired",
  ]) {
    await check.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByText(text, { exact: false })).toBeVisible();
  }
  await proof.getByRole("button", { name: "Replace TXT record" }).focus();
  await page.keyboard.press("Enter");
  await expect(proof.getByText("Record value")).toBeVisible();
  await check.focus();
  await page.keyboard.press("Enter");
  await expect(proof.getByText("Domain ownership verified.")).toBeVisible();
  await expect(proof.getByText("Record value")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
  expect(await page.evaluate(() => [...Array(localStorage.length)].map((_, i) => localStorage.key(i)))).toEqual([]);
});

test("member management follows capabilities and role changes honor the last-admin response", async ({ page }) => {
  await setup(page, { initialSession: true });
  await page.goto("/");
  await page.getByLabel("Tenant").selectOption(viewer.tenant_id);
  await expect(page.getByText("No domains registered in this tenant.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Add domain" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Save role|Remove/ })).toHaveCount(0);
  await page.getByLabel("Tenant").selectOption(admin.tenant_id);
  await expect(page.getByRole("button", { name: "Add domain" })).toBeVisible();
  await page.getByRole("button", { name: "Load more domains" }).click();
  await expect(page.getByText("bücher.example", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Load more members" }).click();
  await page.getByLabel("Role for carol", { exact: true }).selectOption("viewer");
  await page.getByRole("button", { name: "Save role for carol" }).click();
  await expect(page.getByRole("alert")).toContainText("Keep at least one active administrator");
  await page.getByLabel("Role for dave", { exact: true }).selectOption("tenant_admin");
  await page.getByRole("button", { name: "Save role for dave" }).click();
  await expect(page.getByRole("status")).toContainText("Updated the role for dave");
  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "Remove dave" }).click();
  await expect(page.getByRole("status")).toContainText("Removed dave");
  await expect(page.getByLabel("Role for dave")).toHaveCount(0);
});

for (const exit of ["switch tenant", "sign out"] as const) {
  test(`late responses cannot repopulate domains after ${exit}`, async ({ page }) => {
    let release!: () => void;
    let requested!: () => void;
    const holdDomains = new Promise<void>((resolve) => { release = resolve; });
    const requestStarted = new Promise<void>((resolve) => { requested = resolve; });
    await page.addInitScript((tenantId) => {
      const originalFetch = window.fetch.bind(window);
      window.fetch = (input, init) => typeof input === "string" && input.includes(`/${tenantId}/domains`)
        ? originalFetch(input, { ...init, signal: undefined })
        : originalFetch(input, init);
    }, admin.tenant_id);
    await setup(page, { initialSession: true, holdDomains, onDomainRequest: requested });
    await page.goto("/");
    await page.getByLabel("Tenant").selectOption(admin.tenant_id);
    await requestStarted;
    if (exit === "switch tenant") {
      await page.getByLabel("Tenant").selectOption(viewer.tenant_id);
      await expect(page.getByText("No domains registered in this tenant.")).toBeVisible();
    } else {
      await page.getByRole("button", { name: "Sign out" }).click();
      await expect(page.getByText("You signed out.")).toBeVisible();
    }
    const arrived = page.waitForResponse((response) =>
      new URL(response.url()).pathname === `/api/v1/tenants/${admin.tenant_id}/domains`);
    release();
    await (await arrived).finished();
    await expect(page.getByText("example.com", { exact: true })).toHaveCount(0);
    if (exit === "sign out") await expect(page.getByRole("heading", { name: "Domains" })).toHaveCount(0);
  });
}

test("expired tenant session clears the workspace", async ({ page }) => {
  await setup(page, { initialSession: true, domainList: "expired" });
  await page.goto("/");
  await page.getByLabel("Tenant").selectOption(admin.tenant_id);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByText("Your session ended. Sign in again to continue.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Members" })).toHaveCount(0);
});

test("invalid credentials clear the password and announce a safe error", async ({ page }) => {
  await setup(page);
  await page.goto("/");
  await page.getByLabel("Login").fill(credentials.login);
  await page.getByLabel("Password").fill("wrong-synthetic-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toHaveText("Check your login and password.");
  await expect(page.getByLabel("Password")).toBeEmpty();
});

test("a rejected CSRF token refreshes the session without retrying the mutation", async ({ page }) => {
  let sessions = 0;
  let mutations = 0;
  await setup(page, {
    initialSession: true, createDomain: "csrf_failed",
    onSessionGet: () => { sessions++; }, onCreateDomain: () => { mutations++; },
  });
  await page.goto("/");
  await page.getByLabel("Tenant").selectOption(admin.tenant_id);
  const { name } = sample(createDomain, "csrf_failed").request.body as { name: string };
  await page.getByLabel("Domain name").fill(name);
  await page.getByRole("button", { name: "Add domain" }).click();
  await expect(page.getByText("Your session was refreshed. Try the action again.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Add domain" })).toBeEnabled();
  expect(sessions).toBe(2);
  expect(mutations).toBe(1);
});

test("a persistent tenant read failure does not restart session refresh", async ({ page }) => {
  let sessions = 0;
  await setup(page, { initialSession: true, domainList: "non_member_tenant", onSessionGet: () => { sessions++; } });
  await page.goto("/");
  await page.getByLabel("Tenant").selectOption(admin.tenant_id);
  const domains = page.getByRole("region", { name: "Domains" });
  await expect(domains.getByRole("alert")).toHaveText("This resource is unavailable in the selected tenant.");
  expect(sessions).toBe(2);
});

test("sign-out refreshes a rejected token and keeps the workspace hidden until explicit retry", async ({ page }) => {
  let sessions = 0;
  await setup(page, {
    initialSession: true, rejectFirstSignOut: true, onSessionGet: () => { sessions++; },
  });
  await page.goto("/");
  await page.getByLabel("Tenant").selectOption(admin.tenant_id);
  await expect(page.getByText("example.com", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByText("Your session was refreshed. Retry sign-out.")).toBeVisible();
  await expect(page.getByLabel("Tenant")).toHaveCount(0);
  await expect(page.getByText("example.com", { exact: true })).toHaveCount(0);
  expect(sessions).toBe(2);
  await page.getByRole("button", { name: "Retry sign-out" }).click();
  await expect(page.getByText("You signed out.")).toBeVisible();
});

test("administration text and primary controls meet contrast in both themes", async ({ page }) => {
  await setup(page, { initialSession: true });
  await page.goto("/");
  await page.getByLabel("Tenant").selectOption(admin.tenant_id);
  const primary = page.getByRole("button", { name: "Add domain" });
  await expect(primary).toBeEnabled();
  for (const theme of ["light", "dark"]) {
    await page.getByLabel("Theme").selectOption(theme);
    const contrasts = await page.evaluate(() => {
      function luminance(color: string) {
        const values = color.match(/\d+(?:\.\d+)?/g)!.slice(0, 3).map((value) => {
          const channel = Number(value) / 255;
          return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * values[0] + 0.7152 * values[1] + 0.0722 * values[2];
      }
      function contrast(element: string, surface: string) {
        const ink = luminance(getComputedStyle(document.querySelector(element)!).color);
        const background = luminance(getComputedStyle(document.querySelector(surface)!).backgroundColor);
        return (Math.max(ink, background) + 0.05) / (Math.min(ink, background) + 0.05);
      }
      return [
        contrast(".admin-panel h2", ".admin-panel"),
        contrast(".record-note", ".admin-panel"),
        contrast(".domain-status.verified", ".admin-panel"),
        contrast(".domain-form button", ".domain-form button"),
      ];
    });
    for (const ratio of contrasts) expect(ratio).toBeGreaterThanOrEqual(4.5);
  }
});

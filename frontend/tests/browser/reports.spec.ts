// WP-009-02: report upload, upload states and analytics drill-down against synthetic
// responses shaped like docs/api/REPORTS.md and docs/api/ANALYTICS.md.
import { expect, test } from "@playwright/test";
import type { Page, Request } from "@playwright/test";

const adminTenant = "7d1f0000-0000-4000-8000-00000000c001";
const viewerTenant = "7d1f0000-0000-4000-8000-00000000c002";
const verified = "7d1f0000-0000-4000-8000-0000000d0001";
const csrf = "c3ludGhldGljLWNzcmYtdG9rZW4tcmVwb3J0cy0wMDAw";
const MAX_SAFE = 2n ** 53n - 1n;

const session = {
  account: { id: "7d1f0000-0000-4000-8000-00000000e001", login: "synthetic-admin" },
  memberships: [
    {
      tenant_id: adminTenant, tenant_name: "Reports Admin", role: "tenant_admin",
      capabilities: ["analytics:read", "domains:read", "reports:read", "reports:submit"],
    },
    {
      tenant_id: viewerTenant, tenant_name: "Reports Viewer", role: "viewer",
      capabilities: ["analytics:read", "domains:read", "reports:read"],
    },
  ],
  csrf_token: csrf,
};

const domains = {
  items: [
    { id: verified, name: "example.com", display_name: "example.com", status: "verified", verified_at: "2026-12-01T00:00:00Z", challenge_expires_at: null },
    { id: "7d1f0000-0000-4000-8000-0000000d0002", name: "pending.example", display_name: "pending.example", status: "pending", verified_at: null, challenge_expires_at: null },
  ],
  next_cursor: null,
};

function intake(id: number, state: string, reason: string | null = null, extra: object = {}) {
  return {
    id: `7d1f0000-0000-4000-8000-0000000f000${id}`, state, state_reason: reason,
    received_at: `2026-12-11T0${id}:00:00Z`, state_changed_at: `2026-12-11T0${id}:00:00Z`,
    size_bytes: 1500 * id, sha256: `${id}`.repeat(64), content_type: "application/gzip",
    submitted_by: session.account.id, ...extra,
  };
}

const window = { domain_id: verified, from: "2026-12-11", to: "2026-12-11" };
const summary = {
  ...window, reports: 2, messages: "172", dmarc_pass: "160", dmarc_fail: "12",
  dkim_aligned_pass: "150", dkim_aligned_fail: "22", spf_aligned_pass: "160", spf_aligned_fail: "12",
  disposition: { none: "42", pass: "120", quarantine: "7", reject: "3" },
};
const bigSummary = {
  ...summary, messages: String(5n * MAX_SAFE), dmarc_pass: String(2n * MAX_SAFE), dmarc_fail: String(3n * MAX_SAFE),
  disposition: { none: String(2n * MAX_SAFE), pass: "0", quarantine: "0", reject: String(3n * MAX_SAFE) },
};
const source = (ip: string, messages: string, pass: string, orgs: string[]) => ({
  source_ip: ip, messages, dmarc_pass: pass, dmarc_fail: String(BigInt(messages) - BigInt(pass)), reports: orgs.length, reporting_orgs: orgs,
});
const record = (id: number, begin: string, messages: string) => ({
  id, report: "7d1f0000-0000-4000-8000-0000000f0001", org_name: "receiver.example", report_id: `synthetic-${id}`,
  begin_at: begin, end_at: begin, source_ip: "192.0.2.10", messages, disposition: "pass",
  dkim_aligned: "pass", spf_aligned: "fail", override_reasons: [], header_from: "example.com",
  envelope_from: null, envelope_to: null,
  dkim_results: [{ domain: "example.com", result: "pass", selector: "s1" }],
  spf_results: [{ domain: "bounce.example.net", result: "fail", scope: "mfrom" }],
});

type Options = {
  reports?: object[];
  submit?: (request: Request) => { status: number; body: object; headers?: Record<string, string> };
  summary?: object;
  analyticsStatus?: number;
  sources?: object[][];
  holdNextPage?: Promise<void>;
};

async function setup(page: Page, options: Options = {}) {
  const seen: { analytics: URL[]; uploads: Request[] } = { analytics: [], uploads: [] };
  let reports = options.reports ?? [intake(1, "applied"), intake(2, "rejected", "unsafe_xml")];
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === "/api/v1/session") return route.fulfill({ json: session });
    const [tenantId, area, ...rest] = url.pathname.split("/").slice(4);
    expect([adminTenant, viewerTenant]).toContain(tenantId);
    if (area === "domains") return route.fulfill({ json: domains });
    if (area === "reports" && request.method() === "GET") {
      const state = url.searchParams.get("state");
      return route.fulfill({ json: { items: reports.filter((item) => !state || (item as { state: string }).state === state), next_cursor: null } });
    }
    if (area === "reports" && request.method() === "POST") {
      expect(tenantId).toBe(adminTenant);
      expect(await request.headerValue("x-csrf-token")).toBe(csrf);
      seen.uploads.push(request);
      const answer = options.submit?.(request) ?? { status: 201, body: { ...intake(3, "pending"), outcome: "new" } };
      if (answer.status < 300) {
        const created: Record<string, unknown> = { ...answer.body };
        delete created.outcome;
        reports = [created, ...reports.filter((item) => (item as { id: string }).id !== (created as { id: string }).id)];
      }
      return route.fulfill({ status: answer.status, json: answer.body, headers: answer.headers });
    }
    if (area === "analytics") {
      seen.analytics.push(url);
      if (options.analyticsStatus) {
        return route.fulfill({ status: options.analyticsStatus, json: { error: { code: "not_found", message: "Not Found", request_id: "r" } } });
      }
      if (rest[0] === "summary") return route.fulfill({ json: options.summary ?? summary });
      if (rest.length === 1) {
        const pages = options.sources ?? [[
          source("192.0.2.10", "160", "160", ["legacy-receiver.example", "receiver.example"]),
          source("2001:db8::25", "7", "0", ["receiver.example"]),
        ], [source("198.51.100.77", "3", "0", ["receiver.example"]), source("203.0.113.5", "2", "0", ["legacy-receiver.example"])]];
        const index = url.searchParams.get("cursor") ? Number(url.searchParams.get("cursor")) : 0;
        if (index > 0 && options.holdNextPage) {
          const hold = options.holdNextPage;
          options.holdNextPage = undefined;
          await hold;
        }
        return route.fulfill({ json: { ...window, items: pages[index], next_cursor: index + 1 < pages.length ? String(index + 1) : null } });
      }
      const after = url.searchParams.get("cursor");
      return route.fulfill({
        json: after
          ? { ...window, source_ip: "192.0.2.10", items: [record(1, "2026-12-11T00:00:00Z", "40")], next_cursor: null }
          : { ...window, source_ip: "192.0.2.10", items: [record(3, "2026-12-11T00:00:00Z", "120")], next_cursor: "page-2" },
      });
    }
    throw new Error(`Unexpected request ${request.method()} ${url.pathname}`);
  });
  return seen;
}

async function openTenant(page: Page, tenant = adminTenant) {
  await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
  await page.goto("/");
  await page.getByLabel("Tenant").selectOption(tenant);
}

test("admin uploads a report and follows its state; refused files show safe messages", async ({ page }) => {
  let duplicate = false;
  const seen = await setup(page, {
    submit: (request) => {
      if (request.headers()["content-type"] === "application/zip") {
        return { status: 422, body: { error: { code: "failure_report_disabled", message: "x", request_id: "r" } } };
      }
      if (duplicate) return { status: 200, body: { ...intake(3, "pending"), outcome: "duplicate" } };
      duplicate = true;
      return { status: 201, body: { ...intake(3, "pending"), outcome: "new" } };
    },
  });
  await openTenant(page);
  const reports = page.getByRole("region", { name: "DMARC reports" });
  await expect(reports.getByRole("cell", { name: "Processed", exact: true })).toBeVisible();
  await expect(reports.getByText("The report uses XML features that are not allowed.")).toBeVisible();

  await reports.getByRole("button", { name: "Upload report" }).click();
  await expect(reports.getByRole("alert")).toHaveText("Choose a report file to upload.");
  await expect(reports.getByLabel("Aggregate report file")).toBeFocused();
  await reports.getByLabel("Aggregate report file").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("x") });
  await reports.getByRole("button", { name: "Upload report" }).click();
  await expect(reports.getByRole("alert")).toHaveText("Upload an aggregate report as .xml, .xml.gz or .zip.");
  expect(seen.uploads).toHaveLength(0);

  const report = { name: "synthetic.xml.gz", mimeType: "application/gzip", buffer: Buffer.from("synthetic-gzip-bytes") };
  await reports.getByLabel("Aggregate report file").setInputFiles(report);
  await reports.getByLabel("Aggregate report file").focus();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(reports.getByRole("status")).toContainText("Report received.");
  await expect(reports.getByRole("cell", { name: "Processing", exact: true })).toBeVisible();
  expect(seen.uploads[0]?.headers()["content-type"]).toBe("application/gzip");
  expect(seen.uploads[0]?.postDataBuffer()?.toString()).toBe("synthetic-gzip-bytes");
  // The first row is the newest upload.
  await expect(reports.getByRole("row").nth(1)).toContainText("Processing");

  await reports.getByLabel("Aggregate report file").setInputFiles(report);
  await reports.getByRole("button", { name: "Upload report" }).click();
  await expect(reports.getByRole("status")).toContainText("already uploaded to this tenant");

  await reports.getByLabel("Aggregate report file").setInputFiles({ name: "wrapped.zip", mimeType: "application/zip", buffer: Buffer.from("PK") });
  await reports.getByRole("button", { name: "Upload report" }).click();
  await expect(reports.getByRole("alert")).toHaveText("This is a failure report. Only aggregate reports can be uploaded.");

  await reports.getByLabel("Show").selectOption("rejected");
  await expect(reports.getByRole("cell", { name: "Rejected", exact: true })).toBeVisible();
  await expect(reports.getByRole("cell", { name: "Processing", exact: true })).toHaveCount(0);
});

test("busy and backlog refusals tell the user when to retry", async ({ page }) => {
  let calls = 0;
  await setup(page, {
    submit: () => calls++ === 0
      ? { status: 503, body: { error: { code: "intake_busy", message: "x", request_id: "r" } }, headers: { "Retry-After": "10" } }
      : { status: 429, body: { error: { code: "intake_backlog_full", message: "x", request_id: "r" } }, headers: { "Retry-After": "60" } },
  });
  await openTenant(page);
  const reports = page.getByRole("region", { name: "DMARC reports" });
  for (const text of [
    "The service is busy with other uploads. Try again in 10 seconds.",
    "Too many reports are waiting for processing. Try again in 60 seconds.",
  ]) {
    await reports.getByLabel("Aggregate report file").setInputFiles({ name: "r.xml", mimeType: "text/xml", buffer: Buffer.from("<x/>") });
    await reports.getByRole("button", { name: "Upload report" }).click();
    await expect(reports.getByRole("alert")).toHaveText(text);
  }
});

test("viewer reads uploads and analytics but cannot upload", async ({ page }) => {
  await setup(page);
  await openTenant(page, viewerTenant);
  const reports = page.getByRole("region", { name: "DMARC reports" });
  await expect(reports.getByRole("cell", { name: "Processed", exact: true })).toBeVisible();
  await expect(page.getByLabel("Aggregate report file")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Upload report" })).toHaveCount(0);
  await page.getByLabel("From (UTC)").fill("2026-12-11");
  await page.getByRole("button", { name: "Show analytics" }).click();
  await expect(page.getByRole("region", { name: "DMARC analytics" }).getByText("172", { exact: true })).toBeVisible();
});

test("keyboard analytics: summary, paged sources and evidence drill-down", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  const seen = await setup(page);
  await openTenant(page);
  const analytics = page.getByRole("region", { name: "DMARC analytics" });
  const domain = analytics.getByLabel("Domain");
  await expect(domain.locator("option")).toHaveText(["example.com"]);
  await expect(analytics.getByLabel("From (UTC)")).toHaveValue("2026-11-12");
  await expect(analytics.getByLabel("To (UTC)")).toHaveValue("2026-12-11");
  await analytics.getByLabel("From (UTC)").fill("2026-12-11");
  await analytics.getByLabel("To (UTC)").focus();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");

  await expect(analytics.getByRole("heading", { level: 3 })).toBeFocused();
  await expect(analytics.getByRole("heading", { level: 3 })).toContainText("example.com");
  const tiles = analytics.getByRole("definition");
  await expect(analytics.locator(".stat")).toHaveText([
    "Messages172", "DMARC pass16093.0% of messages", "DMARC fail127.0% of messages",
    "DKIM aligned pass15087.2% of messages", "SPF aligned pass16093.0% of messages", "Reports2",
  ]);
  await expect(tiles.filter({ hasText: /^42$/ })).toHaveCount(1);
  const query = seen.analytics[0]!.searchParams;
  expect([query.get("domain_id"), query.get("from"), query.get("to")]).toEqual([verified, "2026-12-11", "2026-12-11"]);

  const sources = analytics.getByRole("region", { name: "Sending sources" });
  await expect(sources.getByRole("rowheader")).toHaveText(["192.0.2.10", "2001:db8::25"]);
  await analytics.getByRole("button", { name: "Load more sources" }).click();
  await expect(sources.getByRole("rowheader")).toHaveText(["192.0.2.10", "2001:db8::25", "198.51.100.77", "203.0.113.5"]);
  await expect(analytics.getByRole("button", { name: "Load more sources" })).toHaveCount(0);

  const evidenceButton = analytics.getByRole("button", { name: "Show evidence for 192.0.2.10" });
  await evidenceButton.focus();
  await page.keyboard.press("Enter");
  const evidence = analytics.getByRole("region", { name: "Evidence for 192.0.2.10" });
  await expect(evidence.getByRole("heading")).toBeFocused();
  await expect(evidenceButton).toHaveAttribute("aria-pressed", "true");
  await expect(evidence.getByText("DKIM example.com (s1): pass")).toBeVisible();
  await expect(evidence.getByText("SPF bounce.example.net (mfrom): fail")).toBeVisible();
  await evidence.getByRole("button", { name: "Load more evidence" }).click();
  await expect(evidence.locator("tbody tr")).toHaveCount(2);
  // The spent "Load more" button disappears; focus moves to the records instead of the page.
  await expect(evidence.getByRole("region", { name: "Evidence records for 192.0.2.10" })).toBeFocused();
  expect(seen.analytics.at(-1)!.pathname).toBe(`/api/v1/tenants/${adminTenant}/analytics/sources/192.0.2.10/records`);
  expect(seen.analytics.at(-1)!.searchParams.get("cursor")).toBe("page-2");
  await page.keyboard.press("Escape");
  await expect(evidence).toHaveCount(0);
  await expect(evidenceButton).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
});

test("counts above JavaScript's safe integer keep every digit", async ({ page }) => {
  await setup(page, {
    summary: bigSummary,
    sources: [[source("192.0.2.1", String(4n * MAX_SAFE), String(MAX_SAFE), ["receiver.example"])]],
  });
  await openTenant(page);
  await page.getByLabel("From (UTC)").fill("2026-12-11");
  await page.getByRole("button", { name: "Show analytics" }).click();
  const analytics = page.getByRole("region", { name: "DMARC analytics" });
  await expect(analytics.locator(".stat").first()).toHaveText("Messages45,035,996,273,704,955");
  await expect(analytics.locator(".stat").nth(1)).toContainText("18,014,398,509,481,982");
  await expect(analytics.locator(".stat").nth(1)).toContainText("40.0% of messages");
  await expect(analytics.getByRole("cell", { name: "36,028,797,018,963,964" })).toBeVisible();
});

test("analytics show empty, error and invalid-range states without stale results", async ({ page }) => {
  const seen = await setup(page, { summary: { ...summary, reports: 0, messages: "0", dmarc_pass: "0", dmarc_fail: "0" }, sources: [[]] });
  await openTenant(page);
  const analytics = page.getByRole("region", { name: "DMARC analytics" });
  await analytics.getByLabel("From (UTC)").fill("2026-12-12");
  await analytics.getByLabel("To (UTC)").fill("2026-12-11");
  await analytics.getByRole("button", { name: "Show analytics" }).click();
  await expect(analytics.getByRole("alert")).toHaveText("The end date must not be before the start date.");
  await analytics.getByLabel("From (UTC)").fill("2025-12-10");
  await analytics.getByRole("button", { name: "Show analytics" }).click();
  await expect(analytics.getByRole("alert")).toHaveText("Choose at most 366 days.");
  expect(seen.analytics).toHaveLength(0);
  await analytics.getByLabel("From (UTC)").fill("2025-12-11");
  await analytics.getByRole("button", { name: "Show analytics" }).click();
  await expect(analytics.getByText("No processed reports for this domain in this date range.", { exact: false })).toBeVisible();
});

test("analytics unavailable on this deployment is a section error, not a sign-out", async ({ page }) => {
  await setup(page, { analyticsStatus: 404 });
  await openTenant(page);
  const analytics = page.getByRole("region", { name: "DMARC analytics" });
  await analytics.getByRole("button", { name: "Show analytics" }).click();
  await expect(analytics.getByRole("alert")).toContainText("Analytics are unavailable for this domain.");
  await expect(page.getByLabel("Tenant")).toHaveValue(adminTenant);
});

test("report states and results meet contrast in both themes", async ({ page }) => {
  await setup(page);
  await openTenant(page);
  await page.getByLabel("From (UTC)").fill("2026-12-11");
  await page.getByRole("button", { name: "Show analytics" }).click();
  await page.getByRole("button", { name: "Show evidence for 192.0.2.10" }).click();
  await expect(page.locator(".result.fail").first()).toBeVisible();
  for (const theme of ["light", "dark"]) {
    await page.getByLabel("Theme").selectOption(theme);
    const ratios = await page.evaluate(() => {
      function luminance(color: string) {
        const values = color.match(/\d+(?:\.\d+)?/g)!.slice(0, 3).map((value) => {
          const channel = Number(value) / 255;
          return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * values[0]! + 0.7152 * values[1]! + 0.0722 * values[2]!;
      }
      const panel = luminance(getComputedStyle(document.querySelector(".admin-panel")!).backgroundColor);
      return [".report-state.applied", ".report-state.rejected", ".result.pass", ".result.fail", ".stat dt"].map((selector) => {
        const ink = luminance(getComputedStyle(document.querySelector(selector)!).color);
        return (Math.max(ink, panel) + 0.05) / (Math.min(ink, panel) + 0.05);
      });
    });
    for (const ratio of ratios) expect(ratio).toBeGreaterThanOrEqual(4.5);
  }
});

test("a source page still loading for an old query does not block the new query's paging", async ({ page }) => {
  let release!: () => void;
  const seen = await setup(page, { holdNextPage: new Promise<void>((resolve) => { release = resolve; }) });
  await openTenant(page);
  const analytics = page.getByRole("region", { name: "DMARC analytics" });
  const sources = analytics.getByRole("region", { name: "Sending sources" });
  await analytics.getByLabel("From (UTC)").fill("2026-12-11");
  await analytics.getByRole("button", { name: "Show analytics" }).click();
  await analytics.getByRole("button", { name: "Load more sources" }).click();
  await expect(analytics.getByRole("button", { name: "Loading sources…" })).toBeDisabled();

  await analytics.getByLabel("From (UTC)").fill("2026-12-10");
  await analytics.getByRole("button", { name: "Show analytics" }).click();
  await expect(sources.getByRole("rowheader")).toHaveText(["192.0.2.10", "2001:db8::25"]);
  const more = analytics.getByRole("button", { name: "Load more sources" });
  await expect(more).toBeEnabled();
  await more.click();
  await expect(sources.getByRole("rowheader")).toHaveText(["192.0.2.10", "2001:db8::25", "198.51.100.77", "203.0.113.5"]);
  expect(seen.analytics.at(-1)!.searchParams.get("from")).toBe("2026-12-10");

  // The stale page for the old query arrives last and is ignored.
  const stale = page.waitForResponse((response) => new URL(response.url()).searchParams.get("from") === "2026-12-11" &&
    new URL(response.url()).searchParams.has("cursor"));
  release();
  await (await stale).finished();
  await expect(sources.getByRole("rowheader")).toHaveCount(4);
  await expect(analytics.getByRole("button", { name: "Load more sources" })).toHaveCount(0);
});

test("expired reports and restored reports get different recovery guidance", async ({ page }) => {
  const expired = intake(4, "expired_unprocessed");
  await setup(page, {
    reports: [expired, intake(5, "needs_resubmission")],
    submit: () => ({ status: 200, body: { ...expired, outcome: "duplicate" } }),
  });
  await openTenant(page);
  const reports = page.getByRole("region", { name: "DMARC reports" });
  const expiredRow = reports.getByRole("row").filter({ hasText: "Expired before processing" });
  await expect(expiredRow).toContainText("Uploading the same file again does not process it");
  await expect(expiredRow).not.toContainText("Upload the same file again to process it");
  const parkedRow = reports.getByRole("row").filter({ hasText: "The stored copy was lost during a restore" });
  await expect(parkedRow).toContainText("Upload the same file again to process it.");

  await reports.getByLabel("Aggregate report file").setInputFiles({ name: "old.xml", mimeType: "text/xml", buffer: Buffer.from("<x/>") });
  await reports.getByRole("button", { name: "Upload report" }).click();
  await expect(reports.getByRole("status")).toHaveText(
    "This file was uploaded before and expired without being processed. The same file is not processed again; upload a newly generated copy of the report instead.",
  );
});

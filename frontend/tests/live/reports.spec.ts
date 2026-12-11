// WP-009-03 (AC-06 manual upload, AC-08): the approved synthetic fixtures go through the
// browser upload, the real leased worker and the analytics API on a fresh loopback stack
// (npm run test:live -- chromium reports). Expected numbers: WP009_CONSUMER_CONTRACT.md §5.
import { readFileSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";

const password = process.env.AEGIS_LIVE_TEST_PASSWORD;
const dnsFile = process.env.AEGIS_LIVE_TEST_DNS_FILE;
const fixtures = process.env.AEGIS_LIVE_TEST_FIXTURES;
if (!password || !dnsFile || !fixtures) throw new Error("Run the live suite with npm run test:live -- chromium reports.");

const current = { name: "rfc9990-example.com.xml", mimeType: "application/xml", buffer: readFileSync(join(fixtures, "rfc9990-example.com.xml")) };
const legacy = { name: "rfc7489-example.com.xml", mimeType: "application/xml", buffer: readFileSync(join(fixtures, "rfc7489-example.com.xml")) };
const day = "2026-12-11";

test.describe.configure({ mode: "serial" });

async function signIn(page: Page, tenant: string) {
  await page.goto("/");
  await page.getByLabel("Login").fill("ac05-operator");
  await page.getByLabel("Password").fill(password!);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Security workspace" })).toBeFocused();
  await page.getByLabel("Tenant").selectOption({ label: tenant });
}

/** Reloads the page (the analytics domain list loads once) and reselects the tenant. */
async function reopen(page: Page, tenant: string) {
  await page.reload();
  await page.getByLabel("Tenant").selectOption({ label: tenant });
}

async function verifyExampleCom(page: Page) {
  await page.getByLabel("Domain name").fill("example.com");
  await page.getByRole("button", { name: "Add domain" }).click();
  const proof = page.getByRole("region", { name: "example.com", exact: true });
  await proof.getByRole("button", { name: "Generate TXT record" }).click();
  // allTextContents() does not wait: read the record only once it is shown.
  await expect(proof.getByText("Record value")).toBeVisible();
  const [record, , value] = await proof.locator("dd code").allTextContents();
  expect(record).toBe("_aegis-challenge.example.com");
  expect(value).toBeTruthy();
  await writeFile(dnsFile!, JSON.stringify({ [record!]: [value] }));
  await proof.getByRole("button", { name: "Check TXT record" }).click();
  await expect(proof.getByText("Domain ownership verified.")).toBeVisible();
  await writeFile(dnsFile!, "{}");
}

async function upload(reports: Locator, file: typeof current, expected: string) {
  await reports.getByLabel("Aggregate report file").setInputFiles(file);
  await reports.getByRole("button", { name: "Upload report" }).click();
  await expect(reports.getByRole("status")).toContainText(expected);
}

/** Refreshes the upload list until no upload is still processing (the worker polls). */
async function settle(reports: Locator) {
  await expect(async () => {
    await reports.getByRole("button", { name: "Refresh status" }).click();
    await expect(reports.getByText("Loading uploads…")).toHaveCount(0);
    await expect(reports.getByRole("cell", { name: "Processing", exact: true })).toHaveCount(0, { timeout: 1000 });
  }).toPass({ timeout: 60_000, intervals: [500, 1000, 2000] });
}

async function showDay(page: Page, tenant: string) {
  const analytics = page.getByRole("region", { name: "DMARC analytics" });
  await reopen(page, tenant);
  await expect(analytics.getByLabel("Domain")).toBeVisible();
  await analytics.getByLabel("From (UTC)").fill(day);
  await analytics.getByLabel("To (UTC)").fill(day);
  await analytics.getByRole("button", { name: "Show analytics" }).click();
  await expect(analytics.getByRole("heading", { level: 3 })).toBeFocused();
  return analytics;
}

async function tiles(analytics: Locator) {
  return (await analytics.locator(".stat .stat-value").allTextContents());
}

test("AC-06/AC-08: both fixtures uploaded in the browser give the approved totals and evidence", async ({ page }) => {
  await signIn(page, "WP009 Reports");
  await verifyExampleCom(page);
  // Domain verification happened after the analytics section loaded its domain list.
  await reopen(page, "WP009 Reports");
  const reports = page.getByRole("region", { name: "DMARC reports" });
  await expect(reports.getByText("No reports uploaded to this tenant yet.")).toBeVisible();

  await upload(reports, current, "Report received.");
  await upload(reports, legacy, "Report received.");
  await settle(reports);
  await expect(reports.getByRole("cell", { name: "Processed", exact: true })).toHaveCount(2);
  await upload(reports, current, "already uploaded to this tenant");
  await expect(reports.getByRole("row")).toHaveCount(3);  // header + 2 uploads, no new intake

  const analytics = await showDay(page, "WP009 Reports");
  // Messages, DMARC pass, DMARC fail, DKIM aligned pass, SPF aligned pass, reports
  const [messages, pass, fail, , , count] = await tiles(analytics);
  expect([messages, pass, fail, count]).toEqual(["172", "160", "12", "2"]);
  const disposition = analytics.locator(".disposition dd");
  await expect(disposition).toHaveText(["42", "120", "7", "3"]);
  const sources = analytics.getByRole("region", { name: "Sending sources" });
  await expect(sources.getByRole("rowheader")).toHaveText(["192.0.2.10", "2001:db8::25", "198.51.100.77", "203.0.113.5"]);
  await expect(sources.locator("tbody td.numeric:nth-of-type(1)")).toHaveText(["160", "7", "3", "2"]);

  await analytics.getByRole("button", { name: "Show evidence for 192.0.2.10" }).click();
  const evidence = analytics.getByRole("region", { name: "Evidence for 192.0.2.10" });
  await expect(evidence.getByRole("heading")).toBeFocused();
  await expect(evidence.locator("tbody tr")).toHaveCount(2);
  // Reporter cells hold the organization and the report id below it.
  await expect(evidence.getByRole("cell", { name: /^receiver\.example\s*synthetic-9990-0001$/ })).toBeVisible();
  await expect(evidence.getByRole("cell", { name: /^legacy-receiver\.example\s*legacy-7489-0001$/ })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(analytics.getByRole("button", { name: "Show evidence for 192.0.2.10" })).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
});

test("tenant separation: another tenant counts only its own copy", async ({ page }) => {
  await signIn(page, "WP009 Other");
  await verifyExampleCom(page);
  const reports = page.getByRole("region", { name: "DMARC reports" });
  // The same bytes are new in this tenant: deduplication is per tenant.
  await upload(reports, legacy, "Report received.");
  await settle(reports);
  const analytics = await showDay(page, "WP009 Other");
  const [messages, pass, fail, , , count] = await tiles(analytics);
  expect([messages, pass, fail, count]).toEqual(["42", "40", "2", "1"]);

  const first = await showDay(page, "WP009 Reports");
  expect((await tiles(first))[0]).toBe("172");
});

test("a report for an unverified domain is not counted", async ({ page }) => {
  await signIn(page, "WP009 Unverified");
  await page.getByLabel("Domain name").fill("example.com");
  await page.getByRole("button", { name: "Add domain" }).click();
  await expect(page.getByText("Domain added.", { exact: false })).toBeVisible();
  const reports = page.getByRole("region", { name: "DMARC reports" });
  await upload(reports, current, "Report received.");
  await settle(reports);
  await expect(reports.getByRole("cell", { name: "Domain not verified", exact: true })).toBeVisible();
  await expect(reports.getByText("The report's domain is not a verified domain of this tenant.")).toBeVisible();
  await expect(page.getByRole("region", { name: "DMARC analytics" })
    .getByText("Verify a domain to see analytics for its reports.")).toBeVisible();
});

test("a viewer reads uploads and analytics but has no upload control", async ({ page }) => {
  await signIn(page, "WP009 Viewer");
  const reports = page.getByRole("region", { name: "DMARC reports" });
  await expect(reports.getByText("No reports uploaded to this tenant yet.")).toBeVisible();
  await expect(page.getByLabel("Aggregate report file")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Upload report" })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "DMARC analytics" })
    .getByText("Verify a domain to see analytics for its reports.")).toBeVisible();
});

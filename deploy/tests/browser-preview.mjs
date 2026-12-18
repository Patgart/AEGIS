// SPDX-License-Identifier: AGPL-3.0-only
// TEST ONLY (COORD-20261217-PO-011): real-browser checks of the packaged preview, served by the
// disposable candidate app behind the AEGIS Caddy proxy over HTTPS.
// Usage: node browser-preview.mjs <https-origin> <connect-ip> <server-spki-sha256-base64> <shot-dir>
// TLS: Chromium resolves the site name to <connect-ip> and accepts exactly the synthetic server
// key named by its SPKI hash (--ignore-certificate-errors-spki-list). Any other certificate is
// still refused; this is a pin on the test key, not a general bypass. Needs Playwright with
// Chromium (playwright or playwright-core on NODE_PATH; PLAYWRIGHT_CHROMIUM optionally names
// the browser binary).
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require("playwright"); } catch { playwright = require("playwright-core"); }
const { chromium } = playwright;

const [origin, connectIp, spki, shots] = process.argv.slice(2);
if (!origin || !connectIp || !spki || !shots) throw new Error("usage: browser-preview.mjs <origin> <ip> <spki> <shots>");
const site = new URL(origin).hostname;
const CSP =
  "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; " +
  "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'";
const KEY = "aegis.appearance.v1";

const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok });
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail && !ok ? ` (${detail})` : ""}`);
};
const theme = (p) => p.evaluate(() => document.documentElement.dataset.theme);

// Direct connections only: the host's proxy environment (if any) must not apply to the browser.
const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/proxy/i.test(k)));
const launch = (pin) => chromium.launch({
  env,
  executablePath: process.env.PLAYWRIGHT_CHROMIUM || undefined,
  args: [`--host-resolver-rules=MAP ${site} ${connectIp}`, ...(pin ? [`--ignore-certificate-errors-spki-list=${pin}`] : [])],
});

// Certificate validation stays on: without the pin the synthetic certificate is refused.
{
  const plain = await launch(null);
  const error = await (await plain.newPage()).goto(`${origin}/`).then(() => "loaded", (e) => String(e).split("\n")[0]);
  check("without the pin the browser refuses the synthetic certificate", /ERR_CERT_/.test(error), error);
  await plain.close();
}
const browser = await launch(spki);
console.log(`browser ${browser.version()}`);
try {
  // A German-language browser: the shell ships English only and must fall back to it.
  const context = await browser.newContext({
    colorScheme: "light", locale: "de-DE", deviceScaleFactor: 1, viewport: { width: 1200, height: 760 },
  });
  const page = await context.newPage();
  const problems = [];
  const foreign = [];
  page.on("console", (m) => { if (m.type() === "error" || /Content Security Policy/i.test(m.text())) problems.push(m.text()); });
  page.on("pageerror", (e) => problems.push(String(e)));
  page.on("request", (r) => { if (!r.url().startsWith(origin)) foreign.push(r.url()); });

  const first = await page.goto(`${origin}/`);
  check("HTTPS document loads with a valid pinned server key", first?.status() === 200 && first.url().startsWith("https://"));
  check("document carries the strict CSP", first?.headers()["content-security-policy"] === CSP);
  await page.getByRole("heading", { level: 1, name: "Overview" }).waitFor();
  check("overview renders", true);
  check("translation fallback: de-DE browser gets English, <html lang=en>",
    (await page.evaluate(() => [document.documentElement.lang, document.documentElement.dir].join(","))) === "en,ltr");
  check("system appearance follows light OS", (await theme(page)) === "light");
  await page.screenshot({ path: path.join(shots, "preview-overview-light.png") });
  await page.emulateMedia({ colorScheme: "dark" });
  check("system appearance follows OS change at runtime",
    await page.waitForFunction(() => document.documentElement.dataset.theme === "dark", null, { timeout: 3000 }).then(() => true, () => false));
  await page.emulateMedia({ colorScheme: "light" });

  // Keyboard: the first Tab reaches the skip link; it moves focus to the main region.
  await page.keyboard.press("Tab");
  check("keyboard: first Tab focuses the skip link",
    (await page.evaluate(() => document.activeElement?.textContent?.trim())) === "Skip to main content");
  await page.keyboard.press("Enter");
  check("keyboard: skip link moves focus to main", (await page.evaluate(() => document.activeElement?.id)) === "main");
  const settingsLink = page.getByRole("link", { name: "Settings" });
  await settingsLink.focus();
  await page.keyboard.press("Enter");
  await page.getByRole("heading", { level: 1, name: "Settings" }).waitFor();
  check("keyboard: Enter on a navigation link navigates in place", new URL(page.url()).pathname === "/settings");
  check("focus moves to the new page heading",
    (await page.evaluate(() => document.activeElement?.tagName)) === "H1");
  check("document title", (await page.title()) === "Settings · AEGIS");

  // Accessibility smoke on each section: one h1, the landmarks, named controls.
  for (const p of ["/", "/domains", "/findings", "/reports", "/settings", "/no-such-section"]) {
    const r = await page.goto(`${origin}${p}`);
    const facts = await page.evaluate(() => ({
      h1: document.querySelectorAll("h1").length,
      main: document.querySelectorAll("main").length,
      nav: document.querySelectorAll("nav[aria-label]").length,
      unnamed: [...document.querySelectorAll("button, a, input")].filter(
        (e) => !(e.getAttribute("aria-label") || e.textContent?.trim() || (e.id && document.querySelector(`label[for="${e.id}"]`)) || e.closest("label")),
      ).length,
      lang: document.documentElement.lang,
    }));
    check(`deep link ${p}: shell served (HTTP 200) and accessible structure`,
      r?.status() === 200 && facts.h1 === 1 && facts.main === 1 && facts.nav === 1 && facts.unnamed === 0 && facts.lang === "en",
      JSON.stringify(facts));
  }
  check("unknown section shows the shell's not-found page", (await page.locator("h1").textContent()) === "Page not found");

  // Appearance: dark, light and system choices persist across deep-link reloads.
  await page.goto(`${origin}/settings`);
  await page.getByRole("radio", { name: "Dark" }).check();
  check("dark choice applied and stored", (await theme(page)) === "dark" && (await page.evaluate((k) => localStorage.getItem(k), KEY)) === "dark");
  await page.screenshot({ path: path.join(shots, "preview-settings-dark.png") });
  await page.reload();
  await page.getByRole("heading", { level: 1, name: "Settings" }).waitFor();
  check("deep link reload keeps dark", (await page.getByRole("radio", { name: "Dark" }).isChecked()) && (await theme(page)) === "dark");
  await page.getByRole("radio", { name: "Light" }).check();
  await page.goto(`${origin}/reports`);
  check("light choice persists on another deep link", (await theme(page)) === "light");
  await page.goto(`${origin}/settings`);
  await page.getByRole("radio", { name: "Use system setting" }).check();
  check("system choice removes the stored key", (await page.evaluate((k) => localStorage.getItem(k), KEY)) === null);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.reload();
  check("system choice follows the OS after reload", (await theme(page)) === "dark");
  await page.emulateMedia({ colorScheme: "light" });

  // Pre-paint script alone (application bundle blocked) applies the stored theme.
  await page.getByRole("radio", { name: "Dark" }).check();
  const bare = await context.newPage();
  await bare.route(/\/assets\/.*\.js$/, (route) => route.abort());
  await bare.goto(`${origin}/settings`);
  check("pre-paint script applies the stored theme before the app loads", (await theme(bare)) === "dark");
  await bare.close();

  await page.goto(`${origin}/`);
  await page.getByRole("link", { name: "Settings" }).click();
  await page.goBack();
  await page.getByRole("heading", { level: 1, name: "Overview" }).waitFor();
  check("browser back returns to the previous page", new URL(page.url()).pathname === "/");

  await page.setViewportSize({ width: 390, height: 760 });
  const nav = page.getByRole("navigation", { name: "Main" });
  check("compact layout hides navigation behind the menu", !(await nav.isVisible()));
  await page.getByRole("button", { name: "Menu" }).click();
  check("menu button reveals navigation", await nav.isVisible());
  await page.screenshot({ path: path.join(shots, "preview-compact-menu-dark.png") });

  // The page can reach the same-origin API (connect-src 'self').
  const meta = await page.evaluate(async () => {
    const r = await fetch("/api/v1/meta", { headers: { Accept: "application/json" } });
    return { status: r.status, type: r.headers.get("content-type") };
  });
  check("same-origin API call from the page", [200, 429].includes(meta.status) && meta.type?.startsWith("application/"), JSON.stringify(meta));

  check("no CSP violations or script errors", problems.length === 0, problems.join(" | "));
  check("no requests to other origins", foreign.length === 0, foreign.join(" "));

  // API and health paths opened as documents are not the shell.
  for (const p of ["/api/v1/session", "/api/v1/jobs", "/api/v1/unknown", "/assets/index-Missing0.js"]) {
    const r = await page.goto(`${origin}${p}`);
    check(`${p} opened in the browser is a 404 problem, not the shell`,
      r?.status() === 404 && (r.headers()["content-type"] ?? "") === "application/problem+json");
  }

  // Negative: the policy refuses a connection to another origin.
  const probe = await context.newPage();
  const refused = [];
  probe.on("console", (m) => { if (/Content Security Policy/i.test(m.text())) refused.push(m.text()); });
  await probe.goto(`${origin}/`);
  const outcome = await probe.evaluate(() => fetch("https://other.example.invalid/x").then(() => "sent", () => "blocked"));
  check("CSP refuses a request to another origin", outcome === "blocked" && refused.length > 0, `${outcome} ${refused.length}`);
  await probe.close();
  await context.close();
} finally {
  await browser.close();
}
const failed = results.filter((r) => !r.ok).length;
console.log(`${results.length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);

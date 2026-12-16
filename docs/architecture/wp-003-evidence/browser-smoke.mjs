// SPDX-License-Identifier: AGPL-3.0-only
// Real-browser smoke check of the built shell (frontend/dist) under a strict CSP.
// Local evidence tool, not part of CI: it needs a Playwright installation with Chromium,
// which is not a project dependency. Usage:
//   node browser-smoke.mjs <path-to-frontend/dist> <screenshot-dir>
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const [distArg, shotsArg] = process.argv.slice(2);
if (!distArg || !shotsArg) throw new Error("usage: browser-smoke.mjs <dist> <screenshot-dir>");
const dist = path.resolve(distArg);
const CSP =
  "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'none'; " +
  "base-uri 'none'; form-action 'self'; frame-ancestors 'none'";
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".txt": "text/plain" };

const server = createServer(async (req, res) => {
  const url = new URL(req.url ?? "/", "http://localhost");
  let file = path.join(dist, path.normalize(url.pathname));
  if (!file.startsWith(dist) || !path.extname(file)) file = path.join(dist, "index.html");
  try {
    const body = await readFile(file);
    res.writeHead(200, {
      "Content-Type": TYPES[path.extname(file)] ?? "application/octet-stream",
      "Content-Security-Policy": CSP,
      "X-Content-Type-Options": "nosniff",
    });
    res.end(body);
  } catch {
    res.writeHead(404).end();
  }
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const origin = `http://127.0.0.1:${server.address().port}`;

const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok, detail });
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? ` (${detail})` : ""}`);
};

const browser = await chromium.launch();
try {
  const context = await browser.newContext({ colorScheme: "light", deviceScaleFactor: 2, viewport: { width: 1200, height: 760 } });
  const page = await context.newPage();
  const problems = [];
  const foreign = [];
  page.on("console", (m) => { if (m.type() === "error" || /Content Security Policy/i.test(m.text())) problems.push(m.text()); });
  page.on("pageerror", (e) => problems.push(String(e)));
  page.on("request", (r) => { if (!r.url().startsWith(origin)) foreign.push(r.url()); });

  await page.goto(`${origin}/`);
  await page.getByRole("heading", { level: 1, name: "Overview" }).waitFor();
  check("overview renders", true);
  check("system appearance follows light OS", (await page.evaluate(() => document.documentElement.dataset.theme)) === "light");
  await page.screenshot({ path: path.join(shotsArg, "shell-light.png") });

  await page.emulateMedia({ colorScheme: "dark" });
  const followed = await page
    .waitForFunction(() => document.documentElement.dataset.theme === "dark", null, { timeout: 3000 })
    .then(() => true, () => false);
  check("system appearance follows OS change at runtime", followed);
  await page.emulateMedia({ colorScheme: "light" });

  await page.getByRole("link", { name: "Settings" }).click();
  check("in-place navigation updates address", new URL(page.url()).pathname === "/settings");
  check("document title", (await page.title()) === "Settings · AEGIS");
  await page.getByRole("radio", { name: "Dark" }).check();
  check("dark choice applied", (await page.evaluate(() => document.documentElement.dataset.theme)) === "dark");
  await page.screenshot({ path: path.join(shotsArg, "settings-dark.png") });

  await page.reload();
  await page.getByRole("heading", { level: 1, name: "Settings" }).waitFor();
  check("deep link and reload keep the choice", await page.getByRole("radio", { name: "Dark" }).isChecked());

  // With the application bundle blocked, only the pre-paint script runs.
  const bare = await context.newPage();
  await bare.route(/\/assets\/.*\.js$/, (route) => route.abort());
  await bare.goto(`${origin}/settings`);
  check("pre-paint script applies stored theme before the app loads", (await bare.evaluate(() => document.documentElement.dataset.theme)) === "dark");
  await bare.close();

  await page.goBack();
  await page.getByRole("heading", { level: 1, name: "Overview" }).waitFor();
  check("browser back returns to the previous page", true);

  await page.setViewportSize({ width: 390, height: 760 });
  const nav = page.getByRole("navigation", { name: "Main" });
  check("compact layout hides navigation behind the menu", !(await nav.isVisible()));
  await page.getByRole("button", { name: "Menu" }).click();
  check("menu button reveals navigation", await nav.isVisible());
  await page.screenshot({ path: path.join(shotsArg, "compact-menu-dark.png") });

  await page.keyboard.press("Tab");
  check("no CSP violations or script errors", problems.length === 0, problems.join(" | "));
  check("no requests to other origins", foreign.length === 0, foreign.join(" "));
  await context.close();
} finally {
  await browser.close();
  server.close();
}
const failed = results.filter((r) => !r.ok).length;
console.log(`${results.length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);

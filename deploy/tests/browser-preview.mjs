// SPDX-License-Identifier: AGPL-3.0-only
// TEST ONLY (COORD-20261217-PO-011, F-035): real-browser checks of the packaged preview, served by
// the disposable candidate app behind the AEGIS Caddy proxy over HTTPS.
// Usage: node browser-preview.mjs <https-origin> <connect-ip> <server-spki-sha256-base64> <shot-dir> <chrome-executable> [<sign-in-dir>]
// DEC-085: the product shell is shown only with a session. With <sign-in-dir> (the suite's synthetic
// administrator: account.json with username, password, TOTP secret and the last TOTP step used,
// and the UI's en.json) the browser first signs in on the routed /sign-in page with password and
// authenticator code, then runs the shell checks signed in.
// Isolation (F-035): the suite starts this script under an unprivileged account (setpriv: own
// UID/GID, no supplementary groups, empty capability bounding set, no_new_privs) that has no
// Docker access; Chromium runs with its own sandbox enabled. The script checks all of that itself
// and fails if any part is missing.
// TLS: Chromium resolves the site name to <connect-ip> and accepts exactly the synthetic server
// key named by its SPKI hash (--ignore-certificate-errors-spki-list). Any other certificate is
// still refused (checked first). Playwright comes from NODE_PATH (playwright-core).
import { createHmac } from "node:crypto";
import { connect } from "node:net";
import { readFileSync, readdirSync, readlinkSync } from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require("playwright-core"); } catch { playwright = require("playwright"); }
const { chromium } = playwright;

const [origin, connectIp, spki, shots, executable, signInDir] = process.argv.slice(2);
if (!origin || !connectIp || !spki || !shots || !executable) throw new Error("usage: browser-preview.mjs <origin> <ip> <spki> <shots> <chrome>");
const site = new URL(origin).hostname;
const CSP =
  "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; " +
  "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'";
const KEY = "aegis.appearance.v1";

// TOTP (RFC 6238, SHA-1, 6 digits, 30 s) for the synthetic administrator: never a step already used.
const b32 = (t) => {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of t.replace(/=+$/, "")) bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  return Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
};
const hotp = (secret, counter) => {
  const buf = Buffer.alloc(8); buf.writeBigUInt64BE(BigInt(counter));
  const d = createHmac("sha1", b32(secret)).update(buf).digest();
  const o = d[d.length - 1] & 0x0f;
  return String((d.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
};
async function totpAfter(secret, last) {
  for (;;) {
    const now = Math.floor(Date.now() / 30000);
    const step = Math.max((Date.now() % 30000) < 25000 ? now - 1 : now, (last ?? -1) + 1);
    if (step <= now + 1) return hotp(secret, step);
    await new Promise((r) => setTimeout(r, 30000 - (Date.now() % 30000) + 200));
  }
}

const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok });
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail && !ok ? ` (${detail})` : ""}`);
};
const theme = (p) => p.evaluate(() => document.documentElement.dataset.theme);

// --- F-035: the runner's own privileges, before any browser starts.
const status = (pid) => Object.fromEntries(
  readFileSync(`/proc/${pid}/status`, "utf8").split("\n").filter(Boolean).map((l) => l.split(/:\s*/, 2)));
const self = status("self");
console.log(`runner uid=${process.getuid()} gid=${process.getgid()} groups=${process.getgroups().join(",")} CapEff=${self.CapEff} CapBnd=${self.CapBnd} NoNewPrivs=${self.NoNewPrivs}`);
check("runner is not root", process.getuid() !== 0 && process.getgid() !== 0);
check("runner has no capabilities (effective, permitted, bounding)",
  /^0+$/.test(self.CapEff) && /^0+$/.test(self.CapPrm) && /^0+$/.test(self.CapBnd));
check("runner has no_new_privs", self.NoNewPrivs === "1");
const docker = await new Promise((resolve) => {
  const s = connect("/var/run/docker.sock");
  s.on("connect", () => { s.destroy(); resolve("connected"); });
  s.on("error", (e) => resolve(e.code));
});
check("runner cannot reach the Docker daemon socket", docker === "EACCES" || docker === "ENOENT", docker);

// Direct connections only: the host's proxy environment (if any) must not apply to the browser.
const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/proxy/i.test(k)));
const launch = (pin) => chromium.launch({
  env,
  executablePath: executable,
  chromiumSandbox: true,
  args: [`--host-resolver-rules=MAP ${site} ${connectIp}`, ...(pin ? [`--ignore-certificate-errors-spki-list=${pin}`] : [])],
});

// Chromium's sandbox, as the kernel reports it for this account's browser processes.
function sandboxReport() {
  const myNs = readlinkSync("/proc/self/ns/user");
  const procs = [];
  for (const pid of readdirSync("/proc").filter((x) => /^\d+$/.test(x))) {
    let cmd;
    // Chromium's child processes rewrite their command line into one space-separated string.
    try { cmd = readFileSync(`/proc/${pid}/cmdline`, "utf8").split("\0").filter(Boolean).join(" ").split(" "); } catch { continue; }
    if (cmd[0] !== executable) continue;
    const st = status(pid);
    let ns;
    try { ns = readlinkSync(`/proc/${pid}/ns/user`); } catch (e) { ns = e.code; }
    const type = (cmd.find((a) => a.startsWith("--type=")) ?? "--type=browser").slice(7);
    procs.push({ pid, type, uid: st.Uid.split("\t")[0], seccomp: st.Seccomp, nnp: st.NoNewPrivs, ownUserNs: ns.startsWith("user:") && ns !== myNs, userNs: ns, noSandbox: cmd.includes("--no-sandbox") });
  }
  return procs;
}

// Certificate validation stays on: without the pin the synthetic certificate is refused.
{
  const plain = await launch(null);
  const error = await (await plain.newPage()).goto(`${origin}/`).then(() => "loaded", (e) => String(e).split("\n")[0]);
  check("without the pin the browser refuses the synthetic certificate", /ERR_CERT_/.test(error), error);
  await plain.close();
}
const browser = await launch(spki);
console.log(`browser ${browser.version()} executable ${executable}`);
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
  // DEC-085: the identity shell checks the session on every page load before it shows the shell.
  const settle = async () => { if (signInDir) await page.locator('[data-session="principal"]').waitFor({ timeout: 20000 }); };
  const go = async (url) => { const r = await page.goto(url); await settle(); return r; };

  const first = await page.goto(`${origin}/`);
  check("HTTPS document loads with a valid pinned server key", first?.status() === 200 && first.url().startsWith("https://"));
  check("document carries the strict CSP", first?.headers()["content-security-policy"] === CSP);
  if (signInDir) {
    // DEC-085: signed out, the shell leads to /sign-in (setup is complete); sign in with the
    // password and an authenticator code (RFC 6238, a step after the one setup used).
    const account = JSON.parse(readFileSync(path.join(signInDir, "account.json"), "utf8"));
    const S = JSON.parse(readFileSync(path.join(signInDir, "en.json"), "utf8")).identity.signIn;
    await page.getByRole("heading", { level: 1, name: S.heading }).waitFor({ timeout: 20000 });
    check("signed out, the shell leads to the sign-in page", new URL(page.url()).pathname === "/sign-in");
    await page.getByLabel(S.username).fill(account.username);
    await page.getByLabel(S.password).fill(account.password);
    await page.getByRole("button", { name: S.continue }).click();
    await page.getByLabel(S.totpCode).fill(await totpAfter(account.secret, account.last_step));
    await page.getByRole("button", { name: S.signIn, exact: true }).click();
    await page.getByRole("heading", { level: 1, name: "Overview" }).waitFor({ timeout: 20000 });
    check("signed in, the shell shows the overview", new URL(page.url()).pathname === "/");
    // A fresh page load, as a returning user: the shell checks the session and shows the overview.
    await go(`${origin}/`);
    // Signed out, the shell's session check is answered 401 and the closed setup 404; Chromium
    // reports those responses on the console. Nothing else may appear before the sign-in.
    const expected = /^Failed to load resource: the server responded with a status of (401|404) \(.*\)$/;
    check("before sign-in only the expected 401 and 404 responses reach the console", problems.every((m) => expected.test(m)), problems.join(" | "));
    problems.length = 0;
  }
  await page.getByRole("heading", { level: 1, name: "Overview" }).waitFor();
  check("overview renders", true);
  const procs = sandboxReport();
  for (const p of procs) console.log(`process ${p.pid} type=${p.type} uid=${p.uid} seccomp=${p.seccomp} no_new_privs=${p.nnp} own_user_ns=${p.ownUserNs} no_sandbox_flag=${p.noSandbox}`);
  const renderers = procs.filter((p) => p.type === "renderer");
  check("every browser process runs as the runner account", procs.length > 0 && procs.every((p) => p.uid === String(process.getuid())));
  check("Chromium sandbox enabled (no --no-sandbox on any browser process)", procs.length > 0 && procs.every((p) => !p.noSandbox));
  check("renderers are sandboxed: seccomp-bpf filter and their own user namespace",
    renderers.length > 0 && renderers.every((p) => p.seccomp === "2" && p.ownUserNs), JSON.stringify(renderers));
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
    const r = await go(`${origin}${p}`);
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
  await go(`${origin}/settings`);
  await page.getByRole("radio", { name: "Dark" }).check();
  check("dark choice applied and stored", (await theme(page)) === "dark" && (await page.evaluate((k) => localStorage.getItem(k), KEY)) === "dark");
  await page.screenshot({ path: path.join(shots, "preview-settings-dark.png") });
  await page.reload(); await settle();
  await page.getByRole("heading", { level: 1, name: "Settings" }).waitFor();
  check("deep link reload keeps dark", (await page.getByRole("radio", { name: "Dark" }).isChecked()) && (await theme(page)) === "dark");
  await page.getByRole("radio", { name: "Light" }).check();
  await go(`${origin}/reports`);
  check("light choice persists on another deep link", (await theme(page)) === "light");
  await go(`${origin}/settings`);
  await page.getByRole("radio", { name: "Use system setting" }).check();
  check("system choice removes the stored key", (await page.evaluate((k) => localStorage.getItem(k), KEY)) === null);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.reload(); await settle();
  check("system choice follows the OS after reload", (await theme(page)) === "dark");
  await page.emulateMedia({ colorScheme: "light" });

  // Pre-paint script alone (application bundle blocked) applies the stored theme.
  await page.getByRole("radio", { name: "Dark" }).check();
  const bare = await context.newPage();
  await bare.route(/\/assets\/.*\.js$/, (route) => route.abort());
  await bare.goto(`${origin}/settings`);
  check("pre-paint script applies the stored theme before the app loads", (await theme(bare)) === "dark");
  await bare.close();

  await go(`${origin}/`);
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
  // (DEC-085: /api/v1/session is an operation of the product; signed in it answers JSON.)
  for (const p of [...(signInDir ? [] : ["/api/v1/session"]), "/api/v1/jobs", "/api/v1/unknown", "/assets/index-Missing0.js"]) {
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

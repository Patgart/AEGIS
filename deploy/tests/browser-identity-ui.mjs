// SPDX-License-Identifier: AGPL-3.0-only
// TEST ONLY (DEC-082 item 4, DEC-083): the identity UI (frontend/src/identity) in a real browser,
// against a disposable installation (section 88 U).
// Usage: node browser-identity-ui.mjs <phase> <https-origin> <connect-ip> <server-spki-sha256-base64> <chrome> <run-dir> [harness|candidate]
// Phases, in order: setup, sign-in, denied (the suite has applied a source policy that excludes the
// browser), recovery; candidate mode adds allowed (sign in and out, e.g. over the other address
// family) and throttle (last: an unknown account until the server throttles it).
//
// Mode candidate (DEC-083, the default of section 88 U): the DEC-083 candidate release serves its own
// shell; the pages are the routed /setup, /sign-in and the signed-in shell, with the candidate's
// restricted same-origin transport. Nothing is intercepted: every request, header and redirect is the
// installation's own. <run-dir>/en.json and <run-dir>/candidate-en.json are the UI's resources.
//
// Mode harness (DEC-082 item 4):
// The non-shipped harness (frontend/src/identity/harness, built by
// frontend/scripts/build-identity-harness.mjs into <run-dir>/harness) is served by this test at
// <origin>/harness/ through Playwright's request routing, so the page has the installation's own
// origin and every /api/v1 request goes over HTTPS to the real installation (same origin, the
// browser's own Origin, Sec-Fetch-Site, cookies and CSRF handling). The page gets its transport
// from an init script (globalThis.__aegisTransport = the browser's fetch): the product shell keeps
// its no-network lint rule and has no transport of its own.
//
// Same isolation as browser-identity.mjs (F-035): unprivileged account, no capabilities, no Docker
// socket, Chromium sandbox on, the synthetic server key pinned by its SPKI hash.
//
// Secrets: the setup token is read from <run-dir>/setup-token (0600, synthetic, removed by the
// suite after setup); the password is generated here; the TOTP secrets and recovery codes are read
// from the page as a user would. They are kept only in <run-dir>/ui-state.json (0600) and written,
// for the suite's canary scan, to <run-dir>/ui-secrets.json; the observed responses go to
// <run-dir>/ui-observations.jsonl (0600) for identity-parity.py. Nothing secret is printed: the
// log holds check names, statuses and problem codes only.
import { createHash, createHmac, randomBytes } from "node:crypto";
import { appendFileSync, existsSync, readFileSync, writeFileSync } from "node:fs";
import { connect } from "node:net";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require("playwright-core"); } catch { playwright = require("playwright"); }
const { chromium } = playwright;

const [phase, origin, connectIp, spki, executable, runDir, modeArg] = process.argv.slice(2);
const mode = modeArg ?? "harness";
const PHASES = mode === "candidate" ? ["setup", "sign-in", "denied", "recovery", "allowed", "throttle"] : ["setup", "sign-in", "denied", "recovery"];
if (!PHASES.includes(phase) || !["harness", "candidate"].includes(mode) || !origin || !connectIp || !spki || !executable || !runDir) {
  throw new Error("usage: browser-identity-ui.mjs <setup|sign-in|denied|recovery|allowed|throttle> <origin> <ip> <spki> <chrome> <run-dir> [harness|candidate]");
}
const CANDIDATE = mode === "candidate";
/** The page of a view: the harness's hash views or the candidate's routes. */
const view = (v) => (CANDIDATE ? `${origin}${v === "session" ? "/" : `/${v}`}` : `${origin}/harness/#${v}`);
const site = new URL(origin).hostname;
const harnessDir = path.join(runDir, "harness");
const statePath = path.join(runDir, "ui-state.json");
const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok: Boolean(ok) });
  console.log(`${ok ? "PASS" : "FAIL"} [${phase}] ${name}${detail && !ok ? ` (${detail})` : ""}`);
};
const writePrivate = (file, text) => writeFileSync(file, text, { mode: 0o600 });
const state = existsSync(statePath) ? JSON.parse(readFileSync(statePath, "utf8"))
  : { username: "ui-admin", display: CANDIDATE ? "UI Candidate Administrator" : "UI Harness Administrator", canaries: [] };
const saveState = () => {
  writePrivate(statePath, JSON.stringify(state));
  // The canary scan's format (section 88 canary_scan): every secret this browser used or saw.
  writePrivate(path.join(runDir, "ui-secrets.json"), JSON.stringify({
    admin: { password: state.password ?? "", secret: state.secret ?? "" },
    canaries: state.canaries,
  }));
};
const canary = (kind, value) => { if (value && !state.canaries.some((c) => c.value === value)) state.canaries.push({ kind, value }); };

// --- TOTP (RFC 6238), the authenticator a user would run: never reuses a step ---------------------
const b32 = (s) => {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of s.replace(/=+$/, "")) bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  return Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
};
const hotp = (secret, counter) => {
  const buf = Buffer.alloc(8); buf.writeBigUInt64BE(BigInt(counter));
  const d = createHmac("sha1", b32(secret)).update(buf).digest();
  const o = d[d.length - 1] & 0x0f;
  return String((d.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
};
const stepNow = () => Math.floor(Date.now() / 30000);
async function totp(which) {
  const lastKey = `${which}Last`;
  for (;;) {
    const now = stepNow();
    const last = state[lastKey];
    // Near the end of a step start from the current one (the server accepts its own step -1 to +1).
    const low = (Date.now() % 30000) < 25000 ? now - 1 : now;
    const step = last == null ? low : Math.max(low, last + 1);
    if (step <= now + 1) { state[lastKey] = step; saveState(); return hotp(state[which], step); }
    await new Promise((r) => setTimeout(r, 30000 - (Date.now() % 30000) + 200));
  }
}

// --- isolation (F-035) -----------------------------------------------------------------------------
const status = (pid) => Object.fromEntries(
  readFileSync(`/proc/${pid}/status`, "utf8").split("\n").filter(Boolean).map((l) => l.split(/:\s*/, 2)));
const self = status("self");
check("runner is not root", process.getuid() !== 0 && process.getgid() !== 0);
check("runner has no capabilities and no_new_privs", /^0+$/.test(self.CapEff) && /^0+$/.test(self.CapBnd) && self.NoNewPrivs === "1");
const docker = await new Promise((resolve) => {
  const s = connect("/var/run/docker.sock");
  s.on("connect", () => { s.destroy(); resolve("connected"); });
  s.on("error", (e) => resolve(e.code));
});
check("runner cannot reach the Docker daemon socket", docker === "EACCES" || docker === "ENOENT", docker);

const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/proxy/i.test(k)));
const browser = await chromium.launch({
  env, executablePath: executable, chromiumSandbox: true,
  args: [`--host-resolver-rules=MAP ${site} ${connectIp.includes(":") ? `[${connectIp}]` : connectIp}`, // an IPv6 literal in brackets
    `--ignore-certificate-errors-spki-list=${spki}`],
});
console.log(`browser ${browser.version()}`);

// --- one browser context = one user agent profile ---------------------------------------------------
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json" };
const RECORDED = ["content-type", "cache-control", "www-authenticate", "retry-after", "x-request-id", "location"];
let seq = 0;
let latest = null; // the CSRF token of the current browser profile (reset with each new profile)
const traffic = [];
function parseCookie(line) {
  const [pair, ...attrs] = line.split(";").map((s) => s.trim());
  const eq = pair.indexOf("=");
  const name = pair.slice(0, eq); const value = pair.slice(eq + 1);
  const out = { name, value, path: false, domain: false, "max-age": false, expires: false, samesite: false, secure: false, httponly: false };
  for (const a of attrs) {
    const [k, ...v] = a.split("="); const key = k.toLowerCase();
    if (key === "secure" || key === "httponly") out[key] = true;
    else if (key in out) out[key] = v.join("=");
  }
  out.deleted = value === "" || value === '""' || out["max-age"] === "0";
  return out;
}
async function newContext(storageState) {
  if (!storageState) latest = null;
  const context = await browser.newContext(storageState ? { storageState } : {});
  if (!CANDIDATE) {
    await context.addInitScript(() => {
      // The harness transport: the browser's own fetch, same origin, with its cookies.
      globalThis.__aegisTransport = (input, init) => fetch(input, init);
    });
    await context.route(`${origin}/harness/**`, async (route) => {
      const rel = new URL(route.request().url()).pathname.replace(/^\/harness\/?/, "") || "index.html";
      const file = path.join(harnessDir, path.normalize(rel));
      if (!file.startsWith(harnessDir + path.sep) || !existsSync(file)) return route.fulfill({ status: 404, body: "" });
      return route.fulfill({ status: 200, contentType: TYPES[path.extname(file)] ?? "application/octet-stream", body: readFileSync(file) });
    });
  }
  // Network-level failures (no HTTP answer) are logged with Chromium's reason; they never count as
  // an exchange (settle() records answers only).
  context.on("requestfailed", (r) => {
    const url = new URL(r.url());
    if (url.origin === origin) console.log(`[${phase}] request failed: ${r.method()} ${url.pathname} ${r.failure()?.errorText ?? "?"}`);
  });
  context.on("request", (r) => {
    const url = new URL(r.url());
    if (url.origin !== origin || !url.pathname.startsWith("/api/v1/")) return;
    const entry = { seq: ++seq, method: r.method(), path: url.pathname, request: r };
    entry.headers = r.allHeaders();
    // Read the body as soon as it arrives: Chromium drops response bodies when the page navigates
    // (the candidate's routed pages navigate between an exchange and the phase's settle()).
    entry.text = r.response().then((res) => (res ? res.text().catch(() => "") : "")).catch(() => "");
    traffic.push(entry);
  });
  return context;
}
async function settle(caseName) {
  // Every /api/v1 exchange of this phase: the observation for identity-parity.py, the CSRF trail.
  const out = [];
  for (const t of traffic.splice(0)) {
    // A request without an answer (failed, or none within 30 s) is not an exchange.
    const response = await Promise.race([t.request.response().catch(() => null), new Promise((r) => setTimeout(() => r(null), 30000))]);
    if (!response) { console.log(`[${phase}] ${caseName}: ${t.method} ${t.path} without an answer`); continue; }
    const sent = await t.headers;
    const headersArray = await response.headersArray();
    const headers = {};
    for (const h of RECORDED) { const v = await response.headerValue(h); if (v !== null) headers[h] = v; }
    const cookies = headersArray.filter((h) => h.name.toLowerCase() === "set-cookie").flatMap((h) => h.value.split("\n")).map(parseCookie);
    let body = null;
    const text = await t.text;
    if (text) { try { body = JSON.parse(text); } catch { body = { "<non-json>": text.slice(0, 200) }; } }
    const obs = {
      scenario: "ui", case: `${phase}/${caseName}/${t.seq}`, client: "browser", method: t.method, path: t.path,
      status: response.status(), headers, cookies, body, elapsed_ms: 0, local: null,
      sent: { origin: sent.origin ?? null, "sec-fetch-site": sent["sec-fetch-site"] ?? null, csrf: Boolean(sent["x-csrftoken"]) },
    };
    appendFileSync(path.join(runDir, "ui-observations.jsonl"), `${JSON.stringify(obs)}\n`, { mode: 0o600 });
    for (const c of cookies) if (c.name === "__Host-aegis_session" && !c.deleted) canary("session-key", c.value);
    const csrfSent = sent["x-csrftoken"] ?? null;
    const current = csrfSent !== null && csrfSent === latest;
    const latestBefore = latest ? sha(latest) : null;
    const issued = tokenOf(obs);
    if (issued && obs.status < 300) latest = issued;
    out.push({ ...obs, csrfSent, current, expected: latestBefore });
  }
  return out;
}
const tokenOf = (o) => o.body?.csrf_token ?? o.body?.session?.csrf_token ?? null;
const sha = (v) => createHash("sha256").update(v).digest("hex").slice(0, 12);
/** CSRF trail: every unsafe request carried the token of the latest token-bearing answer before it. */
/** CSRF trail: every unsafe request carried the token of the latest token-bearing answer before it
 * (marked per exchange by settle(), in request order, across the whole browser profile). */
function csrfTrail(exchanges, label) {
  const used = exchanges.filter((o) => o.method !== "GET" && o.method !== "HEAD")
    .map((o) => ({ op: `${o.method} ${o.path}`, token: o.csrfSent ? sha(o.csrfSent) : null, current: o.current, expected: o.expected }));
  console.log(`[${phase}] ${label} CSRF trail: ${used.map((u) => `${u.op} ${u.current ? "current" : `STALE (sent ${u.token ?? "none"}, latest ${u.expected ?? "none"})`}`).join(", ")}`);
  return { ok: used.every((u) => u.current), used };
}
const sequence = (exchanges) => exchanges.map((o) => `${o.method} ${o.path} ${o.status}${o.body?.code ? ` ${o.body.code}` : ""}`);

// --- accessibility checks on the rendered view --------------------------------------------------------
async function a11y(page, label) {
  const r = await page.evaluate(() => {
    const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
    const inputs = [...document.querySelectorAll("input")].filter(visible);
    const unlabelled = inputs.filter((i) => i.labels.length === 0 && !i.getAttribute("aria-label")).length;
    const buttons = [...document.querySelectorAll("button")].filter(visible);
    const unnamed = buttons.filter((b) => !(b.textContent ?? "").trim() && !b.getAttribute("aria-label")).length;
    const invalid = inputs.filter((i) => i.getAttribute("aria-invalid") === "true");
    const described = invalid.every((i) => (i.getAttribute("aria-describedby") ?? "").split(" ").some((id) => (document.getElementById(id)?.textContent ?? "").trim()));
    return { lang: document.documentElement.lang, h1: document.querySelectorAll("h1").length, inputs: inputs.length, unlabelled, buttons: buttons.length, unnamed, invalid: invalid.length, described };
  });
  check(`${label}: accessible (lang en, one h1, ${r.inputs} labelled input(s), ${r.buttons} named button(s), invalid fields described)`,
    r.lang === "en" && r.h1 === 1 && r.unlabelled === 0 && r.unnamed === 0 && r.described, JSON.stringify(r));
}
async function alertShown(page, text, label) {
  const alert = page.getByRole("alert");
  await alert.waitFor({ timeout: 20000 });
  const got = (await alert.textContent())?.trim();
  const focused = await page.evaluate(() => document.activeElement?.getAttribute("role") === "alert");
  check(`${label}: alert "${text}" announced and focused`, got === text && focused, `${got} focused=${focused}`);
}
async function noSecretsInDom(page, label, values) {
  const html = await page.evaluate(() => document.documentElement.outerHTML);
  const left = values.filter((v) => v && html.includes(v)).length;
  check(`${label}: no secret left in the page (${values.filter(Boolean).length} values checked)`, left === 0, `${left} found`);
}
async function sessionIs(page, want, label) {
  if (CANDIDATE) {
    // The candidate asks the server on every page load: the session bar, or the sign-in page.
    await page.goto(view("session"));
    let got;
    if (want === "signed out") {
      await page.getByRole("heading", { name: E.signIn.heading }).waitFor({ timeout: 20000 });
      got = new URL(page.url()).pathname === "/sign-in" ? "signed out" : `at ${new URL(page.url()).pathname}`;
    } else {
      const bar = page.locator('[data-session="principal"]');
      await bar.waitFor({ timeout: 20000 });
      got = ((await bar.textContent()) ?? "").trim() === C.signedInAs.replace("{{name}}", state.display) ? `signed in: ${state.display}` : (await bar.textContent());
    }
    check(`${label}: the page shows "${want}"`, got === want, got);
    return;
  }
  await page.getByRole("button", { name: "Harness: session" }).click();
  await page.getByRole("button", { name: "Check session" }).click();
  const box = page.locator('[data-harness="session-state"]');
  await page.waitForFunction(() => !/^unknown$/.test(document.querySelector('[data-harness="session-state"]')?.textContent ?? ""));
  const got = (await box.textContent())?.trim();
  check(`${label}: session view shows "${want}"`, got === want, got);
}
async function revoked(context, page, label) {
  // Revocation: the cookie as it was before sign-out, in a fresh browser profile, is refused.
  const before = await context.storageState();
  await page.getByRole("button", { name: "Sign out" }).click();
  if (CANDIDATE) await page.getByRole("heading", { name: E.signIn.heading }).waitFor({ timeout: 20000 });
  else await page.locator('[data-harness="session-state"]', { hasText: "signed out by request" }).waitFor();
  const out = (await settle(`${label}-sign-out`)).filter((o) => o.method === "DELETE");
  check(`${label}: deleteSession 204 clears the session cookie`, out.length === 1 && out[0].status === 204
    && out[0].cookies.some((c) => c.name === "__Host-aegis_session" && c.deleted), JSON.stringify(sequence(out)));
  const replay = await newContext(before);
  const p2 = await replay.newPage();
  if (!CANDIDATE) await p2.goto(view("session"));
  await sessionIs(p2, "signed out", `${label}: replayed pre-sign-out cookie`);
  const ex = (await settle(`${label}-replay`)).filter((o) => o.path === "/api/v1/session" && o.method === "GET");
  check(`${label}: the revoked session cookie gets 401 with the AEGIS-Session challenge`,
    ex.length >= 1 && ex.every((o) => o.status === 401 && o.headers["www-authenticate"] === 'AEGIS-Session realm="aegis"'), JSON.stringify(sequence(ex)));
  await replay.close();
}
const E = JSON.parse(readFileSync(CANDIDATE ? path.join(runDir, "en.json") : path.join(harnessDir, "en.json"), "utf8")).identity;
const C = CANDIDATE ? JSON.parse(readFileSync(path.join(runDir, "candidate-en.json"), "utf8")).candidate : {};
/** Signed in: the harness's session view, or the candidate shell with its session bar. */
async function signedInView(page) {
  if (CANDIDATE) await page.locator('[data-session="principal"]').waitFor({ timeout: 20000 });
  else await page.getByRole("heading", { name: "Session (harness)" }).waitFor({ timeout: 20000 });
}
/** DEC-083: what the candidate keeps in the browser: nothing but the HttpOnly session cookie. */
async function nothingStored(page, label) {
  const r = await page.evaluate(async () => ({
    local: localStorage.length, session: sessionStorage.length,
    idb: (await indexedDB.databases()).length,
    workers: (await navigator.serviceWorker?.getRegistrations?.() ?? []).length,
    caches: (await caches.keys()).length,
    cookies: document.cookie.split(";").map((c) => c.trim().split("=")[0]).filter(Boolean),
  }));
  // The only script-readable cookie is the server's CSRF cookie (Django's, set by the server, not a
  // credential); the session cookie is HttpOnly and the client writes no cookie of its own.
  check(`${label}: nothing stored by the client (Web Storage, IndexedDB, service workers, Cache Storage; readable cookies only the server's csrftoken)`,
    r.local === 0 && r.session === 0 && r.idb === 0 && r.workers === 0 && r.caches === 0 && r.cookies.every((n) => n === "csrftoken"), JSON.stringify(r));
}
async function signIn(page, which = "secret") {
  await page.getByLabel(E.signIn.username).fill(state.username);
  await page.getByLabel(E.signIn.password).fill(state.password);
  await page.getByRole("button", { name: E.signIn.continue }).click();
  await page.getByLabel(E.signIn.totpCode).fill(await totp(which));
  await page.getByRole("button", { name: E.signIn.signIn, exact: true }).click();
}

try {
  if (phase === "setup") {
    const token = readFileSync(path.join(runDir, "setup-token"), "utf8").trim();
    const context = await newContext();
    const page = await context.newPage();
    if (CANDIDATE) {
      // Signed out with setup open, any path leads to /setup; the installation serves the candidate
      // shell itself with the product's strict CSP.
      const doc = await page.goto(`${origin}/findings`);
      const csp = (await doc?.headerValue("content-security-policy")) ?? "";
      check("candidate shell served by the installation with the strict CSP (script-src 'self', connect-src 'self')",
        doc?.status() === 200 && /script-src 'self'/.test(csp) && /connect-src 'self'/.test(csp) && /default-src 'none'/.test(csp), csp);
      await page.getByLabel(E.setup.token).waitFor();
      check("signed out with setup open, /findings leads to /setup (route guard)", new URL(page.url()).pathname === "/setup");
      check("no shell navigation without a session", (await page.getByRole("navigation").count()) === 0);
      const replaced = path.join(runDir, "setup-token-replaced");
      if (existsSync(replaced)) {
        // The first token of `aegisctl identity setup-token`, replaced by its second run.
        const old = readFileSync(replaced, "utf8").trim();
        canary("setup-token", old);
        await page.getByLabel(E.setup.token).fill(old);
        await page.getByRole("button", { name: E.setup.verifyToken }).click();
        await alertShown(page, E.error.setupUnavailable, "replaced setup token");
        const rx = await settle("replaced-token");
        check("the replaced token is refused by the server (setup-unavailable)", rx.some((o) => o.path === "/api/v1/setup/token" && o.body?.code === "setup-unavailable"), JSON.stringify(sequence(rx)));
        await page.reload();
        await page.getByLabel(E.setup.token).waitFor();
        await settle("reload");
      }
    } else {
      const doc = await page.goto(view("setup"));
      check("harness page served at the installation's origin", doc?.status() === 200 && new URL(page.url()).origin === origin);
      await page.getByLabel(E.setup.token).waitFor();
      check("harness is the test build (banner present)", (await page.locator('[data-harness="banner"]').count()) === 1);
    }
    await a11y(page, "setup token step");
    // A wrong token: refused with the stable setup-unavailable code, shown as translated text.
    await page.getByLabel(E.setup.token).fill(`synthetic-wrong-${randomBytes(12).toString("hex")}`);
    await page.getByRole("button", { name: E.setup.verifyToken }).click();
    await alertShown(page, E.error.setupUnavailable, "wrong setup token");
    let ex = await settle("wrong-token");
    console.log(`[setup] wrong token: ${JSON.stringify(sequence(ex))}`);
    check("wrong token refused by the server (setup-unavailable)", ex.some((o) => o.path === "/api/v1/setup/token" && o.body?.code === "setup-unavailable"));
    await page.reload();
    await page.getByLabel(E.setup.token).fill(token);
    await page.getByLabel(E.setup.token).press("Enter"); // keyboard submission
    await page.getByLabel(E.setup.username).waitFor();
    state.secret = ((await page.getByLabel(E.totp.secretAria).textContent()) ?? "").replace(/\s+/g, "");
    const uri = await page.getByRole("link", { name: E.totp.openApp }).getAttribute("href");
    check("TOTP secret shown for manual entry (base32) with an otpauth link (no QR code)", /^[A-Z2-7]{16,}$/.test(state.secret) && /^otpauth:\/\/totp\//.test(uri ?? "") && (await page.locator("img, canvas, svg").count()) === 0);
    canary("totp-secret", state.secret);
    canary("setup-token", token);
    state.password = `ui-${randomBytes(18).toString("base64url")}`;
    canary("password", state.password);
    saveState();
    await a11y(page, "setup form");
    const fill = async (password, code) => {
      await page.getByLabel(E.setup.username).fill(state.username);
      await page.getByLabel(E.setup.displayName).fill(state.display);
      await page.getByLabel(E.setup.password).fill(password);
      await page.getByLabel(E.setup.totpCode).fill(code);
      await page.getByRole("button", { name: E.setup.complete }).click();
    };
    // A common password (with a valid code: the code is checked first, and setup records no step):
    // the field error from the server's password validators, linked to the field.
    await fill("password1234", hotp(state.secret, stepNow()));
    await alertShown(page, E.error.validation, "common password");
    await page.getByText(E.field.passwordTooCommon).waitFor();
    await a11y(page, "setup form with field errors");
    ex = await settle("weak-password");
    console.log(`[setup] common password: ${JSON.stringify(sequence(ex))}`);
    // A wrong code with a valid password.
    await fill(state.password, hotp(state.secret, stepNow() + 20));
    await page.getByText(E.field.totpInvalid).waitFor();
    check("wrong TOTP code shown as a field error", true);
    ex = [...ex, ...(await settle("wrong-code"))];
    await fill(state.password, await totp("secret"));
    await page.getByRole("heading", { name: E.recovery.heading }).waitFor({ timeout: 20000 });
    const codes = await page.locator("ol li code").allTextContents();
    state.codes = codes.map((c) => c.trim());
    for (const c of state.codes) canary("recovery-code", c);
    saveState();
    check(`setup completed: ${state.codes.length} recovery codes shown once`, state.codes.length === 10);
    const cont = page.getByRole("button", { name: E.recovery.continue });
    check("Continue stays disabled until the codes are acknowledged", await cont.isDisabled());
    await page.getByLabel(E.recovery.stored).focus();
    await page.keyboard.press("Space");
    await cont.click();
    await page.getByRole("status").filter({ hasText: E.setup.done }).waitFor();
    check("setup done message announced (role status)", true);
    await noSecretsInDom(page, "after acknowledgement", [state.secret, uri, token, state.password, ...state.codes]);
    ex = [...ex, ...(await settle("complete"))];
    const trail = csrfTrail(ex, "setup");
    check("every unsafe setup request carried the current CSRF token", trail.ok);
    const unsafe = ex.filter((o) => o.method !== "GET" && o.method !== "HEAD");
    const iToken = unsafe.findLastIndex((o) => o.path === "/api/v1/setup/token" && o.status === 200);
    const verified = unsafe[iToken];
    const completed = unsafe.slice(iToken + 1).find((o) => o.path === "/api/v1/setup/complete");
    check("verifySetupToken rotated the CSRF token: completeSetup used a new one",
      verified?.csrfSent && completed?.csrfSent && verified.csrfSent !== completed.csrfSent);
    check("the UI fetched getAuthCsrf again after the rotation", ex.findLastIndex((o) => o.path === "/api/v1/auth/csrf") > ex.findLastIndex((o) => o.path === "/api/v1/setup/token" && o.status === 200));
    // Harness mode: Sec-Fetch-Site is added below the interception layer that serves the harness, so
    // only Origin is visible. Candidate mode intercepts nothing: both are the browser's own.
    const cross = ex.filter((o) => o.method !== "GET" && (o.sent.origin !== origin || (CANDIDATE && o.sent["sec-fetch-site"] !== "same-origin")));
    check(`all unsafe identity requests carried the browser's own same-origin Origin${CANDIDATE ? " and Sec-Fetch-Site" : ""}`, cross.length === 0,
      JSON.stringify(cross.map((o) => [o.method, o.path, o.sent.origin, o.sent["sec-fetch-site"]])));
    const session = ex.find((o) => o.path === "/api/v1/setup/complete" && o.status === 201);
    const cookie = session?.cookies.find((c) => c.name === "__Host-aegis_session");
    check("completeSetup set the __Host- session cookie (Secure, HttpOnly, SameSite=Lax, Path=/)", cookie && cookie.secure && cookie.httponly && /lax/i.test(cookie.samesite) && cookie.path === "/" && !cookie.domain);
    check("the session cookie is not readable by page scripts", !(await page.evaluate(() => document.cookie)).includes("__Host-aegis_session"));
    if (CANDIDATE) {
      await page.getByRole("button", { name: C.continue }).click();
      await signedInView(page);
      check("after setup the candidate shows the shell with its navigation", (await page.getByRole("navigation").count()) === 1 && new URL(page.url()).pathname === "/");
      await nothingStored(page, "after setup");
      await settle("continue");
    }
    await sessionIs(page, `signed in: ${state.display}`, "after setup");
    await revoked(context, page, "setup session");
    await context.close();
  }

  if (phase === "sign-in") {
    const context = await newContext();
    const page = await context.newPage();
    await page.goto(CANDIDATE ? `${origin}/setup` : view("sign-in"));
    await page.getByLabel(E.signIn.username).waitFor();
    if (CANDIDATE) check("setup closed: /setup leads to /sign-in (route guard)", new URL(page.url()).pathname === "/sign-in");
    await a11y(page, "sign-in password step");
    // A stale CSRF token (rewritten on the wire by this test): the server's csrf-failed, shown as text.
    let stale = true;
    await page.route(`${origin}/api/v1/session`, async (route) => {
      if (stale && route.request().method() === "POST") {
        stale = false;
        return route.continue({ headers: { ...(await route.request().allHeaders()), "x-csrftoken": randomBytes(16).toString("hex") } });
      }
      return route.continue();
    });
    await page.getByLabel(E.signIn.username).fill(state.username);
    await page.getByLabel(E.signIn.password).fill(state.password);
    await page.getByRole("button", { name: E.signIn.continue }).click();
    await alertShown(page, E.error.csrfFailed, "stale CSRF token");
    let ex = await settle("stale-csrf");
    check("stale token refused before the credential check (403 csrf-failed)", ex.some((o) => o.path === "/api/v1/session" && o.status === 403 && o.body?.code === "csrf-failed"), JSON.stringify(sequence(ex)));
    await page.unroute(`${origin}/api/v1/session`);
    // Keyboard only: type and submit with Enter.
    await page.getByLabel(E.signIn.password).fill(state.password);
    await page.getByLabel(E.signIn.password).press("Enter");
    await page.getByLabel(E.signIn.totpCode).waitFor();
    await a11y(page, "sign-in second factor step");
    await page.getByLabel(E.signIn.totpCode).fill(await totp("secret"));
    await page.getByLabel(E.signIn.totpCode).press("Enter");
    await signedInView(page);
    if (CANDIDATE) {
      await page.goto(`${origin}/sign-in`);
      await signedInView(page);
      check("signed in: /sign-in leads to the shell (route guard)", new URL(page.url()).pathname === "/");
      await nothingStored(page, "after sign-in");
    }
    await sessionIs(page, `signed in: ${state.display}`, "after sign-in");
    ex = await settle("sign-in");
    console.log(`[sign-in] ${JSON.stringify(sequence(ex))}`);
    const trail = csrfTrail(ex, "sign-in");
    check("every unsafe sign-in request carried the current CSRF token", trail.ok);
    const create = trail.used.find((u) => u.op === "POST /api/v1/session");
    const second = trail.used.find((u) => u.op === "POST /api/v1/session/second_factor");
    check("createSession rotated the CSRF token: secondFactor used a new one", create && second && create.token !== second.token);
    const iCreate = ex.findIndex((o) => o.path === "/api/v1/session" && o.method === "POST");
    const iSecond = ex.findIndex((o) => o.path === "/api/v1/session/second_factor");
    check("the UI fetched getAuthCsrf between createSession and secondFactor", ex.slice(iCreate + 1, iSecond).some((o) => o.path === "/api/v1/auth/csrf" && o.status === 200));
    await revoked(context, page, "signed-in session");
    await noSecretsInDom(page, "after sign-out", [state.secret, state.password, ...state.codes]);
    await context.close();
  }

  if (phase === "denied") {
    const context = await newContext();
    const page = await context.newPage();
    await page.goto(view("sign-in"));
    await page.getByLabel(E.signIn.username).fill(state.username);
    await page.getByLabel(E.signIn.password).fill(state.password);
    await page.getByRole("button", { name: E.signIn.continue }).click();
    await alertShown(page, E.error.sourceNotAllowed, `source not allowed (browser connects to ${connectIp})`);
    const ex = await settle("denied");
    console.log(`[denied] ${JSON.stringify(sequence(ex))}`);
    check("the installation refused the browser's address (403 source-not-allowed)", ex.some((o) => o.status === 403 && o.body?.code === "source-not-allowed"));
    check("no session cookie was set", ex.every((o) => !o.cookies.some((c) => c.name === "__Host-aegis_session" && !c.deleted)));
    await a11y(page, "source refusal");
    await context.close();
  }

  if (phase === "recovery") {
    const context = await newContext();
    const page = await context.newPage();
    await page.goto(view("sign-in"));
    await page.getByLabel(E.signIn.username).fill(state.username);
    await page.getByLabel(E.signIn.password).fill(state.password);
    await page.getByRole("button", { name: E.signIn.continue }).click();
    await page.getByRole("button", { name: E.signIn.useRecovery }).click();
    await page.getByLabel(E.signIn.recoveryCode).fill(state.codes[0]);
    await page.getByRole("button", { name: E.signIn.signIn, exact: true }).click();
    await page.getByRole("heading", { name: E.signIn.reenrolHeading }).waitFor({ timeout: 20000 });
    check("a recovery code leads to TOTP re-enrolment (next: enrol_totp)", true);
    await a11y(page, "re-enrolment");
    await page.getByRole("button", { name: E.enrol.start }).click();
    await page.getByLabel(E.totp.secretAria).waitFor();
    state.oldSecret = state.secret; state.oldSecretLast = state.secretLast;
    state.secret = ((await page.getByLabel(E.totp.secretAria).textContent()) ?? "").replace(/\s+/g, "");
    state.secretLast = null;
    canary("totp-secret", state.secret);
    saveState();
    check("a new TOTP secret, different from the replaced one", /^[A-Z2-7]{16,}$/.test(state.secret) && state.secret !== state.oldSecret);
    await page.getByLabel(E.enrol.code).fill(await totp("secret"));
    await page.getByRole("button", { name: E.enrol.confirm }).click();
    await page.getByRole("heading", { name: E.recovery.heading }).waitFor({ timeout: 20000 });
    const used = state.codes[0];
    state.oldCodes = state.codes;
    state.codes = (await page.locator("ol li code").allTextContents()).map((c) => c.trim());
    for (const c of state.codes) canary("recovery-code", c);
    saveState();
    check(`re-enrolment confirmed: ${state.codes.length} new recovery codes`, state.codes.length === 10 && !state.codes.includes(used));
    await page.getByLabel(E.recovery.stored).check();
    await page.getByRole("button", { name: E.recovery.continue }).click();
    await signedInView(page);
    await noSecretsInDom(page, "after re-enrolment", [state.secret, state.oldSecret, state.password, ...state.codes, ...state.oldCodes]);
    let ex = await settle("recovery");
    console.log(`[recovery] ${JSON.stringify(sequence(ex))}`);
    check("every unsafe recovery request carried the current CSRF token", csrfTrail(ex, "recovery").ok);
    await sessionIs(page, `signed in: ${state.display}`, "after re-enrolment");
    await revoked(context, page, "re-enrolled session");
    await context.close();

    // The replaced authenticator no longer signs in; the new one does.
    const c2 = await newContext();
    const p2 = await c2.newPage();
    await p2.goto(view("sign-in"));
    await p2.getByLabel(E.signIn.username).fill(state.username);
    await p2.getByLabel(E.signIn.password).fill(state.password);
    await p2.getByRole("button", { name: E.signIn.continue }).click();
    await p2.getByLabel(E.signIn.totpCode).fill(await totp("oldSecret"));
    await p2.getByRole("button", { name: E.signIn.signIn, exact: true }).click();
    await alertShown(p2, E.error.invalidCredentials, "code of the replaced authenticator");
    check("after the refusal the UI starts again from the password", await p2.getByLabel(E.signIn.password).isVisible());
    ex = await settle("old-authenticator");
    check("server refused the replaced authenticator (401 invalid-credentials)", ex.some((o) => o.path === "/api/v1/session/second_factor" && o.status === 401 && o.body?.code === "invalid-credentials"), JSON.stringify(sequence(ex)));
    await p2.getByLabel(E.signIn.username).fill(state.username);
    await p2.getByLabel(E.signIn.password).fill(state.password);
    await p2.getByRole("button", { name: E.signIn.continue }).click();
    await p2.getByLabel(E.signIn.totpCode).fill(await totp("secret"));
    await p2.getByRole("button", { name: E.signIn.signIn, exact: true }).click();
    await signedInView(p2);
    await sessionIs(p2, `signed in: ${state.display}`, "new authenticator");
    await settle("new-authenticator");
    await c2.close();
  }

  if (phase === "allowed") {
    // Candidate: the source policy admits this address (family): sign in, see the shell, sign out.
    const context = await newContext();
    const page = await context.newPage();
    await page.goto(view("sign-in"));
    await signIn(page);
    await signedInView(page);
    await sessionIs(page, `signed in: ${state.display}`, `allowed source (browser connects to ${connectIp})`);
    const ex = await settle("allowed");
    check(`sign-in admitted over ${connectIp}`, ex.some((o) => o.path === "/api/v1/session/second_factor" && o.status === 200), JSON.stringify(sequence(ex)));
    await revoked(context, page, `allowed over ${connectIp}`);
    await context.close();
  }

  if (phase === "throttle") {
    // Candidate, last phase: an unknown account (the administrator's budget stays untouched) until
    // the server throttles; the UI shows the wait from Retry-After, announced.
    const context = await newContext();
    const page = await context.newPage();
    await page.goto(view("sign-in"));
    await page.getByLabel(E.signIn.username).waitFor({ timeout: 30000 });
    let throttled = null;
    for (let i = 1; i <= 40 && !throttled; i++) {
      await page.getByLabel(E.signIn.username).fill("ui-throttle-probe");
      await page.getByLabel(E.signIn.password).fill(`synthetic-wrong-${randomBytes(9).toString("hex")}`);
      const answered = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/v1/session" && r.request().method() === "POST", { timeout: 30000 })
        .then(() => true, () => false);
      await page.getByRole("button", { name: E.signIn.continue }).click();
      if (!(await answered)) {
        // No HTTP answer (seen on arm64 right after the installation restarted; the reason is logged
        // by the requestfailed handler): reload and try again; only answers count as attempts.
        console.log(`[throttle] attempt ${i}: no answer within 30 s; reloading the page`);
        await settle(`throttle-${i}-unanswered`);
        await page.reload();
        await page.getByLabel(E.signIn.username).waitFor({ timeout: 30000 });
        continue;
      }
      await page.getByRole("alert").waitFor({ timeout: 20000 });
      const ex = await settle(`throttle-${i}`);
      throttled = ex.find((o) => o.status === 429) ?? null;
      if (throttled) console.log(`[throttle] throttled after ${i} attempt(s): ${JSON.stringify(sequence(ex))}`);
    }
    const retry = throttled?.headers["retry-after"];
    check("the server throttles repeated attempts (429 with a numeric Retry-After)", throttled !== null && /^\d+$/.test(retry ?? ""), retry);
    const minutes = Math.max(1, Math.ceil(Number(retry ?? 0) / 60));
    const want = (minutes === 1 ? E.error.tooManyAttemptsRetry_one : E.error.tooManyAttemptsRetry_other).replace("{{count}}", String(minutes));
    await alertShown(page, want, "throttled");
    await a11y(page, "throttled sign-in");
    await context.close();
  }
} catch (error) {
  // First line and the locator waited for (labels only, never a typed value).
  const lines = String(error).split("\n");
  console.log(`[${phase}] exchanges before the error: ${JSON.stringify(sequence(await settle("error").catch(() => [])))}`);
  check(`unexpected error: ${lines[0]} ${lines.find((l) => /waiting for/.test(l))?.trim() ?? ""}`, false);
} finally {
  saveState();
  await browser.close();
}
const failed = results.filter((r) => !r.ok);
console.log(`[${phase}] ${results.length - failed.length}/${results.length} identity interface browser checks passed`);
process.exit(failed.length ? 1 : 0);

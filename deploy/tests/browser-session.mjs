// SPDX-License-Identifier: AGPL-3.0-only
// TEST ONLY (COORD-20261225-PO-013, F-099): a real browser's own session across an installer
// restore, against a disposable installation of the test-only release fidentity (section 88 Y).
// Usage:
//   node browser-session.mjs <https-origin> <connect-ip[:port]> <server-spki-sha256-base64> <chrome-executable> \
//        <state-file> sign-in <credentials-file>
//   node browser-session.mjs <https-origin> <connect-ip[:port]> <server-spki-sha256-base64> <chrome-executable> \
//        <state-file> check <expected-status>
// sign-in: the served page signs in the synthetic administrator through the same-origin API
//   (getAuthCsrf, createSession with password, verifySessionSecondFactor with a TOTP code computed
//   here), then getSession must answer 200; the browser's cookies are saved to <state-file>.
//   <credentials-file> (JSON: username, password, secret, last_step) is read once; the TOTP step
//   used is written to <state-file>.step so the suite's other client never replays it. Nothing
//   secret is printed: only statuses, problem codes and cookie names.
// check: a new browser context with the cookies of <state-file> loads the page and calls
//   getSession; its status must be <expected-status> (200 before the restore, 401 after it).
// Started by the suite under the same unprivileged account and isolation as browser-identity.mjs
// (F-035; checked again here). Chromium's sandbox stays on; the synthetic server key is pinned.
import { connect } from "node:net";
import { createHmac } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require("playwright-core"); } catch { playwright = require("playwright"); }
const { chromium } = playwright;

const [origin, connectIp, spki, executable, stateFile, mode, arg] = process.argv.slice(2);
if (!origin || !connectIp || !spki || !executable || !stateFile || !["sign-in", "check"].includes(mode) || !arg) {
  throw new Error("usage: browser-session.mjs <origin> <ip> <spki> <chrome> <state-file> sign-in <credentials> | check <status>");
}
const site = new URL(origin).hostname;
const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok });
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail && !ok ? ` (${detail})` : ""}`);
};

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

// RFC 6238 (SHA-1, 30 s, 6 digits), as the authenticator app and identity-client.py compute it.
const base32 = (text) => {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const ch of text.replace(/=+$/, "").toUpperCase()) {
    const v = alphabet.indexOf(ch);
    if (v < 0) throw new Error("invalid base32");
    bits += v.toString(2).padStart(5, "0");
  }
  const out = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) out.push(parseInt(bits.slice(i, i + 8), 2));
  return Buffer.from(out);
};
const hotp = (key, counter) => {
  const msg = Buffer.alloc(8);
  msg.writeBigUInt64BE(BigInt(counter));
  const d = createHmac("sha1", key).update(msg).digest();
  const o = d[d.length - 1] & 0x0f;
  return String((d.readUInt32BE(o) & 0x7fffffff) % 1000000).padStart(6, "0");
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// A step no client has used: never at or below last_step, never ahead of the server's window.
const freshStep = async (last) => {
  for (;;) {
    const now = Math.floor(Date.now() / 1000 / 30);
    // Near the end of a step start from the current one: step now-1 would be outside the server's
    // window (now-1 to now+1) by the time the code arrives if the step changes meanwhile (seen in CI
    // run 51904788283, section 88 Y: 401 invalid-credentials; the same fix as identity-client.py).
    const low = (Date.now() % 30000) < 25000 ? now - 1 : now;
    const step = Math.max(low, (last ?? -1) + 1);
    if (step <= now + 1) return step;
    await sleep((30 - (Date.now() / 1000) % 30 + 0.2) * 1000);
  }
};

const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/proxy/i.test(k)));
const browser = await chromium.launch({
  env,
  executablePath: executable,
  chromiumSandbox: true,
  args: [`--host-resolver-rules=MAP ${site} ${connectIp}`, `--ignore-certificate-errors-spki-list=${spki}`],
});
console.log(`browser ${browser.version()} mode ${mode}`);
try {
  if (mode === "sign-in") {
    const creds = JSON.parse(readFileSync(arg, "utf8"));
    const step = await freshStep(creds.last_step);
    const code = hotp(base32(creds.secret), step);
    const context = await browser.newContext();
    context.on("requestfailed", (r) => console.log(`request failed: ${r.method()} ${new URL(r.url()).pathname} ${r.failure()?.errorText ?? "?"}`));
    const page = await context.newPage();
    const first = await page.goto(`${origin}/`);
    check("site document loads over HTTPS", first?.status() === 200);
    const got = await page.evaluate(async ({ username, password, code }) => {
      const json = async (r) => { try { return await r.json(); } catch { return {}; } };
      // createSession rotates the CSRF token with the session (views.py rotate_token): the
      // second factor needs a fresh token from getAuthCsrf, as a real client does.
      const fresh = async () => {
        const r = await fetch("/api/v1/auth/csrf", { credentials: "same-origin" });
        return [r.status, (await json(r)).csrf_token];
      };
      let [csrfStatus, token] = await fresh();
      const csrf = { status: csrfStatus };
      const post = (path, body) => fetch(path, {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": token }, body: JSON.stringify(body),
      });
      const pw = await post("/api/v1/session", { username, password });
      const pwBody = await json(pw);
      [, token] = await fresh();
      const sf = await post("/api/v1/session/second_factor", { totp_code: code });
      const sfBody = await json(sf);
      const session = await fetch("/api/v1/session", { credentials: "same-origin" });
      return {
        csrf: csrf.status, password: [pw.status, pwBody.next ?? pwBody.code ?? null],
        second: [sf.status, sfBody.next ?? sfBody.code ?? null], session: session.status,
        scriptCookies: document.cookie.split(";").map((c) => c.split("=")[0].trim()).filter(Boolean),
      };
    }, { username: creds.username, password: creds.password, code });
    writeFileSync(`${stateFile}.step`, `${step}\n`, { mode: 0o600 });
    console.log(`sign-in results ${JSON.stringify(got)}`);
    check("createSession with the password: 200 next second_factor", got.password[0] === 200 && got.password[1] === "second_factor", JSON.stringify(got.password));
    check("verifySessionSecondFactor: 200 next done", got.second[0] === 200 && got.second[1] === "done", JSON.stringify(got.second));
    check("getSession with the browser's new session: 200", got.session === 200, String(got.session));
    check("the session cookie is never visible to scripts", !got.scriptCookies.includes("__Host-aegis_session"));
    const state = await context.storageState({ path: stateFile });
    const names = state.cookies.map((c) => c.name).sort();
    console.log(`saved browser cookies: ${names.join(", ")}`);
    check("the browser holds the __Host- session cookie (Secure, HttpOnly, Path=/, no Domain attribute)",
      state.cookies.some((c) => c.name === "__Host-aegis_session" && c.secure && c.httpOnly && c.path === "/"));
    await context.close();
  } else {
    const want = Number(arg);
    const context = await browser.newContext({ storageState: stateFile });
    context.on("requestfailed", (r) => console.log(`request failed: ${r.method()} ${new URL(r.url()).pathname} ${r.failure()?.errorText ?? "?"}`));
    const page = await context.newPage();
    const first = await page.goto(`${origin}/`);
    check("site document loads over HTTPS", first?.status() === 200);
    const probe = () => page.evaluate(async () => {
      const r = await fetch("/api/v1/session", { credentials: "same-origin" });
      let code = null; try { code = (await r.json()).code ?? null; } catch { /* empty */ }
      return [r.status, code];
    });
    // One retry on a network-level failure only (seen once in CI run 51908928952, arm64, right
    // after a recovery: "Failed to fetch"); the answer itself is never retried or relaxed.
    const got = await probe().catch(async (e) => {
      console.log(`getSession attempt 1 failed at the network level (${String(e).split("\n")[0]}); retrying once`);
      await new Promise((r) => setTimeout(r, 2000));
      return probe();
    });
    console.log(`getSession with the saved browser session: ${JSON.stringify(got)}`);
    check(`getSession with the browser session saved earlier: ${want}`, got[0] === want, JSON.stringify(got));
    await context.close();
  }
} finally {
  await browser.close();
}
const failed = results.filter((r) => !r.ok);
console.log(`${results.length - failed.length}/${results.length} browser session checks passed`);
process.exit(failed.length ? 1 : 0);

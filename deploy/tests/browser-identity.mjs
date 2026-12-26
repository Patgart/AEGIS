// SPDX-License-Identifier: AGPL-3.0-only
// TEST ONLY (COORD-20261225-PO-004): same-origin behaviour of the identity operations in a real
// browser, against a disposable installation of the test-only release fidentity (section 88).
// Usage: node browser-identity.mjs <https-origin> <connect-ip[:port]> <server-spki-sha256-base64> <chrome-executable>
// PO-006 (DEC-074 D-6): with <connect-ip:port> the browser's own resolver sends connections for the
// origin's host to that address and port, so a default-port origin (https://aegis.test: Origin and
// Host without a port, exactly as on 443) can be served by a test listener on another port. Nothing
// on the wire is rewritten; the operator proxy forwards the browser's Host unchanged.
// Started by the suite under the same unprivileged account and isolation as browser-preview.mjs
// (F-035; checked again here). Chromium's sandbox stays on. TLS: the synthetic server key is
// pinned by its SPKI hash; without the pin the certificate is refused (checked first).
// No secret is used: the sign-in attempts name a synthetic unknown account.
// Checks:
//  - same-origin fetch from the served page: getAuthCsrf sets the csrftoken cookie, createSession
//    with X-CSRFToken from that answer reaches the credential check (401 invalid-credentials):
//    Chromium's own Origin and Sec-Fetch-Site: same-origin pass the ADR-014 conditions;
//  - the same POST without the token: 403 csrf-failed;
//  - a page of another origin (https://evil.test, served by the test itself) posting to the site
//    with credentials: the browser sends that Origin, the server answers 403, no CORS header allows
//    the read, and the SameSite=Lax cookies are not sent with the cross-site request;
//  - the __Host- session cookie name is accepted by the browser only as set by the server
//    (Secure, Path=/, no Domain): document.cookie never shows it (HttpOnly).
import { connect } from "node:net";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require("playwright-core"); } catch { playwright = require("playwright"); }
const { chromium } = playwright;

const [origin, connectIp, spki, executable] = process.argv.slice(2);
if (!origin || !connectIp || !spki || !executable) throw new Error("usage: browser-identity.mjs <origin> <ip> <spki> <chrome>");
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

const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/proxy/i.test(k)));
const launch = (pin) => chromium.launch({
  env,
  executablePath: executable,
  chromiumSandbox: true,
  args: [`--host-resolver-rules=MAP ${site} ${connectIp}`, ...(pin ? [`--ignore-certificate-errors-spki-list=${pin}`] : [])],
});
{
  const plain = await launch(null);
  const error = await (await plain.newPage()).goto(`${origin}/`).then(() => "loaded", (e) => String(e).split("\n")[0]);
  check("without the pin the browser refuses the synthetic certificate", /ERR_CERT_/.test(error), error);
  await plain.close();
}
const browser = await launch(spki);
console.log(`browser ${browser.version()}`);
try {
  const context = await browser.newContext();
  const page = await context.newPage();
  // Request headers as sent on the wire (Origin, Sec-Fetch-Site and Cookie are added by the
  // network stack, so allHeaders(), not headers()).
  const pending = [];
  page.on("request", (r) => {
    if (r.url().startsWith(`${origin}/api/v1/session`)) {
      pending.push(r.allHeaders().then((h) => ({
        method: r.method(), origin: h.origin, site: h["sec-fetch-site"],
        cookie: (h.cookie ?? "").split(";").map((c) => c.split("=")[0].trim()).filter(Boolean),
      })));
    }
  });
  const sent = async () => Promise.all(pending);
  const responses = [];
  page.on("response", (r) => { if (r.url().startsWith(`${origin}/api/v1/session`)) responses.push({ method: r.request().method(), status: r.status(), acao: r.headers()["access-control-allow-origin"] ?? null }); });
  const first = await page.goto(`${origin}/`);
  check("site document loads over HTTPS", first?.status() === 200);
  const same = await page.evaluate(async () => {
    const csrf = await fetch("/api/v1/auth/csrf", { credentials: "same-origin" });
    const token = (await csrf.json()).csrf_token;
    const body = JSON.stringify({ username: "nobody-browser-synthetic", password: "synthetic-wrong-password-0005" });
    const withToken = await fetch("/api/v1/session", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRFToken": token }, body });
    const without = await fetch("/api/v1/session", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body });
    return {
      csrfStatus: csrf.status,
      cookieNames: document.cookie.split(";").map((c) => c.split("=")[0].trim()).filter(Boolean),
      withToken: [withToken.status, (await withToken.json()).code],
      without: [without.status, (await without.json()).code],
    };
  });
  console.log(`same-origin results ${JSON.stringify(same)}`);
  check("getAuthCsrf from the page: 200 and the csrftoken cookie", same.csrfStatus === 200 && same.cookieNames.includes("csrftoken"));
  check("same-origin createSession with X-CSRFToken reaches the credential check (401 invalid-credentials)",
    same.withToken[0] === 401 && same.withToken[1] === "invalid-credentials", JSON.stringify(same.withToken));
  check("same-origin createSession without the token: 403 csrf-failed", same.without[0] === 403 && same.without[1] === "csrf-failed", JSON.stringify(same.without));
  const seen = await sent();
  check("browser sent its own Origin and Sec-Fetch-Site: same-origin, with the csrftoken cookie",
    // Only this test's two POSTs: a page that checks its own session first (the DEC-083 candidate
    // shell's GET /api/v1/session on load) is not part of this check.
    seen.filter((s) => s.method === "POST").length >= 2 && seen.filter((s) => s.method === "POST").slice(0, 2).every((s) => s.origin === origin && s.site === "same-origin" && s.cookie.includes("csrftoken")), JSON.stringify(seen));
  check("the session cookie is never visible to scripts", !same.cookieNames.includes("__Host-aegis_session"));

  // Another origin, served by the test itself (never reaches the network), posting cross-site.
  await page.route("https://evil.test/**", (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<!doctype html><title>other origin</title>" }));
  await page.goto("https://evil.test/");
  const before = (await sent()).length;
  const cross = await page.evaluate(async (target) => {
    try {
      const r = await fetch(`${target}/api/v1/session`, { method: "POST", credentials: "include", headers: { "Content-Type": "application/json", "X-CSRFToken": "synthetic" }, body: "{}" });
      return `readable ${r.status}`;
    } catch (e) { return `blocked ${e.name}`; }
  }, origin);
  const crossPost = (await sent()).slice(before).find(() => true);
  const crossResp = responses[responses.length - 1];
  console.log(`cross-origin: script result ${cross}, request ${JSON.stringify(crossPost)}, response ${JSON.stringify(crossResp)}`);
  check("cross-origin script cannot read the answer (no CORS)", cross.startsWith("blocked"), cross);
  check("cross-site POST is sent with Origin https://evil.test", crossPost?.method === "POST" && crossPost?.origin === "https://evil.test", JSON.stringify(crossPost));
  check("cross-site request carries no site cookie (SameSite=Lax)", Array.isArray(crossPost?.cookie) && crossPost.cookie.length === 0, JSON.stringify(crossPost));
  check("server refuses it: 403 and no Access-Control-Allow-Origin", crossResp?.method === "POST" && crossResp?.status === 403 && crossResp.acao === null, JSON.stringify(crossResp));
} finally {
  await browser.close();
}
const failed = results.filter((r) => !r.ok);
console.log(`${results.length - failed.length}/${results.length} browser identity checks passed`);
process.exit(failed.length ? 1 : 0);

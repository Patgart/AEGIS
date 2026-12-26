// SPDX-License-Identifier: AGPL-3.0-only
// WP-004 (DEC-085): the restricted same-origin transport and the identity route guard of the
// product shell (first reviewed as the DEC-083 candidate).
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { I18nextProvider } from "react-i18next";
import { describe, expect, it } from "vitest";

import { createI18n, DEFAULT_LANGUAGE, NAMESPACE } from "../i18n";
import { IdentityApi } from "./api";
import { Router } from "../navigation/router";
import { IdentityShell } from "./IdentityShell";
import en from "../i18n/locales/en.json";
import { IDENTITY_OPERATIONS, isPermitted, sameOriginTransport, TransportRefused } from "./transport";

type Reply = { status: number; body?: unknown };
type Sent = { input: string; init: RequestInit };

/** A scripted fetch behind the real transport: (method path) -> replies. */
function server(script: Record<string, Reply[]>) {
  const sent: Sent[] = [];
  const fetcher = (input: string, init: RequestInit) => {
    sent.push({ input, init });
    const queue = script[`${init.method ?? "GET"} ${input}`];
    const reply = queue?.length ? (queue.length > 1 ? queue.shift() : queue[0]) : undefined;
    if (!reply) return Promise.reject(new TypeError("network down"));
    return Promise.resolve(
      new Response(reply.body === undefined ? null : JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      }),
    );
  };
  return { api: new IdentityApi(sameOriginTransport(fetcher)), sent };
}

const SESSION = {
  principal: { id: "p1", display_name: "Admin Synthetic", kind: "user" },
  csrf_token: "csrf-2",
  expires_at: "2026-12-26T10:00:00Z",
};
const UNAUTH = { status: 401, body: { code: "unauthenticated", status: 401 } };

function i18n(lang = DEFAULT_LANGUAGE, extra = {}) {
  return createI18n(lang, extra);
}

function shell(api: IdentityApi, at: string, instance = i18n()) {
  window.history.replaceState(null, "", at);
  return render(
    <I18nextProvider i18n={instance}>
      <Router>
        <IdentityShell api={api} />
      </Router>
    </I18nextProvider>,
  );
}

describe("identity transport", () => {
  it("sends only the reviewed identity operations, same origin, without cache or redirects", async () => {
    const { sent } = server({ "GET /api/v1/session": [UNAUTH] });
    const transport = sameOriginTransport((input, init) => {
      sent.push({ input, init });
      return Promise.resolve(new Response(null, { status: 401 }));
    });
    await transport("/api/v1/session", { method: "get", headers: {} });
    expect(sent[0]?.init).toMatchObject({
      method: "GET",
      mode: "same-origin",
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
    });
    for (const [method, target] of [
      ["GET", "/api/v1/meta"],
      ["GET", "https://evil.example/api/v1/session"],
      ["GET", "//evil.example/api/v1/session"],
      ["POST", "/api/v1/auth/csrf"],
      ["PUT", "/api/v1/session"],
      ["GET", "/api/v1/session?x=1"],
      ["GET", "/api/v1/jobs"],
    ] as const) {
      await expect(transport(target, { method })).rejects.toBeInstanceOf(TransportRefused);
    }
    expect(sent).toHaveLength(1);
  });

  it("covers exactly the operations the identity client calls", () => {
    const source = readFileSync(path.resolve("src/identity/api.ts"), "utf8");
    const called = [...source.matchAll(/request<?[^(]*\(\s*"([A-Z]+)",\s*"([^"]+)"/g)].map((m) => `${m[1] ?? ""} ${m[2] ?? ""}`);
    expect(new Set(called)).toEqual(new Set(IDENTITY_OPERATIONS.map(([m, p]) => `${m} ${p}`)));
    expect(isPermitted("GET", "/api/v1/session")).toBe(true);
  });

  it("is the only network code of the shell and identity stores nothing in the browser", () => {
    // Shipped sources only (no tests, no test harness). The appearance preference (WP-003) is the
    // shell's only use of Web Storage; identity keeps no credential or state in the browser.
    const files = readdirSync(path.resolve("src"), { recursive: true, encoding: "utf8" }).filter(
      (n) => /\.tsx?$/.test(n) && !/\.test\.|(^|\/)test\/|harness\//.test(n),
    );
    expect(files.length).toBeGreaterThan(20);
    for (const name of files) {
      const text = readFileSync(path.resolve("src", name), "utf8");
      expect(text, name).not.toMatch(/indexedDB|serviceWorker|document\.cookie|XMLHttpRequest|WebSocket|EventSource/);
      if (!name.startsWith("appearance")) expect(text, name).not.toMatch(/localStorage|sessionStorage/);
      if (name !== path.join("identity", "transport.ts")) expect(text, name).not.toMatch(/\bfetch\(/);
    }
    // The entry uses exactly this transport.
    expect(readFileSync(path.resolve("src/main.tsx"), "utf8")).toMatch(/sameOriginTransport\(\)/);
  });
});

describe("identity route guard", () => {
  it("leads a signed-out browser to setup while setup is open, otherwise to sign-in", async () => {
    const open = server({ "GET /api/v1/session": [UNAUTH], "GET /api/v1/setup": [{ status: 200, body: { state: "open" } }] });
    shell(open.api, "/findings");
    expect(await screen.findByRole("heading", { name: "Set up AEGIS" })).toBeTruthy();
    expect(window.location.pathname).toBe("/setup");
    // The title is set by an effect after the heading renders, so wait for it (F-155).
    await waitFor(() => { expect(document.title).toBe("Set up AEGIS · AEGIS"); });
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("never shows setup once it is closed, and never shows the shell without a session", async () => {
    const closed = server({ "GET /api/v1/session": [UNAUTH], "GET /api/v1/setup": [{ status: 404, body: { code: "setup-unavailable" } }] });
    shell(closed.api, "/setup");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    expect(window.location.pathname).toBe("/sign-in");
    expect(screen.queryByText("Overview")).toBeNull();
  });

  it("shows the shell with the session bar when signed in and signs out on request", async () => {
    const { api, sent } = server({
      "GET /api/v1/session": [{ status: 200, body: SESSION }, UNAUTH],
      "DELETE /api/v1/session": [{ status: 204 }],
      "GET /api/v1/setup": [{ status: 404, body: { code: "setup-unavailable" } }],
    });
    shell(api, "/sign-in");
    expect(await screen.findByText("Signed in as Admin Synthetic")).toBeTruthy();
    expect(window.location.pathname).toBe("/");
    expect(screen.getByRole("region", { name: "Your session" })).toBeTruthy();
    expect(screen.getByRole("navigation")).toBeTruthy();
    // The session bar sits in the shell's header: the skip link stays the first focus stop.
    const focusable = [...document.querySelectorAll<HTMLElement>("a[href], button, input")];
    expect(focusable[0]?.textContent).toBe("Skip to main content");
    expect(screen.getByRole("banner").contains(screen.getByRole("region", { name: "Your session" }))).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    const del = sent.find((s) => s.init.method === "DELETE");
    expect((del?.init.headers as Record<string, string>)["X-CSRFToken"]).toBe("csrf-2");
  });

  it("names an unavailable session check and retries on request", async () => {
    const { api } = server({ "GET /api/v1/session": [{ status: 503, body: { code: "identity-unavailable" } }, { status: 200, body: SESSION }] });
    shell(api, "/");
    expect((await screen.findByRole("alert")).textContent).toContain("cannot check your session");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => { expect(screen.getByText("Signed in as Admin Synthetic")).toBeTruthy(); });
  });

  it("is translation-ready: every session text comes from the resources", async () => {
    const pseudo = Object.fromEntries(
      Object.entries(en.session).map(([k, v]) => [k, `[!! ${v} !!]`]),
    );
    const instance = i18n("xx", { xx: { [NAMESPACE]: { session: pseudo } } });
    const { api } = server({ "GET /api/v1/session": [{ status: 200, body: SESSION }] });
    shell(api, "/", instance);
    expect(await screen.findByText("[!! Signed in as Admin Synthetic !!]")).toBeTruthy();
    expect(screen.getByRole("button", { name: "[!! Sign out !!]" })).toBeTruthy();
  });
});

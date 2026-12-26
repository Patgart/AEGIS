// SPDX-License-Identifier: AGPL-3.0-only
// Isolated setup and sign-in UI (PO-013 item 4) against the revision 6 draft, with a fake server.
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { I18nextProvider } from "react-i18next";
import { describe, expect, it } from "vitest";

import { createI18n } from "../i18n";
import en from "../i18n/locales/en.json";
import { SECTIONS } from "../navigation/routes";
import { renderApp } from "../test/renderApp";
import { ApiError, IdentityApi, type Transport } from "./api";
import { SetupView } from "./SetupView";
import { SignInView } from "./SignInView";

type Reply = { status: number; body?: unknown; headers?: Record<string, string> };
type Call = { method: string; path: string; headers: Record<string, string>; body: unknown };

/** A scripted server: each (method, path) answers from a queue; every request is recorded. */
function fakeServer(script: Record<string, Reply[]>) {
  const calls: Call[] = [];
  const transport: Transport = (p, init) => {
    const method = init.method ?? "GET";
    calls.push({
      method,
      path: p,
      headers: (init.headers ?? {}) as Record<string, string>,
      body: typeof init.body === "string" ? (JSON.parse(init.body) as unknown) : undefined,
    });
    const queue = script[`${method} ${p}`];
    const reply = queue?.length ? (queue.length > 1 ? queue.shift() : queue[0]) : undefined;
    if (!reply) return Promise.reject(new TypeError("network down"));
    return Promise.resolve(
      new Response(reply.body === undefined ? null : JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/problem+json", ...reply.headers },
      }),
    );
  };
  return { api: new IdentityApi(transport), calls };
}

const problem = (status: number, code: string, extra: object = {}) => ({
  status,
  body: { type: `urn:aegis:problem:${code}`, title: "SERVER-TEXT", detail: "SERVER-DETAIL", status, code, ...extra },
});
const CSRF = { "GET /api/v1/auth/csrf": [{ status: 200, body: { csrf_token: "csrf-1" } }] };
const SESSION = {
  principal: { id: "p1", display_name: "Admin", kind: "user" },
  csrf_token: "csrf-2",
  expires_at: "2026-12-26T10:00:00Z",
};

function wrap(node: ReactNode) {
  return render(<I18nextProvider i18n={createI18n()}>{node}</I18nextProvider>);
}

describe("identity API client", () => {
  it("sends the CSRF token, fetches a new one after the rotating password step, adopts the session's", async () => {
    const { api, calls } = fakeServer({
      "GET /api/v1/auth/csrf": [
        { status: 200, body: { csrf_token: "csrf-1" } },
        { status: 200, body: { csrf_token: "csrf-1b" } },
      ],
      "POST /api/v1/session": [{ status: 200, body: { next: "second_factor", expires_at: "x" } }],
      "POST /api/v1/session/second_factor": [{ status: 200, body: { next: "done", session: SESSION } }],
      "DELETE /api/v1/session": [{ status: 204 }],
    });
    await api.createSession("admin", "pw");
    await api.secondFactor({ totp_code: "123456" });
    await api.signOut();
    expect(calls.map((c) => `${c.method} ${c.path} ${c.headers["X-CSRFToken"] ?? "-"}`)).toEqual([
      "GET /api/v1/auth/csrf -",
      "POST /api/v1/session csrf-1",
      "GET /api/v1/auth/csrf -",
      "POST /api/v1/session/second_factor csrf-1b",
      "DELETE /api/v1/session csrf-2",
    ]);
  });

  it("fetches a new CSRF token after a recovery-code step and after re-enrolment (both rotate it)", async () => {
    const { api, calls } = fakeServer({
      "GET /api/v1/auth/csrf": [
        { status: 200, body: { csrf_token: "csrf-1" } },
        { status: 200, body: { csrf_token: "csrf-1b" } },
        { status: 200, body: { csrf_token: "csrf-r" } },
        { status: 200, body: { csrf_token: "csrf-a" } },
      ],
      "POST /api/v1/session": [{ status: 200, body: { next: "second_factor", expires_at: "x" } }],
      "POST /api/v1/session/second_factor": [{ status: 200, body: { next: "enrol_totp" } }],
      "POST /api/v1/session/totp": [{ status: 200, body: { secret: "S", uri: "otpauth://totp/x" } }],
      "POST /api/v1/session/totp/confirm": [{ status: 200, body: { recovery_codes: ["c"] } }],
      "DELETE /api/v1/session": [{ status: 204 }],
    });
    await api.createSession("admin", "pw");
    await api.secondFactor({ recovery_code: "r" });
    await api.startTotpEnrolment();
    await api.confirmTotpEnrolment("123456");
    await api.signOut();
    expect(calls.map((c) => `${c.method} ${c.path} ${c.headers["X-CSRFToken"] ?? "-"}`)).toEqual([
      "GET /api/v1/auth/csrf -",
      "POST /api/v1/session csrf-1",
      "GET /api/v1/auth/csrf -",
      "POST /api/v1/session/second_factor csrf-1b",
      "GET /api/v1/auth/csrf -",
      "POST /api/v1/session/totp csrf-r",
      "POST /api/v1/session/totp/confirm csrf-r",
      "GET /api/v1/auth/csrf -",
      "DELETE /api/v1/session csrf-a",
    ]);
  });

  it("reads the stable code, field codes and Retry-After, never the free text", async () => {
    const { api } = fakeServer({
      ...CSRF,
      "POST /api/v1/session": [{ ...problem(429, "too-many-attempts"), headers: { "Retry-After": "120" } }],
      "POST /api/v1/setup/complete": [
        problem(400, "validation-error", { errors: [{ pointer: "#/password", code: "password-too-common", detail: "x" }] }),
      ],
    });
    const limited = await api.createSession("a", "b").catch((e: unknown) => e);
    expect(limited).toMatchObject({ status: 429, code: "too-many-attempts", retryAfter: 120 });
    const invalid = await api
      .completeSetup({ username: "a", display_name: "A", password: "p", totp_code: "1" })
      .catch((e: unknown) => e);
    expect(invalid).toBeInstanceOf(ApiError);
    expect((invalid as ApiError).fields).toEqual({ password: ["password-too-common"] });
    expect((invalid as ApiError).message).not.toContain("SERVER");
  });

  it("treats a non-problem body as an unknown code", async () => {
    const { api } = fakeServer({ "GET /api/v1/session": [{ status: 502, body: "<html>" }] });
    await expect(api.currentSession()).rejects.toMatchObject({ status: 502, code: "unknown" });
  });
});

describe("sign-in view", () => {
  async function toSecondFactor(extra: Record<string, Reply[]>) {
    const server = fakeServer({
      ...CSRF,
      "POST /api/v1/session": [{ status: 200, body: { next: "second_factor", expires_at: "x" } }],
      ...extra,
    });
    let signedIn: unknown = "never";
    wrap(<SignInView api={server.api} onSignedIn={(s) => (signedIn = s)} />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Username"), "admin");
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await screen.findByLabelText("Authentication code");
    return { ...server, user, signedIn: () => signedIn };
  }

  it("completes password and TOTP and reports the session", async () => {
    const s = await toSecondFactor({
      "POST /api/v1/session/second_factor": [{ status: 200, body: { next: "done", session: SESSION } }],
    });
    // The password is not kept in the page after the first step.
    expect(screen.queryByDisplayValue("correct horse battery")).toBeNull();
    await s.user.type(screen.getByLabelText("Authentication code"), "123456");
    await s.user.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => { expect(s.signedIn()).toEqual(SESSION); });
    expect(s.calls.at(-1)?.body).toEqual({ totp_code: "123456" });
  });

  it("uses a recovery code and then requires TOTP re-enrolment", async () => {
    const s = await toSecondFactor({
      "POST /api/v1/session/second_factor": [{ status: 200, body: { next: "enrol_totp", session: SESSION } }],
      "POST /api/v1/session/totp": [{ status: 200, body: { secret: "JBSWY3DPEHPK3PXP", uri: "otpauth://totp/x" } }],
      "POST /api/v1/session/totp/confirm": [{ status: 200, body: { recovery_codes: ["aaaa-bbbb-cccc-dddd"] } }],
    });
    await s.user.click(screen.getByRole("button", { name: "Use a recovery code instead" }));
    await s.user.type(screen.getByLabelText("Recovery code"), "aaaa-bbbb-cccc-0000");
    await s.user.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByRole("heading", { name: "Set up a new authenticator" });
    expect(s.signedIn()).toBe("never");
    await s.user.click(screen.getByRole("button", { name: "Create a new authenticator secret" }));
    expect(await screen.findByText("JBSW Y3DP EHPK 3PXP")).toBeTruthy();
    await s.user.type(screen.getByLabelText("Code from your authenticator app"), "654321");
    await s.user.click(screen.getByRole("button", { name: "Confirm authenticator" }));
    const proceed = await screen.findByRole("button", { name: "Continue" });
    expect((proceed as HTMLButtonElement).disabled).toBe(true);
    await s.user.click(screen.getByLabelText("I have stored the recovery codes"));
    await s.user.click(proceed);
    expect(s.signedIn()).toBeNull();
  });

  it("returns to the password step when the second-factor context is refused", async () => {
    await toSecondFactor({ "POST /api/v1/session/second_factor": [problem(401, "invalid-credentials")] });
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Authentication code"), "000000");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("The sign-in details are not correct, or the sign-in step expired. Start again.");
    expect(document.activeElement).toBe(alert);
    expect(screen.getByLabelText("Password")).toBeTruthy();
  });

  it.each([
    [problem(403, "source-not-allowed"), "Sign-in is not allowed from this network address."],
    [problem(403, "csrf-failed"), "The page is out of date. Reload it and try again."],
    [problem(503, "identity-unavailable"), "Sign-in is not available right now. Ask the administrator to check the installation."],
    [{ ...problem(429, "too-many-attempts"), headers: { "Retry-After": "61" } }, "Too many attempts. Try again in about 2 minutes."],
    [problem(500, "server-error"), "The request could not be completed. Try again."],
  ])("shows safe text for a refused password step (%#)", async (reply, text) => {
    const { api } = fakeServer({ ...CSRF, "POST /api/v1/session": [reply] });
    wrap(<SignInView api={api} onSignedIn={() => undefined} />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Username"), "admin");
    await user.type(screen.getByLabelText("Password"), "x");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(text);
    expect(document.body.textContent).not.toMatch(/SERVER/);
  });

  it("says when AEGIS cannot be reached", async () => {
    const { api } = fakeServer({});
    wrap(<SignInView api={api} onSignedIn={() => undefined} />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Username"), "admin");
    await user.type(screen.getByLabelText("Password"), "x");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect((await screen.findByRole("alert")).textContent).toBe("AEGIS could not be reached. Check the connection and try again.");
  });
});

describe("setup view", () => {
  const CONTEXT = { context_expires_at: "2026-12-26T00:10:00Z", totp: { secret: "ABCDEFGH", uri: "otpauth://totp/a" } };
  const OPEN = { "GET /api/v1/setup": [{ status: 200, body: { state: "open" } }] };

  async function toAccount(extra: Record<string, Reply[]>, now = () => Date.parse("2026-12-26T00:05:00Z")) {
    const server = fakeServer({
      ...CSRF,
      ...OPEN,
      "POST /api/v1/setup/token": [{ status: 200, body: CONTEXT }],
      ...extra,
    });
    wrap(<SetupView api={server.api} now={now} />);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Setup token"), "token-0123456789abcdef");
    await user.click(screen.getByRole("button", { name: "Verify token" }));
    await screen.findByLabelText("Username");
    await user.type(screen.getByLabelText("Username"), "admin");
    await user.type(screen.getByLabelText("Display name"), "Admin");
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.type(screen.getByLabelText("Code from your authenticator app"), "123456");
    await user.click(screen.getByRole("button", { name: "Create administrator" }));
    return { ...server, user };
  }

  it("says when setup is already complete", async () => {
    const { api } = fakeServer({ "GET /api/v1/setup": [problem(404, "setup-unavailable")] });
    wrap(<SetupView api={api} />);
    expect(await screen.findByText("Setup is already complete. Sign in with an existing account.")).toBeTruthy();
    expect(screen.queryByLabelText("Setup token")).toBeNull();
  });

  it("creates the administrator and shows the recovery codes once", async () => {
    const s = await toAccount({
      "POST /api/v1/setup/complete": [{ status: 201, body: { session: SESSION, recovery_codes: ["c1-aaaa", "c2-bbbb"] } }],
    });
    expect(await screen.findByText("c1-aaaa")).toBeTruthy();
    expect(s.calls.at(-1)?.body).toEqual({
      username: "admin",
      display_name: "Admin",
      password: "correct horse battery",
      totp_code: "123456",
    });
    await s.user.click(screen.getByLabelText("I have stored the recovery codes"));
    await s.user.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByRole("status").textContent).toBe("Setup is complete. You are signed in.");
    expect(screen.queryByText("c1-aaaa")).toBeNull();
  });

  it("marks invalid fields with their translated codes", async () => {
    await toAccount({
      "POST /api/v1/setup/complete": [
        problem(400, "validation-error", {
          errors: [
            { pointer: "#/password", code: "password-too-common", detail: "x" },
            { pointer: "#/totp_code", code: "totp-code-invalid", detail: "x" },
          ],
        }),
      ],
    });
    await screen.findByText("The password is too common.");
    const password = screen.getByLabelText("Password");
    expect(password.getAttribute("aria-invalid")).toBe("true");
    const described = (password.getAttribute("aria-describedby") ?? "").split(" ");
    expect(described.map((id) => document.getElementById(id)?.textContent)).toEqual([
      "At least 12 characters. Avoid common passwords and your username.",
      "The password is too common.",
    ]);
    expect(screen.getByLabelText("Username").getAttribute("aria-invalid")).toBeNull();
    expect(screen.getByText("The code is not correct. Wait for a new code and try again.")).toBeTruthy();
  });

  it("asks for the token again once the setup context has expired, without submitting", async () => {
    const s = await toAccount({}, () => Date.parse("2026-12-26T00:10:00Z"));
    expect((await screen.findByRole("alert")).textContent).toBe("This setup step has expired. Enter the setup token again.");
    expect(screen.getByLabelText("Setup token")).toBeTruthy();
    expect(s.calls.some((c) => c.path === "/api/v1/setup/complete")).toBe(false);
  });

  const valueOf = (label: string) => screen.getByLabelText<HTMLInputElement>(label).value;

  it("returns to the token step on 409 and starts the next context without the old secrets (F-102)", async () => {
    const s = await toAccount({
      "POST /api/v1/setup/complete": [
        problem(409, "setup-unavailable"),
        { status: 201, body: { session: SESSION, recovery_codes: ["c1-aaaa"] } },
      ],
      "POST /api/v1/setup/token": [
        { status: 200, body: CONTEXT },
        { status: 200, body: { ...CONTEXT, totp: { secret: "NEWSECRET", uri: "otpauth://totp/b" } } },
      ],
    });
    expect((await screen.findByRole("alert")).textContent).toMatch(/^Setup is not available/);
    expect(valueOf("Setup token")).toBe("");
    expect(screen.queryByText(/ABCD EFGH/)).toBeNull();
    await s.user.type(screen.getByLabelText("Setup token"), "token-fedcba9876543210");
    await s.user.click(screen.getByRole("button", { name: "Verify token" }));
    await screen.findByText("NEWS ECRE T");
    expect(valueOf("Password")).toBe("");
    expect(valueOf("Code from your authenticator app")).toBe("");
    expect(valueOf("Username")).toBe("admin");
    await s.user.type(screen.getByLabelText("Password"), "another long password");
    await s.user.type(screen.getByLabelText("Code from your authenticator app"), "654321");
    await s.user.click(screen.getByRole("button", { name: "Create administrator" }));
    await screen.findByText("c1-aaaa");
    expect(s.calls.at(-1)?.body).toEqual({
      username: "admin",
      display_name: "Admin",
      password: "another long password",
      totp_code: "654321",
    });
  });

  it("closes on 404 during completion and keeps no form values", async () => {
    await toAccount({ "POST /api/v1/setup/complete": [problem(404, "setup-unavailable")] });
    expect(await screen.findByText("Setup is already complete. Sign in with an existing account.")).toBeTruthy();
    expect(document.querySelectorAll("input").length).toBe(0);
    expect(document.body.textContent).not.toMatch(/ABCD/);
  });

  it("asks for a new token after local expiry with password and code cleared (F-102)", async () => {
    const s = await toAccount(
      { "POST /api/v1/setup/token": [{ status: 200, body: CONTEXT }] },
      () => Date.parse("2026-12-26T00:10:00Z"),
    );
    await screen.findByRole("alert");
    await s.user.type(screen.getByLabelText("Setup token"), "token-0123456789abcdef");
    await s.user.click(screen.getByRole("button", { name: "Verify token" }));
    await screen.findByLabelText("Password");
    expect(valueOf("Password")).toBe("");
    expect(valueOf("Code from your authenticator app")).toBe("");
  });
});

describe("identity routes live only in the identity shell (DEC-085)", () => {
  it("adds no navigation section, and only the entry imports the identity UI", () => {
    for (const section of SECTIONS) expect(section.path).not.toMatch(/setup|sign|session|auth/);
    const src = path.resolve("src");
    const product = readdirSync(src, { recursive: true, encoding: "utf8" })
      .filter((f) => /\.tsx?$/.test(f) && !f.startsWith("identity") && !/\.test\.tsx?$/.test(f))
      .filter((f) => readFileSync(path.join(src, f), "utf8").includes("identity/"));
    // src/main.tsx renders IdentityShell (shell.test.tsx: its route guard); no section does.
    expect(product).toEqual(["main.tsx"]);
  });

  // The signed-in application (App) itself has no identity page: /setup and /sign-in are
  // the IdentityShell's, shown only while signed out.
  it.each(["/setup", "/sign-in", "/login"])("App alone shows the not-found page at %s", (route) => {
    renderApp(route);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Page not found");
  });
});

describe("translation readiness", () => {
  type Tree = { [key: string]: string | Tree };
  const pseudo = (tree: Tree): Tree =>
    Object.fromEntries(
      Object.entries(tree).map(([k, v]) => [
        k,
        typeof v === "string" ? `⟦${v.replace(/[aeiou]/g, (c) => c.toUpperCase())}⟧` : pseudo(v),
      ]),
    );

  function leaks(): string[] {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const out: string[] = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const text = node.textContent?.trim() ?? "";
      if (text && !node.parentElement?.closest('[translate="no"]') && !/^⟦[\s\S]*⟧$/.test(text)) out.push(text);
    }
    return out;
  }

  it("renders the setup account step and the sign-in second factor with no untranslated text", async () => {
    const i18n = createI18n("en-XA", { "en-XA": { translation: pseudo(en) } });
    const setup = fakeServer({
      ...CSRF,
      "GET /api/v1/setup": [{ status: 200, body: { state: "open" } }],
      "POST /api/v1/setup/token": [
        { status: 200, body: { context_expires_at: "2026-12-26T00:10:00Z", totp: { secret: "ABCD", uri: "otpauth://x" } } },
      ],
    });
    const view = render(
      <I18nextProvider i18n={i18n}>
        <SetupView api={setup.api} now={() => 0} />
      </I18nextProvider>,
    );
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox"), "token-0123456789abcdef");
    await user.click(screen.getByRole("button"));
    await screen.findByText(/ABCD/);
    expect(leaks(), "setup").toEqual([]);
    view.unmount();
    const signIn = fakeServer({ ...CSRF, "POST /api/v1/session": [problem(403, "source-not-allowed")] });
    render(
      <I18nextProvider i18n={i18n}>
        <SignInView api={signIn.api} onSignedIn={() => undefined} />
      </I18nextProvider>,
    );
    await user.type(screen.getAllByRole("textbox")[0] as HTMLElement, "admin");
    await user.type(document.querySelector('input[name="password"]') as HTMLElement, "x");
    await user.click(screen.getByRole("button"));
    await screen.findByRole("alert");
    expect(leaks()).toEqual([]);
  });
});

// SPDX-License-Identifier: AGPL-3.0-only
// Client for the identity operations of the revision 6 draft (WP-004, ADR-034, DEC-079 item 7):
// docs/architecture/wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml. ISOLATED: no
// product route uses it; revision 5 stays the public contract until the PO locks revision 6.
// The shell makes no network requests (WP-003 design, lint rule no-restricted-globals): this
// client has no default transport and is given one only by tests. Wiring a real transport is the
// production step that waits for the PO (PO-013 item 4).
// Unsafe requests send the CSRF token of getAuthCsrf (or of the current session) in X-CSRFToken;
// verifySetupToken, createSession, a recovery-code secondFactor and confirmTotpEnrolment rotate it
// without returning the new one, so the next unsafe request fetches it again,
// with same-origin credentials. Error bodies are RFC 9457 problems; only the stable `code`, the
// field codes and Retry-After are used, never the server's free text.

export type Principal = { id: string; display_name: string; kind: string };
export type Session = { principal: Principal; csrf_token: string; expires_at: string };
export type TotpEnrolment = { secret: string; uri: string };
export type SetupContext = { context_expires_at: string; totp: TotpEnrolment };
export type SignInStep = { next: string; expires_at?: string; session?: Session };
export type SessionWithRecoveryCodes = { session: Session; recovery_codes: string[] };

/** A refused request: HTTP status, the problem's stable code and, for 400, the field codes. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly fields: Record<string, string[]> = {},
    readonly retryAfter: number | null = null,
  ) {
    super(`${String(status)} ${code}`);
    this.name = "ApiError";
  }
}

/** The transport: same signature as the browser's fetch, injected by the caller. */
export type Transport = (input: string, init: RequestInit) => Promise<Response>;

async function problemOf(response: Response): Promise<ApiError> {
  let code = "unknown";
  const fields: Record<string, string[]> = {};
  try {
    const body = (await response.json()) as { code?: unknown; errors?: unknown };
    if (typeof body.code === "string" && /^[a-z][a-z0-9-]*$/.test(body.code)) code = body.code;
    if (Array.isArray(body.errors)) {
      for (const item of body.errors as { pointer?: unknown; code?: unknown }[]) {
        if (typeof item.pointer !== "string" || typeof item.code !== "string") continue;
        const field = item.pointer.replace(/^#\//, "");
        (fields[field] ??= []).push(item.code);
      }
    }
  } catch {
    // Not a problem document (e.g. a proxy page): the status alone decides.
  }
  const header = response.headers.get("Retry-After");
  const retry = header !== null && /^\d+$/.test(header) ? Number(header) : null;
  return new ApiError(response.status, code, fields, retry);
}

export class IdentityApi {
  private csrf: string | null = null;

  constructor(private readonly transport: Transport) {}

  private async request<T>(method: string, path: string, body?: unknown, expect: number[] = [200]): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (method !== "GET" && method !== "HEAD") {
      headers["Content-Type"] = "application/json";
      headers["X-CSRFToken"] = await this.csrfToken();
    }
    const response = await this.transport(path, {
      method,
      credentials: "same-origin",
      headers,
      body: body === undefined ? null : JSON.stringify(body),
    });
    if (!expect.includes(response.status)) throw await problemOf(response);
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  /** getAuthCsrf once per page (or after a session rotated it). */
  async csrfToken(): Promise<string> {
    if (this.csrf === null) {
      const got = await this.request<{ csrf_token: string }>("GET", "/api/v1/auth/csrf");
      this.csrf = got.csrf_token;
    }
    return this.csrf;
  }

  /** A pre-auth step rotated the session and its CSRF token: fetch a new one before the next. */
  private rotated(): void {
    this.csrf = null;
  }

  private adopt(session: Session | undefined): void {
    if (session) this.csrf = session.csrf_token; // a signed-in session rotates the token
  }

  /** getSetupState: true while setup is open, false once it is completed (404 setup-unavailable). */
  async setupOpen(): Promise<boolean> {
    try {
      await this.request<{ state: string }>("GET", "/api/v1/setup");
      return true;
    } catch (error) {
      if (error instanceof ApiError && error.status === 404 && error.code === "setup-unavailable") return false;
      throw error;
    }
  }

  async verifySetupToken(token: string): Promise<SetupContext> {
    const context = await this.request<SetupContext>("POST", "/api/v1/setup/token", { token });
    this.rotated();
    return context;
  }

  async completeSetup(form: {
    username: string;
    display_name: string;
    password: string;
    totp_code: string;
  }): Promise<SessionWithRecoveryCodes> {
    const done = await this.request<SessionWithRecoveryCodes>("POST", "/api/v1/setup/complete", form, [201]);
    this.adopt(done.session);
    return done;
  }

  async createSession(username: string, password: string): Promise<SignInStep> {
    const step = await this.request<SignInStep>("POST", "/api/v1/session", { username, password });
    this.rotated();
    return step;
  }

  async secondFactor(body: { totp_code: string } | { recovery_code: string }): Promise<SignInStep> {
    const step = await this.request<SignInStep>("POST", "/api/v1/session/second_factor", body);
    // Both outcomes start a session and rotate the token: `done` returns it; `enrol_totp` (a
    // recovery code, restricted session) returns none, so fetch it again (found by the real-browser
    // harness, DEC-082 item 4).
    if (step.session) this.adopt(step.session);
    else this.rotated();
    return step;
  }

  startTotpEnrolment(): Promise<TotpEnrolment> {
    return this.request("POST", "/api/v1/session/totp");
  }

  async confirmTotpEnrolment(totp_code: string): Promise<{ recovery_codes: string[] }> {
    const done = await this.request<{ recovery_codes: string[] }>("POST", "/api/v1/session/totp/confirm", { totp_code });
    this.rotated(); // the session is rotated (a restricted one becomes authenticated) with its token
    return done;
  }

  async currentSession(): Promise<Session | null> {
    try {
      const session = await this.request<Session>("GET", "/api/v1/session");
      this.adopt(session);
      return session;
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return null;
      throw error;
    }
  }

  async signOut(): Promise<void> {
    await this.request("DELETE", "/api/v1/session", undefined, [204]);
    this.csrf = null;
  }
}

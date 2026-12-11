import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { errorMessage, getSession, signIn, signOut } from "../services/api/phase1";
import type { HttpFailure, Session, Tenant } from "../services/api/phase1";
import { TenantWorkspace } from "../features/administration/TenantWorkspace";
import "./administration.css";

type Theme = "light" | "dark";
const themeKey = "aegis.theme";

function readTheme(): Theme | null {
  try {
    const stored = localStorage.getItem(themeKey);
    return stored === "light" || stored === "dark" ? stored : null;
  } catch {
    return null;
  }
}

type Refresh = { tenant: Tenant; failure?: HttpFailure };

type View =
  | { kind: "loading" }
  | { kind: "signed-out"; notice?: string }
  | { kind: "load-error"; error: string; refresh?: Refresh }
  | { kind: "signing-out" }
  | { kind: "sign-out-error"; csrf: string; error: string }
  | {
    kind: "signed-in"; session: Session; tenantId: string; scope: AbortController;
    revalidated: boolean; notice?: string;
  };

function signedIn(session: Session, preferred?: string, revalidated = false, notice?: string): View {
  return {
    kind: "signed-in", session, scope: new AbortController(), revalidated, notice,
    tenantId: session.tenants.some((tenant) => tenant.id === preferred) ? preferred ?? "" : "",
  };
}

const sessionEnded = "Your session ended. Sign in again to continue.";
const sessionRefreshed = "Your session was refreshed. Try the action again.";

async function loadView(signal: AbortSignal, refresh?: Refresh): Promise<View> {
  const result = await getSession(signal);
  if (!result.ok) {
    if (result.kind === "http" && result.status === 401) {
      return { kind: "signed-out", notice: refresh ? sessionEnded : undefined };
    }
    return { kind: "load-error", error: errorMessage(result), refresh };
  }
  if (!refresh) return signedIn(result.data);

  const { tenant, failure } = refresh;
  const current = result.data.tenants.find((entry) => entry.id === tenant.id);
  if (!current) return signedIn(result.data, undefined, false, "You no longer have access to the selected tenant.");
  const changed = current.capabilities.length !== tenant.capabilities.length ||
    tenant.capabilities.some((capability) => !current.capabilities.includes(capability));
  const notice = changed ? "Your permissions for this tenant changed."
    : failure?.code === "csrf_failed" ? sessionRefreshed
    : failure ? errorMessage(failure) : undefined;
  return signedIn(result.data, tenant.id, Boolean(failure), notice);
}

export function App() {
  const [theme, setTheme] = useState(readTheme);
  const [view, setView] = useState<View>({ kind: "loading" });
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    void loadView(controller.signal).then((next) => {
      if (!controller.signal.aborted) setView(next);
    });
    return () => controller.abort();
  }, []);

  function changeTheme(value: string) {
    const next = value === "light" || value === "dark" ? value : null;
    setTheme(next);
    try {
      if (next) localStorage.setItem(themeKey, next);
      else localStorage.removeItem(themeKey);
    } catch {
      // The preference still works for the current page when storage is unavailable.
    }
  }

  function acceptSession(session: Session) {
    setView(signedIn(session));
    headingRef.current?.focus();
  }

  function selectTenant(id: string) {
    if (view.kind !== "signed-in" || id === view.tenantId) return;
    view.scope.abort();
    setView(signedIn(view.session, id));
  }

  const reloadSession = useCallback(async (refresh?: Refresh) => {
    if (view.kind === "signed-in") view.scope.abort();
    setView({ kind: "loading" });
    setView(await loadView(new AbortController().signal, refresh));
    headingRef.current?.focus();
  }, [view]);

  const handleAccessFailure = useCallback((failure: HttpFailure, initial: boolean) => {
    if (view.kind !== "signed-in" || view.scope.signal.aborted) return;
    if (failure.status === 401) {
      view.scope.abort();
      setView({ kind: "signed-out", notice: sessionEnded });
      headingRef.current?.focus();
      return;
    }
    // Let a repeated failure during the remounted list load render as a section error.
    // A user-triggered request can still revalidate access again.
    if (view.revalidated && initial) return;
    const tenant = view.session.tenants.find((entry) => entry.id === view.tenantId);
    if (tenant) void reloadSession({ tenant, failure });
  }, [reloadSession, view]);

  async function endSession(csrf: string) {
    if (view.kind === "signed-in") view.scope.abort();
    setView({ kind: "signing-out" });
    const result = await signOut(csrf);
    if (result.ok || (result.kind === "http" && result.status === 401)) {
      setView({ kind: "signed-out", notice: "You signed out." });
    } else if (result.kind === "http" && result.code === "csrf_failed") {
      const current = await getSession();
      if (current.ok) {
        setView({ kind: "sign-out-error", csrf: current.data.csrf, error: "Your session was refreshed. Retry sign-out." });
      } else if (current.kind === "http" && current.status === 401) {
        setView({ kind: "signed-out", notice: "You signed out." });
      } else {
        setView({ kind: "sign-out-error", csrf, error: errorMessage(current) });
      }
    } else {
      setView({ kind: "sign-out-error", csrf, error: errorMessage(result) });
    }
    headingRef.current?.focus();
  }

  const activeTenant = view.kind === "signed-in"
    ? view.session.tenants.find((tenant) => tenant.id === view.tenantId)
    : undefined;

  return (
    <div className="app" data-theme={theme ?? "system"}>
      <a className="skip-link" href="#main">Skip to main content</a>
      <header className="site-header">
        <div className="header-inner">
          <div className="brand">
            <span className="brand-symbol" aria-hidden="true">A</span>
            <span>AEGIS</span>
          </div>
          <div className="appearance">
            <label htmlFor="theme">Theme</label>
            <select id="theme" value={theme ?? "system"} onChange={(event) => changeTheme(event.target.value)}>
              <option value="system">System</option>
              <option value="light">Light</option>
              <option value="dark">Dark</option>
            </select>
          </div>
        </div>
      </header>
      <main className="workspace" id="main" tabIndex={-1}>
        <section className="intro" aria-labelledby="workspace-title">
          <h1 id="workspace-title" ref={headingRef} tabIndex={-1}>Security workspace</h1>
          {view.kind === "signed-out" && <p>Sign in to manage your tenants and verify domain ownership.</p>}
        </section>
        {view.kind === "loading" && <p role="status">Loading session…</p>}
        {view.kind === "signing-out" && <p role="status">Signing out…</p>}
        {view.kind === "load-error" && (
          <section className="status-panel" aria-labelledby="session-status-title">
            <h2 id="session-status-title">Session unavailable</h2>
            <p role="alert">{view.error}</p>
            <button type="button" onClick={() => void reloadSession(view.refresh)}>Retry session</button>
          </section>
        )}
        {view.kind === "sign-out-error" && (
          <section className="status-panel" aria-labelledby="logout-title">
            <h2 id="logout-title">Sign-out could not be confirmed</h2>
            <p role="alert">{view.error}</p>
            <button type="button" onClick={() => void endSession(view.csrf)}>Retry sign-out</button>
          </section>
        )}
        {view.kind === "signed-out" && (
          <SignIn notice={view.notice} onSuccess={acceptSession} />
        )}
        {view.kind === "signed-in" && (
          <>
            {view.notice && <p role="status">{view.notice}</p>}
            <section className="tenant-bar" aria-label="Active session">
              <div className="field">
                <label htmlFor="tenant">Tenant</label>
                <select id="tenant" value={view.tenantId} disabled={!view.session.tenants.length} onChange={(event) => selectTenant(event.target.value)}>
                  <option value="">Select a tenant</option>
                  {view.session.tenants.map((tenant) => <option value={tenant.id} key={tenant.id}>{tenant.name}</option>)}
                </select>
              </div>
              <div className="session-controls">
                <span>{view.session.account.login}</span>
                <button type="button" onClick={() => void endSession(view.session.csrf)}>Sign out</button>
              </div>
            </section>
            {activeTenant ? (
              <TenantWorkspace
                key={activeTenant.id}
                tenant={activeTenant}
                session={view.session}
                signal={view.scope.signal}
                onAccessFailure={handleAccessFailure}
                onOwnMembershipChanged={() => void reloadSession({ tenant: activeTenant })}
              />
            ) : <p role="status">{view.session.tenants.length ? "Select a tenant to view its domains and members." : "Your account has no tenant memberships."}</p>}
          </>
        )}
      </main>
      <footer className="site-footer">
        <div className="footer-inner">Authentication, Email Governance and Intelligence System</div>
      </footer>
    </div>
  );
}

function SignIn({ notice, onSuccess }: { notice?: string; onSuccess: (session: Session) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    setError("");
    setBusy(true);
    const result = await signIn(String(data.get("login") ?? ""), String(data.get("password") ?? ""));
    if (result.ok) {
      onSuccess(result.data);
      return;
    }
    const password = form.elements.namedItem("password");
    if (password instanceof HTMLInputElement) {
      password.value = "";
      password.focus();
    }
    setError(result.kind === "http" && result.status === 401 ? "Check your login and password." : errorMessage(result));
    setBusy(false);
  }

  return (
    <section className="status-panel sign-in" aria-labelledby="sign-in-title">
      <h2 id="sign-in-title">Sign in</h2>
      {notice && <p role="status">{notice}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      <form onSubmit={submit} aria-busy={busy}>
        <div className="field">
          <label htmlFor="login">Login</label>
          <input id="login" name="login" autoComplete="username" required maxLength={254} readOnly={busy} />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input id="password" name="password" type="password" autoComplete="current-password" required maxLength={1024} readOnly={busy} />
        </div>
        <button type="submit" className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </section>
  );
}

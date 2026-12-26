// SPDX-License-Identifier: AGPL-3.0-only
// TEST ONLY (DEC-082 item 4): the frame of the non-shipped identity UI harness (see main.tsx).
// Harness text is test scaffolding, not product UI, and stays untranslated.
import { useState } from "react";

import { ApiError, type IdentityApi, type Session } from "../api";
import { SetupView } from "../SetupView";
import { SignInView } from "../SignInView";

type View = "setup" | "sign-in" | "session";

function initialView(): View {
  const hash = window.location.hash.replace(/^#/, "");
  return hash === "setup" || hash === "sign-in" ? hash : "session";
}

function SessionPanel({ api }: { api: IdentityApi }) {
  const [state, setState] = useState<string>("unknown");
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    try {
      await action();
    } catch (caught) {
      setState(caught instanceof ApiError ? `error ${String(caught.status)} ${caught.code}` : "error network");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-labelledby="harness-session-heading">
      <h1 id="harness-session-heading">Session (harness)</h1>
      <p role="status" data-harness="session-state">
        {state}
      </p>
      <button
        type="button"
        disabled={busy}
        onClick={() =>
          void run(async () => {
            const session: Session | null = await api.currentSession();
            setState(session ? `signed in: ${session.principal.display_name}` : "signed out");
          })
        }
      >
        Check session
      </button>
      <button
        type="button"
        disabled={busy}
        onClick={() =>
          void run(async () => {
            await api.signOut();
            setState("signed out by request");
          })
        }
      >
        Sign out
      </button>
    </section>
  );
}

export function Harness({ api }: { api: IdentityApi }) {
  const [view, setView] = useState<View>(initialView);
  return (
    <main id="main">
      <p data-harness="banner">TEST HARNESS: not part of the product build, test installations only.</p>
      <nav aria-label="Harness views">
        <button type="button" aria-pressed={view === "setup"} onClick={() => { setView("setup"); }}>
          Harness: setup
        </button>
        <button type="button" aria-pressed={view === "sign-in"} onClick={() => { setView("sign-in"); }}>
          Harness: sign in
        </button>
        <button type="button" aria-pressed={view === "session"} onClick={() => { setView("session"); }}>
          Harness: session
        </button>
      </nav>
      {view === "setup" && <SetupView api={api} />}
      {view === "sign-in" && (
        <SignInView
          api={api}
          onSignedIn={() => {
            setView("session");
          }}
        />
      )}
      {view === "session" && <SessionPanel api={api} />}
    </main>
  );
}


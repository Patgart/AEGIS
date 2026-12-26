// SPDX-License-Identifier: AGPL-3.0-only
// DEC-083 (WP-004 isolated full-build candidate): the application shell behind the identity
// routes. Signed out, only /setup (while setup is open) and /sign-in are shown; every other path
// leads there. Signed in, the unchanged shell (App) is shown with the session bar. The server
// decides everything (session, setup state); the client keeps no credential of its own.
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { App } from "../App";
import { ApiError, type IdentityApi, type Session } from "../identity/api";
import { SetupView } from "../identity/SetupView";
import { SignInView } from "../identity/SignInView";
import { useRouter } from "../navigation/routerContext";

export const SETUP_PATH = "/setup";
export const SIGN_IN_PATH = "/sign-in";

type State =
  | { kind: "checking" }
  | { kind: "unavailable" }
  | { kind: "signed-out"; setupOpen: boolean }
  | { kind: "signed-in"; session: Session };

/** What the server says about this browser: a session, or whether setup is open. */
async function checkSession(api: IdentityApi): Promise<State> {
  try {
    const session = await api.currentSession();
    if (session) return { kind: "signed-in", session };
    return { kind: "signed-out", setupOpen: await api.setupOpen() };
  } catch (caught) {
    // A source-policy refusal (403) leads to the sign-in page, which shows the refusal itself;
    // anything else is shown as unavailable. The shell is never shown without a session.
    return caught instanceof ApiError && caught.status === 403
      ? { kind: "signed-out", setupOpen: false }
      : { kind: "unavailable" };
  }
}

export function CandidateShell({ api }: { api: IdentityApi }) {
  const { t } = useTranslation();
  const { path, navigate } = useRouter();
  const [state, setState] = useState<State>({ kind: "checking" });

  const refresh = useCallback(() => {
    void checkSession(api).then(setState);
  }, [api]);

  useEffect(() => {
    let live = true;
    void checkSession(api).then((next) => {
      if (live) setState(next);
    });
    return () => {
      live = false;
    };
  }, [api]);

  // Route guard: the identity pages only while signed out, the shell only while signed in.
  useEffect(() => {
    if (state.kind === "signed-in" && (path === SETUP_PATH || path === SIGN_IN_PATH)) navigate("/");
    if (state.kind === "signed-out") {
      if (path === SETUP_PATH && !state.setupOpen) navigate(SIGN_IN_PATH);
      else if (path !== SETUP_PATH && path !== SIGN_IN_PATH) navigate(state.setupOpen ? SETUP_PATH : SIGN_IN_PATH);
    }
  }, [state, path, navigate]);

  const signedOutPage = state.kind === "signed-out" && path === SETUP_PATH ? "setup" : "signIn";
  useEffect(() => {
    if (state.kind === "signed-out") {
      document.title = t("app.documentTitle", { page: t(`identity.${signedOutPage}.heading`) });
    }
  }, [state, signedOutPage, t]);

  if (state.kind === "checking") {
    return (
      <main id="main" className="identity-page">
        <p role="status">{t("candidate.checking")}</p>
      </main>
    );
  }
  if (state.kind === "unavailable") {
    return (
      <main id="main" className="identity-page">
        <p role="alert">{t("candidate.unavailable")}</p>
        <button type="button" onClick={refresh}>
          {t("candidate.retry")}
        </button>
      </main>
    );
  }
  if (state.kind === "signed-out") {
    return (
      <main id="main" className="identity-page">
        {signedOutPage === "setup" ? (
          <SetupView
            api={api}
            doneAction={
              <button type="button" onClick={refresh}>
                {t("candidate.continue")}
              </button>
            }
          />
        ) : (
          <SignInView api={api} onSignedIn={refresh} />
        )}
      </main>
    );
  }
  return (
    <>
      <div role="region" aria-label={t("candidate.sessionLabel")} className="session-bar">
        <span data-session="principal">{t("candidate.signedInAs", { name: state.session.principal.display_name })}</span>
        <button
          type="button"
          onClick={() =>
            void api.signOut().then(refresh, refresh)
          }
        >
          {t("candidate.signOut")}
        </button>
      </div>
      <App />
    </>
  );
}

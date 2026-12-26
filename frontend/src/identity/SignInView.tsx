// SPDX-License-Identifier: AGPL-3.0-only
// Isolated sign-in (WP-004, ADR-034 D3 to D6, DEC-079 item 7): password, then a TOTP code or a
// recovery code; a recovery code restricts the session to TOTP re-enrolment (`next: enrol_totp`).
// Not routed in the product: revision 5 stays public until the PO locks revision 6.
import { useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, type IdentityApi, type Session } from "./api";
import { EnrolTotp } from "./EnrolTotp";
import { Field } from "./Field";
import { ProblemMessage } from "./ProblemMessage";

type Step = "password" | "second_factor" | "enrol_totp";

export function SignInView({ api, onSignedIn }: { api: IdentityApi; onSignedIn: (session: Session | null) => void }) {
  const { t } = useTranslation();
  const [step, setStep] = useState<Step>("password");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [code, setCode] = useState("");

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (caught) {
      setError(caught);
      // An expired or used-up password-verified context answers invalid-credentials like any
      // other failure; start again from the password so the user is never stuck.
      if (step === "second_factor" && caught instanceof ApiError && caught.status === 401) {
        setStep("password");
        setCode("");
      }
    } finally {
      setBusy(false);
    }
  }

  function onPassword(event: SyntheticEvent) {
    event.preventDefault();
    void run(async () => {
      const next = await api.createSession(username.trim(), password);
      setPassword("");
      if (next.next === "second_factor") setStep("second_factor");
      else throw new ApiError(0, "unexpected-step");
    });
  }

  function onSecondFactor(event: SyntheticEvent) {
    event.preventDefault();
    void run(async () => {
      const body = useRecovery ? { recovery_code: code.trim() } : { totp_code: code.trim() };
      const next = await api.secondFactor(body);
      setCode("");
      if (next.next === "done") onSignedIn(next.session ?? null);
      else if (next.next === "enrol_totp") setStep("enrol_totp");
      else throw new ApiError(0, "unexpected-step");
    });
  }

  if (step === "enrol_totp") {
    return (
      <section className="card" aria-labelledby="signin-heading">
        <h1 id="signin-heading">{t("identity.signIn.reenrolHeading")}</h1>
        <p>{t("identity.signIn.reenrolIntro")}</p>
        <EnrolTotp api={api} onDone={() => { onSignedIn(null); }} />
      </section>
    );
  }

  return (
    <section className="card" aria-labelledby="signin-heading">
      <h1 id="signin-heading">{t("identity.signIn.heading")}</h1>
      <ProblemMessage error={error} />
      {step === "password" ? (
        <form onSubmit={onPassword} aria-busy={busy}>
          <Field
            label={t("identity.signIn.username")}
              name="username"
              autoComplete="username"
              required
              maxLength={64}
              value={username}
              onChange={(e) => { setUsername(e.target.value); }}
          />
          <Field
            label={t("identity.signIn.password")}
              name="password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={256}
              value={password}
              onChange={(e) => { setPassword(e.target.value); }}
          />
          <button type="submit" disabled={busy}>
            {t("identity.signIn.continue")}
          </button>
        </form>
      ) : (
        <form onSubmit={onSecondFactor} aria-busy={busy}>
          <p>{useRecovery ? t("identity.signIn.recoveryHelp") : t("identity.signIn.totpHelp")}</p>
          <Field
            label={useRecovery ? t("identity.signIn.recoveryCode") : t("identity.signIn.totpCode")}
              name="code"
              required
              autoComplete="one-time-code"
              inputMode={useRecovery ? "text" : "numeric"}
              pattern={useRecovery ? undefined : "[0-9]{6}"}
              minLength={useRecovery ? 16 : 6}
              maxLength={useRecovery ? 32 : 6}
              value={code}
              onChange={(e) => { setCode(e.target.value); }}
          />
          <button type="submit" disabled={busy}>
            {t("identity.signIn.signIn")}
          </button>
          <button
            type="button"
           
            onClick={() => {
              setUseRecovery(!useRecovery);
              setCode("");
            }}
          >
            {useRecovery ? t("identity.signIn.useTotp") : t("identity.signIn.useRecovery")}
          </button>
        </form>
      )}
    </section>
  );
}

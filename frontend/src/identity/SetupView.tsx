// SPDX-License-Identifier: AGPL-3.0-only
// Isolated first-administrator setup (WP-004, ADR-034 D1/D2/D4, DEC-079 item 7): the one-time
// setup token from `aegisctl identity setup-token`, then TOTP enrolment and the account form in
// one completeSetup call; the recovery codes are shown once. The token context expires at
// context_expires_at; after that the form asks for a new token instead of submitting.
// Not routed in the product: revision 5 stays public until the PO locks revision 6.
import { type ReactNode, useEffect, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, type IdentityApi, type SetupContext } from "./api";
import { Field } from "./Field";
import { ProblemMessage } from "./ProblemMessage";
import { fieldCodes } from "./problems";
import { RecoveryCodes } from "./RecoveryCodes";
import { TotpSecret } from "./TotpSecret";

const EMPTY = { username: "", display_name: "", password: "", totp_code: "" };

type Phase = "checking" | "closed" | "token" | "account" | "codes" | "done";

export function SetupView({
  api,
  now = () => Date.now(),
  doneAction = null,
}: {
  api: IdentityApi;
  now?: () => number;
  /** Shown after setup is complete (the candidate shell's way on; DEC-083). */
  doneAction?: ReactNode;
}) {
  const { t } = useTranslation();
  const [phase, setPhase] = useState<Phase>("checking");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [token, setToken] = useState("");
  const [context, setContext] = useState<SetupContext | null>(null);
  const [form, setForm] = useState(EMPTY);
  const [codes, setCodes] = useState<string[]>([]);

  useEffect(() => {
    let live = true;
    api.setupOpen().then(
      (open) => {
        if (live) setPhase(open ? "token" : "closed");
      },
      (caught: unknown) => {
        if (!live) return;
        setError(caught);
        setPhase("token");
      },
    );
    return () => {
      live = false;
    };
  }, [api]);

  /** Leaving the setup context (refusal, replacement, closure, expiry): drop the TOTP secret with the
   * context and the password and code typed for it, so a later token never reuses them (F-102). */
  function leaveContext(closed: boolean) {
    setContext(null);
    setToken("");
    setForm((f) => (closed ? EMPTY : { ...f, password: "", totp_code: "" }));
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (caught) {
      setError(caught);
      if (caught instanceof ApiError && caught.code === "setup-unavailable") {
        // Completed elsewhere, token replaced, or the context lapsed: never retry silently.
        leaveContext(caught.status === 404);
        setPhase(caught.status === 404 ? "closed" : "token");
      }
    } finally {
      setBusy(false);
    }
  }

  function expired(): boolean {
    return context !== null && now() >= Date.parse(context.context_expires_at);
  }

  function onToken(event: SyntheticEvent) {
    event.preventDefault();
    void run(async () => {
      const got = await api.verifySetupToken(token.trim());
      setToken("");
      setContext(got);
      setPhase("account");
    });
  }

  function onAccount(event: SyntheticEvent) {
    event.preventDefault();
    if (expired()) {
      leaveContext(false);
      setError(new ApiError(0, "setup-context-expired"));
      setPhase("token");
      return;
    }
    void run(async () => {
      const done = await api.completeSetup({ ...form, username: form.username.trim() });
      leaveContext(true);
      setCodes(done.recovery_codes);
      setPhase("codes");
    });
  }

  const field = (name: keyof typeof form) => ({
    name,
    value: form[name],
    errors: fieldCodes(error, name),
    onChange: (e: { target: { value: string } }) => { setForm((f) => ({ ...f, [name]: e.target.value })); },
  });
  const expiredError = error instanceof ApiError && error.code === "setup-context-expired";

  return (
    <section className="card" aria-labelledby="setup-heading" aria-busy={phase === "checking"}>
      <h1 id="setup-heading">{t("identity.setup.heading")}</h1>
      {expiredError ? (
        <p role="alert" className="warning">
          {t("identity.setup.expired")}
        </p>
      ) : (
        <ProblemMessage error={error} />
      )}
      {phase === "checking" && <p>{t("identity.setup.checking")}</p>}
      {phase === "closed" && <p>{t("identity.setup.closed")}</p>}
      {phase === "token" && (
        <form onSubmit={onToken} aria-busy={busy}>
          <p>{t("identity.setup.tokenHelp")}</p>
          <Field
            label={t("identity.setup.token")}
            name="token"
            required
            autoComplete="off"
            spellCheck={false}
            minLength={16}
            maxLength={128}
            value={token}
            onChange={(e) => { setToken(e.target.value); }}
          />
          <button type="submit" disabled={busy}>
            {t("identity.setup.verifyToken")}
          </button>
        </form>
      )}
      {phase === "account" && context && (
        <form onSubmit={onAccount} aria-busy={busy}>
          <p>
            {t("identity.setup.contextExpires")}{" "}
            <time dateTime={context.context_expires_at} translate="no">
              {new Date(context.context_expires_at).toLocaleTimeString()}
            </time>
          </p>
          <Field label={t("identity.setup.username")} required autoComplete="username" maxLength={64} {...field("username")} />
          <Field label={t("identity.setup.displayName")} required autoComplete="name" maxLength={150} {...field("display_name")} />
          <Field
            label={t("identity.setup.password")}
            help={t("identity.setup.passwordHelp")}
            type="password"
            required
            autoComplete="new-password"
            minLength={12}
            maxLength={256}
            {...field("password")}
          />
          <TotpSecret totp={context.totp} />
          <Field
            label={t("identity.setup.totpCode")}
            required
            autoComplete="one-time-code"
            inputMode="numeric"
            pattern="[0-9]{6}"
            maxLength={6}
            {...field("totp_code")}
          />
          <button type="submit" disabled={busy}>
            {t("identity.setup.complete")}
          </button>
        </form>
      )}
      {phase === "codes" && (
        <RecoveryCodes
          codes={codes}
          onAcknowledged={() => {
            setCodes([]); // shown once: not kept after acknowledgement (F-102)
            setPhase("done");
          }}
        />
      )}
      {phase === "done" && (
        <>
          <p role="status">{t("identity.setup.done")}</p>
          {doneAction}
        </>
      )}
    </section>
  );
}

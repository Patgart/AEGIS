// SPDX-License-Identifier: AGPL-3.0-only
// TOTP (re-)enrolment after a recovery code (ADR-034 D4/D9): a new secret, confirmed by one code,
// replaces the device and the recovery codes; the new codes are shown once.
import { useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import type { IdentityApi, TotpEnrolment } from "./api";
import { Field } from "./Field";
import { ProblemMessage } from "./ProblemMessage";
import { fieldCodes } from "./problems";
import { RecoveryCodes } from "./RecoveryCodes";
import { TotpSecret } from "./TotpSecret";

export function EnrolTotp({ api, onDone }: { api: IdentityApi; onDone: () => void }) {
  const { t } = useTranslation();
  const [secret, setSecret] = useState<TotpEnrolment | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  if (codes) {
    return (
      <RecoveryCodes
        codes={codes}
        onAcknowledged={() => {
          // shown once: drop the codes and the enrolment secret before leaving (F-102)
          setCodes(null);
          setSecret(null);
          onDone();
        }}
      />
    );
  }
  if (!secret) {
    return (
      <>
        <ProblemMessage error={error} />
        <button type="button" disabled={busy} onClick={() => void run(async () => { setSecret(await api.startTotpEnrolment()); })}>
          {t("identity.enrol.start")}
        </button>
      </>
    );
  }
  const invalid = fieldCodes(error, "totp_code");
  function onConfirm(event: SyntheticEvent) {
    event.preventDefault();
    void run(async () => {
      const got = await api.confirmTotpEnrolment(code.trim());
      setCode("");
      setCodes(got.recovery_codes);
    });
  }
  return (
    <form onSubmit={onConfirm} aria-busy={busy}>
      <ProblemMessage error={error} />
      <TotpSecret totp={secret} />
      <Field
        label={t("identity.enrol.code")}
        name="totp_code"
        required
        autoComplete="one-time-code"
        inputMode="numeric"
        pattern="[0-9]{6}"
        maxLength={6}
        value={code}
        errors={invalid}
        onChange={(e) => { setCode(e.target.value); }}
      />
      <button type="submit" disabled={busy}>
        {t("identity.enrol.confirm")}
      </button>
    </form>
  );
}

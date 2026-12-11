import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { errorMessage } from "../../services/api/phase1";
import type { Challenge, Domain, Failure, TenantApi } from "../../services/api/phase1";
import { useApiPage } from "./useApiPage";

type Props = {
  api: TenantApi;
  canManage: boolean;
  signal: AbortSignal;
};

const outcomeMessage = {
  verified: "Domain ownership verified.",
  already_verified: "Domain ownership was already verified.",
  pending: "No TXT record was found. Check again after your DNS change propagates.",
  mismatch: "The TXT record does not match the current value.",
  expired: "The TXT record challenge expired. Generate a new record before checking again.",
};
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function Domains({ api, canManage, signal }: Props) {
  const page = useApiPage(api.listDomains, signal);
  const [selectedId, setSelectedId] = useState("");
  const [busy, setBusy] = useState(false);
  const [challenge, setChallenge] = useState<Challenge>();
  const [message, setMessage] = useState<{ error: boolean; text: string }>();
  const detailsTitle = useRef<HTMLHeadingElement>(null);
  const selected = page.items?.find((item) => item.id === selectedId);

  useEffect(() => {
    if (selectedId) detailsTitle.current?.focus();
  }, [selectedId]);

  function selectDomain(domain: Domain) {
    if (domain.id === selectedId) return;
    setChallenge(undefined);
    setMessage(undefined);
    setSelectedId(domain.id);
  }

  function failed(result: Failure) {
    setMessage({ error: true, text: errorMessage(result) });
  }

  async function addDomain(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || page.loading) return;
    const form = event.currentTarget;
    const name = String(new FormData(form).get("domain") ?? "");
    setMessage(undefined);
    if (!name.trim()) {
      setMessage({ error: true, text: "Enter a domain name." });
      return;
    }
    setBusy(true);
    const result = await api.createDomain(name);
    if (signal.aborted) return;
    setBusy(false);
    if (!result.ok) {
      failed(result);
      return;
    }
    page.put(result.data);
    selectDomain(result.data);
    form.reset();
    setMessage({ error: false, text: "Domain added. Generate a TXT record to prove ownership." });
  }

  async function issueRecord(domain: Domain) {
    if (busy || page.loading) return;
    setBusy(true);
    setMessage(undefined);
    setChallenge(undefined);
    const result = await api.issueChallenge(domain.id);
    if (signal.aborted) return;
    setBusy(false);
    if (!result.ok) {
      failed(result);
      return;
    }
    if (result.data.domainId !== domain.id) {
      setMessage({ error: true, text: "The service returned a record for a different domain. Try again." });
      return;
    }
    page.put({ ...domain, challengeExpiresAt: result.data.expiresAt });
    setChallenge(result.data);
    setMessage({ error: false, text: "TXT record ready. Publish it in your DNS, then check verification." });
  }

  async function verify(domain: Domain) {
    if (busy || page.loading) return;
    setBusy(true);
    setMessage(undefined);
    const result = await api.verifyDomain(domain.id);
    if (signal.aborted) return;
    setBusy(false);
    if (!result.ok) {
      if (result.kind === "http" && result.code === "no_active_challenge") setChallenge(undefined);
      failed(result);
      return;
    }
    const { outcome, domain: updated } = result.data;
    if (updated.id !== domain.id) {
      setMessage({ error: true, text: "The service returned verification for a different domain. Try again." });
      return;
    }
    page.put(updated);
    if (updated.status === "verified" || outcome === "expired") setChallenge(undefined);
    setMessage({ error: false, text: outcomeMessage[outcome] });
  }

  return (
    <section className="admin-panel" aria-labelledby="domains-title">
      <h2 id="domains-title">Domains</h2>
      {canManage && (
        <form className="domain-form" onSubmit={addDomain}>
          <div className="field">
            <label htmlFor="domain-name">Domain name</label>
            <input id="domain-name" name="domain" type="text" required maxLength={300} placeholder="example.com"
              autoCapitalize="none" spellCheck={false} readOnly={busy} />
          </div>
          <button type="submit" className="primary" disabled={busy || page.loading}>Add domain</button>
        </form>
      )}
      {page.loading && <p role="status">Loading domains…</p>}
      {page.error && <p role="alert" className="form-error">{page.error}</p>}
      {message && <p role={message.error ? "alert" : "status"} className={message.error ? "form-error" : "notice"}>{message.text}</p>}
      {page.items?.length === 0 && !page.loading && <p>No domains registered in this tenant.</p>}
      {page.items && page.items.length > 0 && (
        <ul className="record-list">
          {[...page.items].sort((a, b) => a.name < b.name ? -1 : a.name > b.name ? 1 : 0).map((domain) => (
            <li className="record-row" key={domain.id}>
              <div>
                <strong>{domain.displayName}</strong>
                {domain.name !== domain.displayName && <span className="record-note">{domain.name}</span>}
              </div>
              <span className={`domain-status ${domain.status}`}>{domain.status === "verified" ? "Verified" : "Pending verification"}</span>
              {canManage && domain.status === "pending" && (
                <button type="button" disabled={busy || page.loading}
                  aria-label={`Verify ${domain.displayName}`} aria-pressed={selectedId === domain.id}
                  onClick={() => selectDomain(domain)}>Verify ownership</button>
              )}
            </li>
          ))}
        </ul>
      )}
      {page.error && <button type="button" disabled={busy || page.loading} onClick={() => {
        setChallenge(undefined);
        setSelectedId("");
        setMessage(undefined);
        void page.fetchPage();
      }}>Reload domains</button>}
      {page.cursor && <button type="button" disabled={busy || page.loading}
        onClick={() => void page.fetchPage(page.cursor ?? undefined)}>Load more domains</button>}
      {canManage && selected && (
        <section className="verification" aria-labelledby="verification-title">
          <h3 id="verification-title" tabIndex={-1} ref={detailsTitle}>{selected.displayName}</h3>
          {selected.status === "verified" ? <p>Domain ownership verified.</p> : (
            <>
              {challenge ? <ChallengeRecord challenge={challenge} /> : (
                <p>{selected.challengeExpiresAt
                  ? "Use the TXT record you saved, or generate a new record to replace it."
                  : "Generate a TXT record and publish it with your DNS provider."}</p>
              )}
              {busy && <p role="status">Working on domain verification…</p>}
              <div className="button-row">
                <button type="button" aria-disabled={busy || page.loading} onClick={() => void issueRecord(selected)}>
                  {selected.challengeExpiresAt ? "Replace TXT record" : "Generate TXT record"}
                </button>
                <button type="button" className="primary" disabled={!selected.challengeExpiresAt}
                  aria-disabled={busy || page.loading || !selected.challengeExpiresAt}
                  onClick={() => void verify(selected)}>Check TXT record</button>
              </div>
            </>
          )}
        </section>
      )}
    </section>
  );
}

function ChallengeRecord({ challenge }: { challenge: Challenge }) {
  const [copyStatus, setCopyStatus] = useState("");
  const expires = new Date(challenge.expiresAt);

  async function copyValue() {
    try {
      await navigator.clipboard.writeText(challenge.value);
      setCopyStatus("TXT record value copied.");
    } catch {
      setCopyStatus("Select the record value to copy it manually.");
    }
  }

  return (
    <>
      <dl className="dns-record">
        <dt>Record name</dt><dd><code>{challenge.name}</code></dd>
        <dt>Record type</dt><dd><code>{challenge.type}</code></dd>
        <dt>Record value</dt><dd><code>{challenge.value}</code></dd>
        <dt>Expires</dt><dd><time dateTime={challenge.expiresAt}>
          {Number.isNaN(expires.getTime()) ? challenge.expiresAt : dateFormat.format(expires)}
        </time></dd>
      </dl>
      <div className="button-row dns-copy">
        <button type="button" onClick={() => void copyValue()}>Copy TXT value</button>
        {copyStatus && <span role="status">{copyStatus}</span>}
      </div>
    </>
  );
}

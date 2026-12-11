import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { errorMessage } from "../../services/api/phase1";
import type { AnalyticsQuery, Domain, Failure, TenantApi } from "../../services/api/phase1";
import { formatCount, share } from "../../services/api/reports";
import type { AnalyticsSummary, EvidenceRecord, SourceSummary } from "../../services/api/reports";

type Props = { api: TenantApi; signal: AbortSignal };

const MAX_DAYS = 366;
const DAY_MS = 86_400_000;
const MAX_DOMAIN_PAGES = 20;

const dayFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" });

function isoDay(time: number) {
  return new Date(time).toISOString().slice(0, 10);
}

function dayNumber(value: string) {
  return Date.parse(`${value}T00:00:00Z`) / DAY_MS;
}

function describe(failure: Failure) {
  if (failure.kind === "http" && failure.status === 404) {
    return "Analytics are unavailable for this domain. It may no longer be verified, or analytics are not enabled on this deployment.";
  }
  if (failure.kind === "http" && failure.status === 422) return "Check the date range and try again.";
  return errorMessage(failure);
}

type Loaded<T> = { items: T[]; cursor: string | null };
type Results =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "error"; text: string }
  | { kind: "ready"; query: AnalyticsQuery; domain: string; summary: AnalyticsSummary; sources: Loaded<SourceSummary> };

export function Analytics({ api, signal }: Props) {
  const [domains, setDomains] = useState<Domain[] | null>(null);
  const [domainError, setDomainError] = useState("");
  const [formError, setFormError] = useState("");
  const [results, setResults] = useState<Results>({ kind: "idle" });
  const [moreBusy, setMoreBusy] = useState(false);
  const [moreError, setMoreError] = useState("");
  const [selected, setSelected] = useState<string>();
  const request = useRef(0);
  const resultsTitle = useRef<HTMLHeadingElement>(null);
  const today = Date.now();

  useEffect(() => {
    let ignore = false;
    void (async () => {
      const found: Domain[] = [];
      let cursor: string | undefined;
      for (let i = 0; i < MAX_DOMAIN_PAGES; i++) {
        const result = await api.listDomains(cursor);
        if (ignore || signal.aborted) return;
        if (!result.ok) {
          setDomainError(errorMessage(result));
          return;
        }
        found.push(...result.data.items.filter((domain) => domain.status === "verified"));
        if (!result.data.cursor) break;
        cursor = result.data.cursor;
      }
      setDomains(found.sort((a, b) => a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    })();
    return () => { ignore = true; };
  }, [api, signal]);

  async function show(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const query = { domain_id: String(data.get("domain") ?? ""), from: String(data.get("from") ?? ""), to: String(data.get("to") ?? "") };
    setFormError("");
    if (!query.domain_id) return setFormError("Choose a verified domain.");
    if (!query.from || !query.to || Number.isNaN(dayNumber(query.from)) || Number.isNaN(dayNumber(query.to))) {
      return setFormError("Enter a start and end date.");
    }
    if (dayNumber(query.to) < dayNumber(query.from)) return setFormError("The end date must not be before the start date.");
    if (dayNumber(query.to) - dayNumber(query.from) + 1 > MAX_DAYS) return setFormError(`Choose at most ${MAX_DAYS} days.`);
    const id = ++request.current;
    setSelected(undefined);
    // A source page still loading for the previous query must not keep this one busy
    // (PO-031): its response is dropped on the revision check below.
    setMoreBusy(false);
    setMoreError("");
    setResults({ kind: "loading" });
    const [summary, sources] = await Promise.all([api.analyticsSummary(query), api.analyticsSources(query)]);
    if (signal.aborted || id !== request.current) return;
    if (!summary.ok || !sources.ok) {
      setResults({ kind: "error", text: describe(!summary.ok ? summary : sources as Failure) });
    } else {
      const domain = domains?.find((entry) => entry.id === query.domain_id)?.displayName ?? "";
      setResults({ kind: "ready", query, domain, summary: summary.data, sources: sources.data });
    }
    resultsTitle.current?.focus();
  }

  async function moreSources() {
    if (results.kind !== "ready" || !results.sources.cursor || moreBusy) return;
    const id = request.current;
    setMoreBusy(true);
    setMoreError("");
    const next = await api.analyticsSources(results.query, results.sources.cursor);
    if (signal.aborted || id !== request.current) return;
    setMoreBusy(false);
    if (!next.ok) return setMoreError(describe(next));
    const seen = new Set(results.sources.items.map((item) => item.ip));
    setResults({
      ...results,
      sources: { items: [...results.sources.items, ...next.data.items.filter((item) => !seen.has(item.ip))], cursor: next.data.cursor },
    });
  }

  const ready = results.kind === "ready" ? results : null;
  return (
    <section className="admin-panel" aria-labelledby="analytics-title">
      <h2 id="analytics-title">DMARC analytics</h2>
      {domains === null && !domainError && <p role="status">Loading verified domains…</p>}
      {domainError && <p role="alert" className="form-error">{domainError}</p>}
      {domains?.length === 0 && <p>Verify a domain to see analytics for its reports.</p>}
      {domains && domains.length > 0 && (
        <form className="domain-form analytics-form" onSubmit={(event) => void show(event)} noValidate>
          <div className="field">
            <label htmlFor="analytics-domain">Domain</label>
            <select id="analytics-domain" name="domain" defaultValue={domains[0]?.id}>
              {domains.map((domain) => <option key={domain.id} value={domain.id}>{domain.displayName}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor="analytics-from">From (UTC)</label>
            <input id="analytics-from" name="from" type="date" defaultValue={isoDay(today - 29 * DAY_MS)} required />
          </div>
          <div className="field">
            <label htmlFor="analytics-to">To (UTC)</label>
            <input id="analytics-to" name="to" type="date" defaultValue={isoDay(today)} required />
          </div>
          <button type="submit" className="primary" disabled={results.kind === "loading"}>Show analytics</button>
        </form>
      )}
      {formError && <p role="alert" className="form-error">{formError}</p>}
      <div className="analytics-results">
        <h3 ref={resultsTitle} tabIndex={-1} className={results.kind === "idle" ? "visually-hidden" : undefined}>
          {ready ? `${ready.domain}, ${dayFormat.format(new Date(`${ready.query.from}T00:00:00Z`))} to ${dayFormat.format(new Date(`${ready.query.to}T00:00:00Z`))}` : "Results"}
        </h3>
        {results.kind === "loading" && <p role="status">Loading analytics…</p>}
        {results.kind === "error" && <p role="alert" className="form-error">{results.text}</p>}
        {ready && ready.summary.messages === "0" && (
          <p role="status">No processed reports for this domain in this date range. Reports count on the UTC day they begin.</p>
        )}
        {ready && ready.summary.messages !== "0" && (
          <>
            <Summary summary={ready.summary} />
            <Sources sources={ready.sources.items} selected={selected} onSelect={setSelected} />
            {moreError && <p role="alert" className="form-error">{moreError}</p>}
            {ready.sources.cursor && (
              <button type="button" disabled={moreBusy} onClick={() => void moreSources()}>
                {moreBusy ? "Loading sources…" : "Load more sources"}
              </button>
            )}
            {selected && (
              <Evidence key={`${request.current}:${selected}`} api={api} signal={signal} query={ready.query} ip={selected}
                onClose={() => {
                  const ip = selected;
                  setSelected(undefined);
                  requestAnimationFrame(() => document.querySelector<HTMLButtonElement>(`[data-source="${CSS.escape(ip)}"]`)?.focus());
                }} />
            )}
          </>
        )}
      </div>
    </section>
  );
}

function Summary({ summary }: { summary: AnalyticsSummary }) {
  const tiles: [string, string, string?][] = [
    ["Messages", formatCount(summary.messages)],
    ["DMARC pass", formatCount(summary.dmarcPass), share(summary.dmarcPass, summary.messages)],
    ["DMARC fail", formatCount(summary.dmarcFail), share(summary.dmarcFail, summary.messages)],
    ["DKIM aligned pass", formatCount(summary.dkimPass), share(summary.dkimPass, summary.messages)],
    ["SPF aligned pass", formatCount(summary.spfPass), share(summary.spfPass, summary.messages)],
    ["Reports", formatCount(String(summary.reports))],
  ];
  const disposition: [string, string][] = [
    ["None (delivered)", summary.disposition.none],
    ["Pass", summary.disposition.pass],
    ["Quarantine", summary.disposition.quarantine],
    ["Reject", summary.disposition.reject],
  ];
  return (
    <>
      <dl className="stat-grid" aria-label="Summary">
        {tiles.map(([label, value, percent]) => (
          <div className="stat" key={label}>
            <dt>{label}</dt>
            <dd><span className="stat-value">{value}</span>{percent && <span className="record-note">{percent} of messages</span>}</dd>
          </div>
        ))}
      </dl>
      <h4>Disposition applied by receivers</h4>
      <dl className="dns-record disposition">
        {disposition.map(([label, value]) => (
          <div key={label} className="contents"><dt>{label}</dt><dd className="numeric">{formatCount(value)}</dd></div>
        ))}
      </dl>
    </>
  );
}

function Sources({ sources, selected, onSelect }: {
  sources: SourceSummary[]; selected?: string; onSelect: (ip: string) => void;
}) {
  return (
    <>
      <h4 id="sources-title">Sending sources</h4>
      <div className="table-scroll" role="region" aria-labelledby="sources-title" tabIndex={0}>
        <table className="data-table">
          <caption className="visually-hidden">Sending sources by message count</caption>
          <thead>
            <tr>
              <th scope="col">Source IP</th><th scope="col" className="numeric">Messages</th>
              <th scope="col" className="numeric">DMARC pass</th><th scope="col" className="numeric">DMARC fail</th>
              <th scope="col">Reported by</th><th scope="col"><span className="visually-hidden">Evidence</span></th>
            </tr>
          </thead>
          <tbody>
            {sources.map((source) => (
              <tr key={source.ip} aria-current={selected === source.ip || undefined}>
                <th scope="row"><code>{source.ip}</code></th>
                <td className="numeric">{formatCount(source.messages)}</td>
                <td className="numeric">{formatCount(source.dmarcPass)}</td>
                <td className="numeric">{formatCount(source.dmarcFail)}</td>
                <td>{source.orgs.join(", ")}</td>
                <td>
                  <button type="button" data-source={source.ip} aria-pressed={selected === source.ip}
                    aria-label={`Show evidence for ${source.ip}`} onClick={() => onSelect(source.ip)}>Evidence</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Evidence({ api, signal, query, ip, onClose }: {
  api: TenantApi; signal: AbortSignal; query: AnalyticsQuery; ip: string; onClose: () => void;
}) {
  const [items, setItems] = useState<EvidenceRecord[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const title = useRef<HTMLHeadingElement>(null);
  const table = useRef<HTMLDivElement>(null);

  useEffect(() => { title.current?.focus(); }, []);

  useEffect(() => {
    let ignore = false;
    void api.analyticsRecords(query, ip).then((result) => {
      if (ignore || signal.aborted) return;
      setLoading(false);
      if (!result.ok) return setError(describe(result));
      setItems(result.data.items);
      setCursor(result.data.cursor);
    });
    return () => { ignore = true; };
  }, [api, signal, query, ip]);

  async function more() {
    if (!cursor || loading) return;
    setLoading(true);
    setError("");
    const result = await api.analyticsRecords(query, ip, cursor);
    if (signal.aborted) return;
    setLoading(false);
    if (!result.ok) return setError(describe(result));
    setItems((current) => {
      const seen = new Set(current?.map((item) => item.id));
      return [...(current ?? []), ...result.data.items.filter((item) => !seen.has(item.id))];
    });
    setCursor(result.data.cursor);
    // The "Load more" button goes away on the last page: keep focus in the panel.
    if (!result.data.cursor) requestAnimationFrame(() => table.current?.focus());
  }

  return (
    <section className="verification" aria-labelledby="evidence-title"
      onKeyDown={(event) => { if (event.key === "Escape") onClose(); }}>
      <h4 id="evidence-title" ref={title} tabIndex={-1}>Evidence for <code>{ip}</code></h4>
      {loading && <p role="status">Loading evidence…</p>}
      {error && <p role="alert" className="form-error">{error}</p>}
      {items?.length === 0 && <p>No evidence records for this source in this range.</p>}
      {items && items.length > 0 && (
        <div className="table-scroll" role="region" aria-label={`Evidence records for ${ip}`} tabIndex={0} ref={table}>
          <table className="data-table">
            <caption className="visually-hidden">Evidence records, newest report first</caption>
            <thead>
              <tr>
                <th scope="col">Report day (UTC)</th><th scope="col">Reported by</th><th scope="col" className="numeric">Messages</th>
                <th scope="col">Disposition</th><th scope="col">DKIM aligned</th><th scope="col">SPF aligned</th>
                <th scope="col">Header from</th><th scope="col">Authentication results</th>
              </tr>
            </thead>
            <tbody>
              {items.map((record) => (
                <tr key={record.id}>
                  <td><time dateTime={record.beginAt}>{dayFormat.format(new Date(record.beginAt))}</time></td>
                  <td>{record.org}<span className="record-note">{record.reportId}</span></td>
                  <td className="numeric">{formatCount(record.messages)}</td>
                  <td>{record.disposition}{record.overrides.length > 0 && <span className="record-note">Override: {record.overrides.join(", ")}</span>}</td>
                  <td><span className={`result ${record.dkimAligned}`}>{record.dkimAligned}</span></td>
                  <td><span className={`result ${record.spfAligned}`}>{record.spfAligned}</span></td>
                  <td>{record.headerFrom}</td>
                  <td>
                    {[...record.dkim.map((auth) => ({ kind: "DKIM", ...auth })), ...record.spf.map((auth) => ({ kind: "SPF", ...auth }))]
                      .map((auth, index) => (
                        <span className="record-note" key={index}>
                          {auth.kind} {auth.domain}{auth.detail ? ` (${auth.detail})` : ""}: {auth.result}
                        </span>
                      ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="button-row">
        {cursor && <button type="button" disabled={loading} onClick={() => void more()}>Load more evidence</button>}
        <button type="button" onClick={onClose}>Back to sources</button>
      </div>
    </section>
  );
}

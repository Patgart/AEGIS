import { useCallback, useRef, useState } from "react";
import type { FormEvent } from "react";
import { errorMessage } from "../../services/api/phase1";
import type { Failure, TenantApi } from "../../services/api/phase1";
import { reportStates, uploadType } from "../../services/api/reports";
import type { ReportIntake, ReportState } from "../../services/api/reports";
import { useApiPage } from "../administration/useApiPage";

type Props = {
  api: TenantApi;
  canSubmit: boolean;
  signal: AbortSignal;
};

// Labels and reason texts follow docs/api/WP009_CONSUMER_CONTRACT.md §2. A raw code is never
// shown alone: an unknown code falls back to the state's generic text.
export const stateLabels: Record<ReportState, string> = {
  pending: "Processing",
  applied: "Processed",
  quarantined: "Not counted",
  rejected: "Rejected",
  unverified_domain: "Domain not verified",
  expired_unprocessed: "Expired before processing",
  needs_resubmission: "Upload the same file again",
};

const reasonTexts = new Map([
  ["failure_report", "Failure reports are not counted."],
  ["identity_conflict", "A different file with the same reporter, report id and period was already counted."],
  ["retries_exhausted", "Processing failed repeatedly."],
  ["domain_not_verified", "The report's domain is not a verified domain of this tenant."],
  ["unsafe_xml", "The report uses XML features that are not allowed."],
  ["malformed_xml", "The report is not well-formed XML."],
  ["malformed_archive", "The archive could not be read."],
  ["nested_archive", "Archives inside archives are not supported."],
  ["oversize_expansion", "The report is too large after decompression."],
  ["not_aggregate_report", "The file is not a DMARC aggregate report."],
  ["invalid_report", "The report is missing required fields or has invalid values."],
]);

const stateDetails: Partial<Record<ReportState, string>> = {
  pending: "Waiting for processing.",
  applied: "Counted in analytics.",
  quarantined: "Kept out of analytics.",
  rejected: "The file could not be processed.",
  // Expired is final: the same bytes are recognized as a duplicate and never processed again.
  expired_unprocessed: "Not processed within the time limit, so it is not counted. Uploading the same file again does not process it; upload a newly generated copy of the report instead.",
  // Only a restored intake that lost its stored copy is processed when the same file returns.
  needs_resubmission: "The stored copy was lost during a restore. Upload the same file again to process it.",
};

const outcomes = {
  new: "Report received. It is processed in the background; refresh the list to see its result.",
  duplicate: "This file was already uploaded to this tenant. It is not counted twice.",
  requeued: "Report received again and scheduled for processing.",
};

const expiredDuplicate = "This file was uploaded before and expired without being processed. The same file is not processed again; upload a newly generated copy of the report instead.";

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function describeList(failure: Failure) {
  return failure.kind === "http" && failure.status === 404
    ? "Report upload is not enabled on this deployment."
    : errorMessage(failure);
}

function describeUpload(failure: Failure) {
  if (failure.kind === "http" && failure.code === "intake_busy") {
    return `The service is busy with other uploads. Try again${failure.retryAfter ? ` in ${failure.retryAfter} seconds` : ""}.`;
  }
  if (failure.kind === "http" && failure.code === "intake_backlog_full") {
    return `Too many reports are waiting for processing. Try again${failure.retryAfter ? ` in ${failure.retryAfter} seconds` : " later"}.`;
  }
  return describeList(failure);
}

function size(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MiB`;
}

export function detail(intake: ReportIntake) {
  return (intake.reason && reasonTexts.get(intake.reason)) ?? stateDetails[intake.state] ?? "";
}

export function Reports({ api, canSubmit, signal }: Props) {
  const [filter, setFilter] = useState<ReportState | "">("");
  const load = useCallback(
    (cursor?: string) => api.listReports(cursor, filter || undefined),
    [api, filter],
  );
  const page = useApiPage(load, signal, describeList);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ error: boolean; text: string }>();
  const fileInput = useRef<HTMLInputElement>(null);
  const items = page.items && [...page.items].sort((a, b) =>
    a.receivedAt < b.receivedAt ? 1 : a.receivedAt > b.receivedAt ? -1 : 0);

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const file = fileInput.current?.files?.[0];
    setMessage(undefined);
    if (!file) {
      setMessage({ error: true, text: "Choose a report file to upload." });
      fileInput.current?.focus();
      return;
    }
    const type = uploadType(file);
    if (!type) {
      setMessage({ error: true, text: "Upload an aggregate report as .xml, .xml.gz or .zip." });
      fileInput.current?.focus();
      return;
    }
    setBusy(true);
    const result = await api.submitReport(file, type);
    if (signal.aborted) return;
    setBusy(false);
    if (!result.ok) {
      setMessage({ error: true, text: describeUpload(result) });
      return;
    }
    form.reset();
    const expired = result.data.outcome === "duplicate" && result.data.state === "expired_unprocessed";
    setMessage({ error: false, text: expired ? expiredDuplicate : outcomes[result.data.outcome] });
    if (!filter || filter === result.data.state) page.put(result.data);
  }

  return (
    <section className="admin-panel" aria-labelledby="reports-title">
      <h2 id="reports-title">DMARC reports</h2>
      <p className="muted">Synthetic test reports only. Real report data is not accepted yet.</p>
      {canSubmit && (
        <form className="domain-form report-upload" onSubmit={upload} aria-busy={busy}>
          <div className="field">
            <label htmlFor="report-file">Aggregate report file</label>
            <input id="report-file" name="report" type="file" ref={fileInput} disabled={busy}
              accept=".xml,.gz,.zip,application/xml,text/xml,application/gzip,application/zip"
              aria-describedby="report-file-help" />
            <span id="report-file-help" className="record-note">XML, gzip or zip, as sent by the reporting provider.</span>
          </div>
          <button type="submit" className="primary" disabled={busy}>{busy ? "Uploading…" : "Upload report"}</button>
        </form>
      )}
      {message && <p role={message.error ? "alert" : "status"} className={message.error ? "form-error" : "notice"}>{message.text}</p>}
      <div className="domain-form report-toolbar">
        <div className="field">
          <label htmlFor="report-state">Show</label>
          <select id="report-state" value={filter} onChange={(event) => setFilter(event.target.value as ReportState | "")}>
            <option value="">All uploads</option>
            {reportStates.map((state) => <option key={state} value={state}>{stateLabels[state]}</option>)}
          </select>
        </div>
        <button type="button" disabled={page.loading} onClick={() => void page.fetchPage()}>Refresh status</button>
      </div>
      {page.loading && <p role="status">Loading uploads…</p>}
      {page.error && <p role="alert" className="form-error">{page.error}</p>}
      {items?.length === 0 && !page.loading && <p>{filter ? "No uploads in this state." : "No reports uploaded to this tenant yet."}</p>}
      {items && items.length > 0 && (
        <div className="table-scroll" role="region" aria-label="Uploaded reports" tabIndex={0}>
          <table className="data-table">
            <caption className="visually-hidden">Uploaded reports, newest first</caption>
            <thead>
              <tr><th scope="col">Received</th><th scope="col">Status</th><th scope="col">Details</th><th scope="col">Size</th><th scope="col">SHA-256</th></tr>
            </thead>
            <tbody>
              {items.map((intake) => (
                <tr key={intake.id}>
                  <td><time dateTime={intake.receivedAt}>{dateFormat.format(new Date(intake.receivedAt))}</time></td>
                  <td><span className={`report-state ${intake.state}`}>{stateLabels[intake.state]}</span></td>
                  <td>{detail(intake)}</td>
                  <td className="numeric">{size(intake.sizeBytes)}</td>
                  <td><code title={intake.sha256}>{intake.sha256.slice(0, 12)}…</code></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {page.cursor && <button type="button" disabled={page.loading}
        onClick={() => void page.fetchPage(page.cursor ?? undefined)}>Load more uploads</button>}
    </section>
  );
}

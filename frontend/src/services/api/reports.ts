/**
 * Report intake and analytics decoders (docs/api/REPORTS.md, docs/api/ANALYTICS.md).
 *
 * Message counts stay decimal strings end to end: they can exceed Number.MAX_SAFE_INTEGER,
 * so the UI formats and compares them as text or BigInt, never as numbers.
 */
import { choice, identifier, list, nullableString, object, string } from "./decode";

export type ReportIntake = ReturnType<typeof decodeIntake>;
export type ReportSubmission = ReturnType<typeof decodeSubmission>;
export type ReportState = ReportIntake["state"];
export type AnalyticsSummary = ReturnType<typeof decodeSummary>;
export type SourceSummary = ReturnType<typeof decodeSource>;
export type EvidenceRecord = ReturnType<typeof decodeRecord>;
export type CountPage<T> = { items: T[]; cursor: string | null };

export const reportStates = [
  "pending", "applied", "quarantined", "rejected", "unverified_domain", "expired_unprocessed", "needs_resubmission",
] as const;

function count(value: unknown): string {
  const text = string(value);
  if (!/^(?:0|[1-9]\d{0,39})$/.test(text)) throw new TypeError("Expected count");
  return text;
}

function integer(value: unknown): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0) throw new TypeError("Expected integer");
  return value;
}

function date(value: unknown): string {
  const text = string(value);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) throw new TypeError("Expected date");
  return text;
}

function timestamp(value: unknown): string {
  const text = string(value);
  if (Number.isNaN(Date.parse(text))) throw new TypeError("Expected timestamp");
  return text;
}

export function decodeIntake(value: unknown) {
  const data = object(value);
  return {
    id: identifier(data.id),
    state: choice(data.state, reportStates),
    reason: nullableString(data.state_reason),
    receivedAt: timestamp(data.received_at),
    stateChangedAt: timestamp(data.state_changed_at),
    sizeBytes: integer(data.size_bytes),
    sha256: string(data.sha256),
    contentType: string(data.content_type),
  };
}

export function decodeSubmission(value: unknown) {
  return {
    ...decodeIntake(value),
    outcome: choice(object(value).outcome, ["new", "duplicate", "requeued"] as const),
  };
}

export function decodeReportPage(value: unknown): CountPage<ReportIntake> {
  const data = object(value);
  return { items: list(data.items, decodeIntake), cursor: nullableString(data.next_cursor) };
}

export function decodeSummary(value: unknown) {
  const data = object(value);
  const disposition = object(data.disposition);
  return {
    domainId: identifier(data.domain_id),
    from: date(data.from),
    to: date(data.to),
    reports: integer(data.reports),
    messages: count(data.messages),
    dmarcPass: count(data.dmarc_pass),
    dmarcFail: count(data.dmarc_fail),
    dkimPass: count(data.dkim_aligned_pass),
    dkimFail: count(data.dkim_aligned_fail),
    spfPass: count(data.spf_aligned_pass),
    spfFail: count(data.spf_aligned_fail),
    disposition: {
      none: count(disposition.none),
      pass: count(disposition.pass),
      quarantine: count(disposition.quarantine),
      reject: count(disposition.reject),
    },
  };
}

function decodeSource(value: unknown) {
  const data = object(value);
  return {
    ip: string(data.source_ip),
    messages: count(data.messages),
    dmarcPass: count(data.dmarc_pass),
    dmarcFail: count(data.dmarc_fail),
    reports: integer(data.reports),
    orgs: list(data.reporting_orgs, string),
  };
}

export function decodeSourcePage(value: unknown): CountPage<SourceSummary> {
  const data = object(value);
  return { items: list(data.items, decodeSource), cursor: nullableString(data.next_cursor) };
}

function decodeAuth(value: unknown) {
  const data = object(value);
  return {
    domain: string(data.domain),
    result: string(data.result),
    detail: data.selector != null ? string(data.selector) : data.scope != null ? string(data.scope) : null,
  };
}

function decodeRecord(value: unknown) {
  const data = object(value);
  return {
    id: String(integer(data.id)),
    report: identifier(data.report),
    org: string(data.org_name),
    reportId: string(data.report_id),
    beginAt: timestamp(data.begin_at),
    endAt: timestamp(data.end_at),
    messages: count(data.messages),
    disposition: string(data.disposition),
    dkimAligned: string(data.dkim_aligned),
    spfAligned: string(data.spf_aligned),
    overrides: list(data.override_reasons, string),
    headerFrom: string(data.header_from),
    envelopeFrom: nullableString(data.envelope_from),
    dkim: list(data.dkim_results, decodeAuth),
    spf: list(data.spf_results, decodeAuth),
  };
}

export function decodeRecordPage(value: unknown): CountPage<EvidenceRecord> & { ip: string } {
  const data = object(value);
  return { ip: string(data.source_ip), items: list(data.items, decodeRecord), cursor: nullableString(data.next_cursor) };
}

/** Groups the digits of a decimal count string without converting it to a number. */
export function formatCount(value: string): string {
  return value.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

/** Share of part in whole as a percentage with one decimal, exact for any size. */
export function share(part: string, whole: string): string {
  const total = BigInt(whole);
  if (total === 0n) return "–";
  const tenths = (BigInt(part) * 1000n + total / 2n) / total;
  return `${tenths / 10n}.${tenths % 10n}%`;
}

/** Media type for an upload, by file name; null when the server would refuse it. */
export function uploadType(file: { name: string; type: string }): string | null {
  const name = file.name.toLowerCase();
  if (name.endsWith(".xml")) return "application/xml";
  if (name.endsWith(".gz") || name.endsWith(".xml.gz")) return "application/gzip";
  if (name.endsWith(".zip")) return "application/zip";
  return ["application/xml", "text/xml", "application/gzip", "application/x-gzip", "application/zip"]
    .includes(file.type) ? file.type : null;
}

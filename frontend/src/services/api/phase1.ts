import { requestApi } from "./client";
import type { ApiResult, RequestOptions } from "./client";
import { choice, identifier, list, nullableString, object, page, string } from "./decode";
import type { Page } from "./decode";
import { decodeRecordPage, decodeReportPage, decodeSourcePage, decodeSubmission, decodeSummary } from "./reports";
import type { ReportState } from "./reports";

export type Failure = Extract<ApiResult<unknown>, { ok: false }>;
export type HttpFailure = Extract<Failure, { kind: "http" }>;
export type Tenant = ReturnType<typeof decodeTenant>;
export type Session = ReturnType<typeof decodeSession>;
export type Domain = ReturnType<typeof decodeDomain>;
export type Challenge = ReturnType<typeof decodeChallenge>;
export type Member = ReturnType<typeof decodeMember>;
export type Role = Member["role"];
export type { Page };

function decodeTenant(value: unknown) {
  const data = object(value);
  return { id: identifier(data.tenant_id), name: string(data.tenant_name), capabilities: list(data.capabilities, string) };
}

function decodeSession(value: unknown) {
  const data = object(value);
  const account = object(data.account);
  return {
    account: { id: identifier(account.id), login: string(account.login) },
    csrf: string(data.csrf_token),
    tenants: list(data.memberships, decodeTenant),
  };
}

function decodeMember(value: unknown) {
  const data = object(value);
  return {
    id: identifier(data.account_id), login: string(data.login),
    role: choice(data.role, ["tenant_admin", "viewer"] as const),
  };
}

function decodeDomain(value: unknown) {
  const data = object(value);
  return {
    id: identifier(data.id), name: string(data.name), displayName: string(data.display_name),
    status: choice(data.status, ["pending", "verified"] as const),
    verifiedAt: nullableString(data.verified_at),
    challengeExpiresAt: nullableString(data.challenge_expires_at),
  };
}

function decodeChallenge(value: unknown) {
  const data = object(value);
  return {
    domainId: identifier(data.domain_id),
    name: string(data.record_name),
    type: choice(data.record_type, ["TXT"] as const),
    value: string(data.record_value),
    expiresAt: string(data.expires_at),
  };
}

function decodeVerification(value: unknown) {
  const data = object(value);
  return {
    outcome: choice(data.outcome, ["verified", "already_verified", "pending", "mismatch", "expired"] as const),
    domain: decodeDomain(data.domain),
  };
}

function noContent(value: unknown) {
  if (value !== undefined) throw new TypeError("Expected empty response");
}

export const getSession = (signal?: AbortSignal) => requestApi(["session"], decodeSession, { signal });
export const signIn = (login: string, password: string, signal?: AbortSignal) =>
  requestApi(["session"], decodeSession, { method: "POST", body: { login, password }, signal });
export const signOut = (csrf: string, signal?: AbortSignal) =>
  requestApi(["session"], noContent, { method: "DELETE", csrf, signal });

export function tenantApi(
  tenant: string,
  csrf: string,
  signal: AbortSignal,
  onAccessFailure: (failure: HttpFailure, initial: boolean) => void,
) {
  const domains = ["tenants", tenant, "domains"] as const;
  const members = ["tenants", tenant, "memberships"] as const;
  const reports = ["tenants", tenant, "reports"] as const;
  const analytics = ["tenants", tenant, "analytics"] as const;

  async function scoped<T>(
    path: readonly [string, ...string[]],
    decode: (body: unknown) => T,
    options: RequestOptions,
    initial = false,
    // Report and analytics routes exist only where report intake is enabled, and a domain
    // can leave the verified list: those sections show their own 404 instead of
    // revalidating the whole session.
    localNotFound = false,
  ) {
    const result = await requestApi(path, decode, { ...options, signal });
    if (!signal.aborted && !result.ok && result.kind === "http" &&
        (result.status === 401 || result.status === 403 || (result.status === 404 && !localNotFound))) {
      onAccessFailure(result, initial);
    }
    return result;
  }

  return {
    listDomains: (cursor?: string, initial?: boolean) => scoped(domains, page(decodeDomain), { cursor }, initial),
    createDomain: (name: string) =>
      scoped(domains, decodeDomain, { method: "POST", csrf, body: { name } }),
    issueChallenge: (id: string) =>
      scoped([...domains, id, "challenge"], decodeChallenge, { method: "POST", csrf }),
    verifyDomain: (id: string) =>
      scoped([...domains, id, "verify"], decodeVerification, { method: "POST", csrf }),
    listMembers: (cursor?: string, initial?: boolean) => scoped(members, page(decodeMember), { cursor }, initial),
    updateMember: (id: string, role: Role) =>
      scoped([...members, id], decodeMember, { method: "PATCH", csrf, body: { role } }),
    removeMember: (id: string) =>
      scoped([...members, id], noContent, { method: "DELETE", csrf }),
    listReports: (cursor?: string, state?: ReportState) =>
      scoped(reports, decodeReportPage, { cursor, query: state ? { state } : undefined }, false, true),
    submitReport: (data: Blob, type: string) =>
      scoped(reports, decodeSubmission, { method: "POST", csrf, file: { data, type } }, false, true),
    analyticsSummary: (query: AnalyticsQuery) =>
      scoped([...analytics, "summary"], decodeSummary, { query }, false, true),
    analyticsSources: (query: AnalyticsQuery, cursor?: string) =>
      scoped([...analytics, "sources"], decodeSourcePage, { query, cursor }, false, true),
    analyticsRecords: (query: AnalyticsQuery, ip: string, cursor?: string) =>
      scoped([...analytics, "sources", ip, "records"], decodeRecordPage, { query, cursor }, false, true),
  };
}

export type TenantApi = ReturnType<typeof tenantApi>;
export type AnalyticsQuery = { domain_id: string; from: string; to: string };

const errorMessages = new Map([
  ["invalid_credentials", "Check your login and password."],
  ["csrf_failed", "Your session could not authorize this request."],
  ["last_admin", "Keep at least one active administrator in this tenant."],
  ["domain_exists", "This domain is already in this tenant."],
  ["invalid_domain_name", "Enter a valid domain name that can be used for TXT verification."],
  ["no_active_challenge", "Generate a new TXT record before checking DNS."],
  ["dns_unavailable", "The DNS resolver is unavailable. Try checking again later."],
  ["already_verified", "This domain has already been verified. Reload the domain list to refresh its status."],
  ["report_too_large", "The file is larger than the upload limit. Compress it, or split the report."],
  ["unsupported_media_type", "Upload an aggregate report as .xml, .xml.gz or .zip."],
  ["upload_timeout", "The upload took too long. Try again."],
  ["empty_report", "The file is empty."],
  ["failure_report_disabled", "This is a failure report. Only aggregate reports can be uploaded."],
  ["not_aggregate_report", "This file is not a DMARC aggregate report."],
  ["unsafe_xml", "The report uses XML features that are not allowed."],
  ["malformed_xml", "The report is not well-formed XML."],
  ["malformed_archive", "The archive could not be read."],
  ["nested_archive", "Archives inside archives are not supported."],
  ["oversize_expansion", "The report is too large after decompression."],
  ["invalid_report", "The report is missing required fields or has invalid values."],
]);

export function errorMessage(failure: Failure): string {
  if (failure.kind === "unavailable") return "The service could not be reached. Try again.";
  if (failure.kind === "invalid-response") return "The service returned an unexpected response. Try again.";
  if (failure.kind !== "http") return "The request was interrupted. Try again.";
  const specific = failure.code && errorMessages.get(failure.code);
  if (specific) return specific;
  if (failure.status === 403) return "You don’t have permission to complete this action.";
  if (failure.status === 404) return "This resource is unavailable in the selected tenant.";
  if (failure.status === 429) {
    return failure.retryAfter
      ? `Too many attempts. Try again in ${failure.retryAfter} seconds.`
      : "Too many attempts. Try again later.";
  }
  return "The request could not be completed. Try again.";
}

const apiPrefix = "/api/v1";

export type ApiResult<T> =
  | { ok: true; data: T }
  | { ok: false; kind: "http"; status: number; code?: string; retryAfter?: number }
  | { ok: false; kind: "unavailable" | "invalid-response" | "aborted" };

export type RequestOptions = {
  signal?: AbortSignal;
  transport?: typeof fetch;
  cursor?: string;
  /** Extra query parameters; the cursor is added after them. */
  query?: Readonly<Record<string, string>>;
} & (
  | { method?: "GET"; body?: never; file?: never; csrf?: never }
  | { method: "POST" | "PATCH" | "DELETE"; body?: object; file?: never; csrf?: string }
  /** A raw upload: the bytes are sent unchanged with their media type. */
  | { method: "POST"; body?: never; file: { data: Blob; type: string }; csrf?: string }
);

export async function requestApi<T>(
  segments: readonly [string, ...string[]],
  decode: (body: unknown) => T,
  options: RequestOptions = {},
): Promise<ApiResult<T>> {
  if (segments.some((segment) => !/^[\w~-][\w.~:-]*$/.test(segment))) {
    throw new TypeError("Invalid API path segment");
  }
  const params = new URLSearchParams(options.query);
  if (options.cursor) params.set("cursor", options.cursor);
  const search = params.toString();
  const query = search ? `?${search}` : "";
  const path = `${apiPrefix}/${segments.map(encodeURIComponent).join("/")}${query}`;
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body) headers["Content-Type"] = "application/json";
  if (options.file) headers["Content-Type"] = options.file.type;
  if (options.csrf) headers["X-CSRF-Token"] = options.csrf;
  let response: Response;
  try {
    const transport = options.transport ?? fetch;
    response = await transport(path, {
      method: options.method ?? "GET",
      mode: "same-origin",
      // Firefox sends Origin: null for same-origin mutations under the document's no-referrer policy.
      // Keep requests same-origin and send only the origin for the server's CSRF check.
      referrerPolicy: options.method && options.method !== "GET" ? "strict-origin" : undefined,
      credentials: "same-origin",
      redirect: "error",
      cache: "no-store",
      headers,
      body: options.file ? options.file.data : options.body ? JSON.stringify(options.body) : undefined,
      signal: options.signal,
    });
  } catch {
    return { ok: false, kind: options.signal?.aborted ? "aborted" : "unavailable" };
  }

  if (options.signal?.aborted) return { ok: false, kind: "aborted" };
  const isJson = response.headers.get("content-type")?.split(";")[0]?.trim().toLowerCase() === "application/json";

  if (!response.ok) {
    let code: unknown;
    if (isJson) {
      try {
        code = (await response.json())?.error?.code;
      } catch {
        // The status remains useful if an intermediary returns an unreadable error.
      }
    }
    if (options.signal?.aborted) return { ok: false, kind: "aborted" };
    const retry = response.status === 429 || response.status === 503 ? response.headers.get("retry-after") : null;
    return {
      ok: false, kind: "http", status: response.status,
      ...(typeof code === "string" && /^[a-z][a-z0-9_]{0,63}$/.test(code) ? { code } : {}),
      ...(retry && /^\d{1,8}$/.test(retry) ? { retryAfter: Number(retry) } : {}),
    };
  }

  if (response.status !== 204 && !isJson) return { ok: false, kind: "invalid-response" };
  try {
    const body: unknown = response.status === 204 ? undefined : await response.json();
    if (options.signal?.aborted) return { ok: false, kind: "aborted" };
    return { ok: true, data: decode(body) };
  } catch {
    return { ok: false, kind: options.signal?.aborted ? "aborted" : "invalid-response" };
  }
}

export function readApi<T>(
  segments: readonly [string, ...string[]],
  decode: (body: unknown) => T,
  options: Pick<RequestOptions, "signal" | "transport"> = {},
) {
  return requestApi(segments, decode, options);
}

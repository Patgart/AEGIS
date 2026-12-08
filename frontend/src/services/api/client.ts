const apiPrefix = "/api/v1";

export type ApiResult<T> =
  | { ok: true; data: T }
  | { ok: false; kind: "http"; status: number }
  | { ok: false; kind: "unavailable" | "invalid-response" | "aborted" };

export async function readApi<T>(
  segments: readonly [string, ...string[]],
  decode: (body: unknown) => T,
  options: { signal?: AbortSignal; transport?: typeof fetch } = {},
): Promise<ApiResult<T>> {
  if (segments.some((segment) => !/^[\w~-][\w.~:-]*$/.test(segment))) {
    throw new TypeError("Invalid API path segment");
  }
  const path = `${apiPrefix}/${segments.map(encodeURIComponent).join("/")}`;

  let response: Response;
  try {
    const transport = options.transport ?? fetch;
    response = await transport(path, {
      method: "GET",
      mode: "same-origin",
      credentials: "same-origin",
      redirect: "error",
      cache: "no-store",
      headers: { Accept: "application/json" },
      signal: options.signal,
    });
  } catch {
    return { ok: false, kind: options.signal?.aborted ? "aborted" : "unavailable" };
  }

  if (options.signal?.aborted) return { ok: false, kind: "aborted" };
  if (!response.ok) return { ok: false, kind: "http", status: response.status };

  const contentType = response.headers.get("content-type")?.split(";")[0]?.trim().toLowerCase();
  if (contentType !== "application/json") return { ok: false, kind: "invalid-response" };

  try {
    const body: unknown = await response.json();
    if (options.signal?.aborted) return { ok: false, kind: "aborted" };
    return { ok: true, data: decode(body) };
  } catch {
    return { ok: false, kind: options.signal?.aborted ? "aborted" : "invalid-response" };
  }
}

// SPDX-License-Identifier: AGPL-3.0-only
// DEC-083 (WP-004 isolated full-build candidate): the one reviewed exception to the shell's
// no-network rule (DEC-058, lint rule no-restricted-globals). It exists only in the candidate
// build (scripts/build-identity-candidate.mjs), never in the normal build (npm run build).
//
// Limits: same origin only (relative paths, mode same-origin, redirects refused), exactly the
// reviewed identity operations of the revision 6 draft under /api/v1 (IDENTITY_OPERATIONS), the
// session cookie sent by the browser (credentials same-origin) and nothing stored by the client:
// no cache (cache no-store), no Web Storage, no IndexedDB, no service worker. The CSP of the shell
// (connect-src 'self') stays as it is. Any other request is refused before it is made.
import type { Transport } from "../identity/api";

/** Method and path of every operation the candidate may call (identity client, api.ts). */
export const IDENTITY_OPERATIONS: readonly (readonly [string, string])[] = [
  ["GET", "/api/v1/auth/csrf"],
  ["GET", "/api/v1/setup"],
  ["POST", "/api/v1/setup/token"],
  ["POST", "/api/v1/setup/complete"],
  ["GET", "/api/v1/session"],
  ["POST", "/api/v1/session"],
  ["DELETE", "/api/v1/session"],
  ["POST", "/api/v1/session/second_factor"],
  ["POST", "/api/v1/session/totp"],
  ["POST", "/api/v1/session/totp/confirm"],
];

/** A refused request: never sent. */
export class TransportRefused extends Error {
  constructor(method: string, path: string) {
    super(`request not permitted: ${method} ${path}`);
    this.name = "TransportRefused";
  }
}

export function isPermitted(method: string, path: string): boolean {
  return IDENTITY_OPERATIONS.some(([m, p]) => m === method && p === path);
}

type Fetch = (input: string, init: RequestInit) => Promise<Response>;

/** The browser's fetch, restricted as above. `fetcher` is injected by tests only. */
export function sameOriginTransport(fetcher?: Fetch): Transport {
  // eslint-disable-next-line no-restricted-globals -- the reviewed DEC-083 exception (see above)
  const send: Fetch = fetcher ?? ((input, init) => fetch(input, init));
  return (input, init) => {
    const method = (init.method ?? "GET").toUpperCase();
    if (!isPermitted(method, input)) return Promise.reject(new TransportRefused(method, input));
    return send(input, {
      ...init,
      method,
      mode: "same-origin",
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
      referrerPolicy: "same-origin",
    });
  };
}

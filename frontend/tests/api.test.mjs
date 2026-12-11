import assert from "node:assert/strict";
import { test } from "node:test";
import { readApi, requestApi } from "../src/services/api/client.ts";
import fixture from "./fixtures/transport.json" with { type: "json" };

function decodeLabel(body) {
  assert.equal(typeof body?.label, "string");
  return body.label;
}

test("reads and validates synthetic JSON using same-origin request settings", async () => {
  const result = await readApi(["fixtures", "synthetic:workspace"], decodeLabel, {
    transport(path, options) {
      assert.equal(path, "/api/v1/fixtures/synthetic%3Aworkspace");
      assert.equal(options.credentials, "same-origin");
      assert.equal(options.mode, "same-origin");
      assert.equal(options.redirect, "error");
      assert.equal(options.cache, "no-store");
      return Promise.resolve(Response.json(fixture.success));
    },
  });
  assert.deepEqual(result, { ok: true, data: "Synthetic workspace" });
});

test("rejects a path segment that contains a separator", async () => {
  await assert.rejects(readApi(["invalid/segment"], decodeLabel), TypeError);
});

test("reports HTTP failure using only the status", async () => {
  const result = await readApi(["fixtures"], decodeLabel, {
    transport: async () => Response.json(fixture.rejected, { status: 403 }),
  });
  assert.deepEqual(result, { ok: false, kind: "http", status: 403 });
});

test("rejects a non-JSON, malformed JSON or unexpected payload", async () => {
  for (const response of [
    new Response("Preview page", { headers: { "content-type": "text/html" } }),
    new Response("{", { headers: { "content-type": "application/json" } }),
    Response.json(fixture.rejected),
  ]) {
    const result = await readApi(["fixtures"], decodeLabel, { transport: async () => response });
    assert.deepEqual(result, { ok: false, kind: "invalid-response" });
  }
});

test("reports a network failure generically", async () => {
  const result = await readApi(["fixtures"], decodeLabel, {
    transport: async () => { throw new Error(fixture.rejected.diagnostic); },
  });
  assert.deepEqual(result, { ok: false, kind: "unavailable" });
});

test("discards a late successful result after cancellation", async () => {
  const controller = new AbortController();
  const result = await readApi(["fixtures"], decodeLabel, {
    signal: controller.signal,
    transport: async () => {
      controller.abort();
      return Response.json(fixture.success);
    },
  });
  assert.deepEqual(result, { ok: false, kind: "aborted" });
});

test("sends a same-origin JSON mutation with the session CSRF header", async () => {
  const result = await requestApi(["tenants", "synthetic-tenant", "domains"], decodeLabel, {
    method: "POST",
    body: { name: "example.com" },
    csrf: "synthetic-csrf-token",
    transport(path, options) {
      assert.equal(path, "/api/v1/tenants/synthetic-tenant/domains");
      assert.equal(options.method, "POST");
      assert.equal(options.mode, "same-origin");
      assert.equal(options.referrerPolicy, "strict-origin");
      assert.equal(options.headers["X-CSRF-Token"], "synthetic-csrf-token");
      assert.equal(options.headers["Content-Type"], "application/json");
      assert.equal(options.headers.Origin, undefined);
      assert.deepEqual(JSON.parse(options.body), { name: "example.com" });
      return Promise.resolve(Response.json(fixture.success, { status: 201 }));
    },
  });
  assert.deepEqual(result, { ok: true, data: "Synthetic workspace" });
});

test("encodes an opaque cursor and returns only safe HTTP error fields", async () => {
  const result = await requestApi(["tenants", "synthetic-tenant", "domains"], decodeLabel, {
    cursor: "opaque=1&x=2",
    transport(path) {
      assert.equal(path, "/api/v1/tenants/synthetic-tenant/domains?cursor=opaque%3D1%26x%3D2");
      return Promise.resolve(Response.json({
        error: { code: "rate_limited", message: fixture.rejected.diagnostic, request_id: "fixture-request" },
      }, { status: 429, headers: { "Retry-After": "30" } }));
    },
  });
  assert.deepEqual(result, { ok: false, kind: "http", status: 429, code: "rate_limited", retryAfter: 30 });
});

test("decodes the empty success response for sign-out and removal", async () => {
  const result = await requestApi(["session"], (body) => {
    assert.equal(body, undefined);
  }, {
    method: "DELETE", csrf: "synthetic-csrf-token",
    transport: async () => new Response(null, { status: 204 }),
  });
  assert.deepEqual(result, { ok: true, data: undefined });
});

test("adds query parameters before the cursor and keeps IPv6 path segments", async () => {
  const result = await readApi(["tenants", "synthetic-tenant", "analytics", "sources", "2001:db8::25", "records"], decodeLabel, {
    transport(path) {
      assert.equal(path,
        "/api/v1/tenants/synthetic-tenant/analytics/sources/2001%3Adb8%3A%3A25/records?domain_id=d&from=2026-12-11&to=2026-12-11&cursor=c%3D");
      return Promise.resolve(Response.json(fixture.success));
    },
    ...{ query: { domain_id: "d", from: "2026-12-11", to: "2026-12-11" }, cursor: "c=" },
  });
  assert.deepEqual(result, { ok: true, data: "Synthetic workspace" });
});

test("uploads raw bytes with their media type and reports Retry-After on 503", async () => {
  const data = new Blob(["<feedback/>"]);
  const result = await requestApi(["tenants", "synthetic-tenant", "reports"], decodeLabel, {
    method: "POST",
    file: { data, type: "application/xml" },
    csrf: "synthetic-csrf-token",
    transport(path, options) {
      assert.equal(options.headers["Content-Type"], "application/xml");
      assert.equal(options.headers["X-CSRF-Token"], "synthetic-csrf-token");
      assert.equal(options.body, data);
      return Promise.resolve(Response.json(
        { error: { code: "intake_busy", message: "busy", request_id: "fixture-request" } },
        { status: 503, headers: { "Retry-After": "10" } },
      ));
    },
  });
  assert.deepEqual(result, { ok: false, kind: "http", status: 503, code: "intake_busy", retryAfter: 10 });
});

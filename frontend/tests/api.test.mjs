import assert from "node:assert/strict";
import { test } from "node:test";
import { readApi } from "../src/services/api/client.ts";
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

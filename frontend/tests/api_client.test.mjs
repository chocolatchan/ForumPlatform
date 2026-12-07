import assert from "node:assert/strict";
import test from "node:test";

import { ApiClient } from "../src/api.js";

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

test("login stores the access token and later requests send it", async () => {
  const calls = [];
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url, options });
    if (url.endsWith("/auth/login")) {
      return json({ access_token: "access-1", user: { username: "alice" } });
    }
    return json({ ok: true });
  };

  const api = new ApiClient("http://test/api/v1");
  const login = await api.login("alice", "secret");
  assert.equal(login.ok, true);
  assert.equal(api.getAccessToken(), "access-1");

  await api.getCategories();
  assert.equal(calls.at(-1).options.headers.Authorization, "Bearer access-1");
});

test("TOKEN_EXPIRED refreshes once and retries the original request", async () => {
  const calls = [];
  let protectedCalls = 0;
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url, options });
    if (url.endsWith("/auth/refresh")) {
      return json({ access_token: "access-2" });
    }
    if (url.includes("/threads")) {
      protectedCalls += 1;
      if (protectedCalls === 1) {
        return json({ error: { code: "TOKEN_EXPIRED" } }, 401);
      }
      return json({ items: [] });
    }
    return json({});
  };

  const api = new ApiClient("http://test/api/v1");
  api.setAccessToken("expired-token");
  const result = await api.getThreads();

  assert.equal(result.ok, true);
  assert.equal(api.getAccessToken(), "access-2");
  assert.equal(protectedCalls, 2);
  const retry = calls.at(-1);
  assert.equal(retry.options.headers.Authorization, "Bearer access-2");
});

test("auth entry points never receive a stale token", async () => {
  const calls = [];
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url, options });
    if (url.endsWith("/auth/refresh")) {
      return json({ access_token: "new-token" });
    }
    return json({});
  };

  const api = new ApiClient("http://test/api/v1");
  api.setAccessToken("stale-token");
  await api.refreshAccessToken();

  const refreshCall = calls.find((c) => c.url.endsWith("/auth/refresh"));
  assert.equal(refreshCall.options.headers.Authorization, undefined);
});

test("concurrent refreshes share a single request", async () => {
  let refreshCalls = 0;
  globalThis.fetch = async (url) => {
    if (url.endsWith("/auth/refresh")) {
      refreshCalls += 1;
      await new Promise((resolve) => setTimeout(resolve, 10));
      return json({ access_token: "shared-token" });
    }
    return json({});
  };

  const api = new ApiClient("http://test/api/v1");
  const results = await Promise.all([
    api.refreshAccessToken(),
    api.refreshAccessToken(),
    api.refreshAccessToken(),
  ]);

  assert.deepEqual(results, [true, true, true]);
  assert.equal(refreshCalls, 1);
  assert.equal(api.getAccessToken(), "shared-token");
});

test("logout clears the in-memory token", async () => {
  globalThis.fetch = async (url) => {
    if (url.endsWith("/auth/csrf")) {
      return json({ csrf_token: "csrf-test" });
    }
    return new Response(null, { status: 204 });
  };

  const api = new ApiClient("http://test/api/v1");
  api.setAccessToken("access-3");
  const result = await api.logout();

  assert.equal(result.ok, true);
  assert.equal(api.getAccessToken(), null);
});

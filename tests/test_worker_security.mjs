import assert from "node:assert/strict";
import worker from "../cloudflare_worker.js";

function makeMockKV(initial = {}) {
  const store = new Map(Object.entries(initial));
  return {
    async get(key, type) {
      const val = store.get(key);
      if (val === undefined) return null;
      return type === "json" ? JSON.parse(val) : val;
    },
    async put(key, val) {
      store.set(key, typeof val === "string" ? val : JSON.stringify(val));
    },
  };
}

const origFetch = globalThis.fetch;
globalThis.fetch = async (url) => {
  if (String(url).includes("getWebhookInfo")) {
    return new Response(JSON.stringify({ ok: true, result: { url: "https://worker.example.com/" } }), { status: 200 });
  }
  if (String(url).includes("api.telegram.org")) {
    return new Response(JSON.stringify({ ok: true, result: {} }), { status: 200 });
  }
  return new Response(JSON.stringify({}), { status: 200 });
};

try {
  // AUD-01: GET / and /cron require auth and never leak env_keys; fail closed when unset
  {
    const kv = makeMockKV({ active_trades: JSON.stringify({ T1: { pair: "EURUSD" } }) });
    const env = { TRADE_LEDGER: kv, WORKER_ADMIN_SECRET: "sec-123", TELEGRAM_BOT_TOKEN: "tok" };

    const r1 = await worker.fetch(new Request("https://worker.example.com/"), env);
    assert.equal(r1.status, 401);

    const r2 = await worker.fetch(new Request("https://worker.example.com/cron"), env);
    assert.equal(r2.status, 401);

    const rOk = await worker.fetch(
      new Request("https://worker.example.com/", { headers: { Authorization: "Bearer sec-123" } }),
      env
    );
    assert.equal(rOk.status, 200);
    const okBody = await rOk.json();
    assert.equal("env_keys" in okBody, false);
    assert.equal(okBody.active_count, 1);

    // Unconfigured secrets must fail closed (401)
    const rUnset = await worker.fetch(
      new Request("https://worker.example.com/sync_trades", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ event: "sync_trades", active_trades: {} }),
      }),
      { TRADE_LEDGER: kv, TELEGRAM_BOT_TOKEN: "tok" }
    );
    assert.equal(rUnset.status, 401);

    // POST /sync_trades authenticates against WORKER_ADMIN_SECRET
    const rSync = await worker.fetch(
      new Request("https://worker.example.com/sync_trades", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: "Bearer sec-123" },
        body: JSON.stringify({ event: "sync_trades", active_trades: {} }),
      }),
      env
    );
    assert.equal(rSync.status, 200);

    // Telegram update without TELEGRAM_WEBHOOK_SECRET configured fails closed
    const rTgUnset = await worker.fetch(
      new Request("https://worker.example.com/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ update_id: 99, message: { chat: { id: 1 }, from: { id: 1 }, text: "/status" } }),
      }),
      env
    );
    assert.equal(rTgUnset.status, 401);
  }
  console.log("WORKER_SECURITY_CHECKS_OK");
} finally {
  globalThis.fetch = origFetch;
}

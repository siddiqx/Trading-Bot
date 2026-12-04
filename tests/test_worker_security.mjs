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

    // AUD-02: Non-owner forward_from_chat & unknown channel_post cannot poison LAST_VIP_CHANNEL_ID
    const kvPoison = makeMockKV({ LAST_VIP_CHANNEL_ID: "-1009999" });
    const envTg = {
      TRADE_LEDGER: kvPoison,
      TELEGRAM_BOT_TOKEN: "tok",
      TELEGRAM_CHAT_ID: "111222",
      TELEGRAM_VIP_CHAT_ID: "-1009999",
      TELEGRAM_WEBHOOK_SECRET: "tg-sec",
    };
    await worker.fetch(
      new Request("https://worker.example.com/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
        body: JSON.stringify({
          update_id: 100,
          message: {
            chat: { id: 8888, type: "private" },
            from: { id: 8888 },
            text: "hi",
            forward_from_chat: { id: -1006666, type: "channel" },
          },
        }),
      }),
      envTg
    );
    await worker.fetch(
      new Request("https://worker.example.com/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
        body: JSON.stringify({
          update_id: 101,
          channel_post: { chat: { id: -1007777, title: "Rogue" }, text: "/id" },
        }),
      }),
      envTg
    );
    assert.equal(await kvPoison.get("LAST_VIP_CHANNEL_ID"), "-1009999");

    // AUD-08: triggerGitHubScanner HTTP 422 alert path uses resolveKv(env) without ReferenceError
    const kvErr = makeMockKV();
    const origFetch2 = globalThis.fetch;
    let ghAlertSent = false;
    globalThis.fetch = async (url) => {
      const u = String(url);
      if (u.includes("api.github.com")) return new Response("disabled", { status: 422 });
      if (u.includes("sendMessage")) {
        ghAlertSent = true;
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      return origFetch2(url);
    };
    const OrigDate = globalThis.Date;
    const monNoon = Date.UTC(2026, 5, 1, 12, 17, 0);
    globalThis.Date = class extends OrigDate {
      constructor(...a) { super(a.length ? a[0] : monNoon); }
      static now() { return monNoon; }
    };
    try {
      const waits = [];
      await worker.scheduled({}, { TRADE_LEDGER: kvErr, TELEGRAM_BOT_TOKEN: "tok", TELEGRAM_CHAT_ID: "111222", GITHUB_TOKEN: "pat" }, { waitUntil: (p) => waits.push(Promise.resolve(p)) });
      await Promise.all(waits);
      assert.equal(ghAlertSent, true);
      assert.equal(await kvErr.get("gh_dispatch_error_alert"), "1");
    } finally {
      globalThis.Date = OrigDate;
      globalThis.fetch = origFetch2;
    }

    // AUD-11: Primary operator in CSV TELEGRAM_CHAT_ID can execute /close and fail-closed when unset
    const kvClose = makeMockKV({
      active_trades: JSON.stringify({ EURUSD_15M: { pair: "EURUSD", direction: "LONG", entry: 1.1, stop_loss: 1.0978, take_profit: 1.1033 } }),
      completed_trades: JSON.stringify([]),
    });
    let closeMsg = "";
    const origFetch3 = globalThis.fetch;
    globalThis.fetch = async (url, opts = {}) => {
      if (String(url).includes("sendMessage") && opts.body) closeMsg += String(opts.body);
      return origFetch3(url, opts);
    };
    try {
      await worker.fetch(
        new Request("https://worker.example.com/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
          body: JSON.stringify({ update_id: 102, message: { chat: { id: 111222 }, from: { id: 111222 }, text: "/close" } }),
        }),
        { TRADE_LEDGER: kvClose, TELEGRAM_BOT_TOKEN: "tok", TELEGRAM_CHAT_ID: "111222,333444", TELEGRAM_WEBHOOK_SECRET: "tg-sec" }
      );
      assert.equal(closeMsg.includes("Access Denied"), false);
      assert.equal(closeMsg.includes("EURUSD"), true);
    } finally {
      globalThis.fetch = origFetch3;
    }

    // AUD-07: ensureWebhookRegistered restores secret_token when webhook_config_hash is missing/stale even if URL matches
    const kvWh = makeMockKV();
    let setWebhookBody = null;
    const origFetch4 = globalThis.fetch;
    globalThis.fetch = async (url, opts = {}) => {
      const u = String(url);
      if (u.includes("getWebhookInfo")) {
        return new Response(
          JSON.stringify({ ok: true, result: { url: "https://tradingview-telegram-relay.siddiqsiddiq00012.workers.dev/" } }),
          { status: 200 }
        );
      }
      if (u.includes("setWebhook")) {
        setWebhookBody = JSON.parse(opts.body);
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      return origFetch4(url, opts);
    };
    try {
      const waits = [];
      await worker.scheduled(
        {},
        { TRADE_LEDGER: kvWh, TELEGRAM_BOT_TOKEN: "tok", TELEGRAM_WEBHOOK_SECRET: "new-sec" },
        { waitUntil: (p) => waits.push(Promise.resolve(p)) }
      );
      await Promise.all(waits);
      assert.equal(setWebhookBody?.secret_token, "new-sec");
      assert.ok(await kvWh.get("webhook_config_hash"));
    } finally {
      globalThis.fetch = origFetch4;
    }

    // AUD-06: GET /export_trades requires auth, returns KV ledger, and never fetches raw.githubusercontent.com
    const kvExp = makeMockKV({
      active_trades: JSON.stringify({ T_PRIV: { pair: "EURUSD", direction: "LONG", entry: 1.1 } }),
      completed_trades: JSON.stringify([]),
    });
    const rExpUnauth = await worker.fetch(new Request("https://worker.example.com/export_trades"), { TRADE_LEDGER: kvExp, WORKER_ADMIN_SECRET: "exp-sec" });
    assert.equal(rExpUnauth.status, 401);

    const origFetch5 = globalThis.fetch;
    let rawGithubCalled = false;
    globalThis.fetch = async (url) => {
      if (String(url).includes("raw.githubusercontent.com") || String(url).includes("api.github.com/repos")) {
        rawGithubCalled = true;
      }
      return origFetch5(url);
    };
    try {
      const rExpOk = await worker.fetch(
        new Request("https://worker.example.com/export_trades", { headers: { Authorization: "Bearer exp-sec" } }),
        { TRADE_LEDGER: kvExp, WORKER_ADMIN_SECRET: "exp-sec" }
      );
      assert.equal(rExpOk.status, 200);
      const expJson = await rExpOk.json();
      assert.ok(expJson.resolved_ledger?.active?.T_PRIV);
      assert.equal(rawGithubCalled, false);
    } finally {
      globalThis.fetch = origFetch5;
    }

    // Channel Isolation: channel-only / NONVIP_ICT trades never leak into Personal Bot active ledger or cron TP alerts
    const kvIso = makeMockKV({
      active_trades: JSON.stringify({
        CHAN_1: {
          trade_id: "NONVIP_ICT_GBPUSD_LONG_2026-12-03T10:00:00Z",
          engine: "NONVIP_ICT",
          is_nonvip_only: true,
          pair: "GBPUSD",
          direction: "LONG",
          entry: 1.265,
          stop_loss: 1.263,
          take_profit: 1.268,
          status: "OPEN",
        },
        PERS_1: {
          trade_id: "EURUSD_15M_CCRS",
          pair: "EURUSD",
          direction: "LONG",
          entry: 1.085,
          stop_loss: 1.0828,
          take_profit: 1.0883,
          status: "OPEN",
        },
      }),
      completed_trades: JSON.stringify([]),
    });
    const rSyncIso = await worker.fetch(
      new Request("https://worker.example.com/", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: "Bearer exp-sec" },
        body: JSON.stringify({
          event: "sync_trades",
          active_trades: {
            CHAN_2: { trade_id: "NONVIP_ICT_AUDUSD_SHORT_1", engine: "NONVIP_ICT", is_nonvip_only: true, pair: "AUDUSD", status: "OPEN" },
          },
          completed_trades: [],
        }),
      }),
      { TRADE_LEDGER: kvIso, WORKER_ADMIN_SECRET: "exp-sec" }
    );
    assert.equal(rSyncIso.status, 200);
    const activeAfterIso = JSON.parse(await kvIso.get("active_trades"));
    assert.equal(activeAfterIso.CHAN_1, undefined);
    assert.equal(activeAfterIso.CHAN_2, undefined);
    assert.ok(activeAfterIso.PERS_1);
  }
  console.log("WORKER_SECURITY_CHECKS_OK");
} finally {
  globalThis.fetch = origFetch;
}

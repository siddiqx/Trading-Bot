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
    async delete(key) {
      store.delete(key);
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

    const rPriv = await worker.fetch(new Request("https://worker.example.com/privacy"), env);
    assert.equal(rPriv.status, 200);
    assert.ok((await rPriv.text()).includes("QuantFlow FX Privacy Policy"));

    const rHome = await worker.fetch(new Request("https://worker.example.com/home"), env);
    assert.equal(rHome.status, 200);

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

    // Public Channel Isolation & GitHub HTTP 500 Retry Hardening:
    // 1. Transient HTTP 500 -> 500 -> 204 recovers on retry without sending any Telegram alert & clears streak
    const kvRetry = makeMockKV({ gh_dispatch_5xx_failures: "1" });
    const retrySent = [];
    let ghCalls = 0;
    const origFetchRetry = globalThis.fetch;
    globalThis.fetch = async (url, opts = {}) => {
      const u = String(url);
      if (u.includes("api.github.com")) {
        ghCalls++;
        return ghCalls < 3
          ? new Response("Internal Server Error", { status: 500 })
          : new Response(null, { status: 204 });
      }
      if (u.includes("sendMessage") && opts.body) {
        retrySent.push(JSON.parse(opts.body));
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      return origFetchRetry(url, opts);
    };
    const OrigDate2 = globalThis.Date;
    const tueNoon = Date.UTC(2026, 5, 2, 12, 17, 0);
    globalThis.Date = class extends OrigDate2 {
      constructor(...a) { super(a.length ? a[0] : tueNoon); }
      static now() { return tueNoon; }
    };
    try {
      const waits = [];
      await worker.scheduled(
        {},
        {
          TRADE_LEDGER: kvRetry,
          TELEGRAM_BOT_TOKEN: "tok",
          TELEGRAM_CHAT_ID: "8142877259,@ccrs_forex_signals",
          TELEGRAM_PUBLIC_CHAT_ID: "@ccrs_forex_signals",
          GITHUB_TOKEN: "pat",
          _GH_RETRY_DELAYS_MS: [0, 0],
        },
        { waitUntil: (p) => waits.push(Promise.resolve(p)) }
      );
      await Promise.all(waits);
      assert.equal(ghCalls, 3);
      assert.equal(retrySent.length, 0);
      assert.equal(await kvRetry.get("gh_dispatch_5xx_failures"), null);
    } finally {
      globalThis.Date = OrigDate2;
      globalThis.fetch = origFetchRetry;
    }

    // 2. Single-cycle 500 suppresses false alarm; 2nd consecutive 500 cycle alerts ONLY admin ID (never public channel)
    const kv500 = makeMockKV();
    const sent500 = [];
    let gh500Calls = 0;
    const origFetch500 = globalThis.fetch;
    globalThis.fetch = async (url, opts = {}) => {
      const u = String(url);
      if (u.includes("api.github.com")) {
        gh500Calls++;
        return new Response("Internal Server Error", { status: 500 });
      }
      if (u.includes("sendMessage") && opts.body) {
        sent500.push(JSON.parse(opts.body));
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      return origFetch500(url, opts);
    };
    const OrigDate3 = globalThis.Date;
    const wedNoon = Date.UTC(2026, 5, 3, 12, 17, 0);
    globalThis.Date = class extends OrigDate3 {
      constructor(...a) { super(a.length ? a[0] : wedNoon); }
      static now() { return wedNoon; }
    };
    try {
      const env500 = {
        TRADE_LEDGER: kv500,
        TELEGRAM_BOT_TOKEN: "tok",
        TELEGRAM_CHAT_ID: "8142877259,@ccrs_forex_signals",
        TELEGRAM_PUBLIC_CHAT_ID: "@ccrs_forex_signals",
        GITHUB_TOKEN: "pat",
        _GH_RETRY_DELAYS_MS: [0, 0],
      };
      // Cycle 1: 3x 500 -> suppressed, streak=1
      let waits = [];
      await worker.scheduled({}, env500, { waitUntil: (p) => waits.push(Promise.resolve(p)) });
      await Promise.all(waits);
      assert.equal(gh500Calls, 3);
      assert.equal(await kv500.get("gh_dispatch_5xx_failures"), "1");
      assert.equal(sent500.length, 0);

      // Cycle 2: 3x 500 -> streak=2, admin-only notice (never @ccrs_forex_signals, no false GITHUB_TOKEN hint)
      waits = [];
      await worker.scheduled({}, env500, { waitUntil: (p) => waits.push(Promise.resolve(p)) });
      await Promise.all(waits);
      assert.equal(gh500Calls, 6);
      assert.equal(await kv500.get("gh_dispatch_5xx_failures"), "2");
      assert.equal(sent500.length, 1);
      assert.equal(String(sent500[0].chat_id), "8142877259");
      assert.equal(sent500.some(m => String(m.chat_id).includes("@ccrs_forex_signals")), false);
      assert.equal(sent500[0].text.includes("Check <code>GITHUB_TOKEN</code> permissions"), false);
      assert.equal(sent500[0].text.includes("TRANSIENT GITHUB API ERROR"), true);
    } finally {
      globalThis.Date = OrigDate3;
      globalThis.fetch = origFetch500;
    }

    // 3. Non-retriable HTTP 422 alerts immediately ONLY to private admin DM (never @ccrs_forex_signals)
    const kv422 = makeMockKV();
    const sent422 = [];
    let gh422Calls = 0;
    const origFetch422 = globalThis.fetch;
    globalThis.fetch = async (url, opts = {}) => {
      const u = String(url);
      if (u.includes("api.github.com")) {
        gh422Calls++;
        return new Response("disabled", { status: 422 });
      }
      if (u.includes("sendMessage") && opts.body) {
        sent422.push(JSON.parse(opts.body));
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      return origFetch422(url, opts);
    };
    const OrigDate4 = globalThis.Date;
    const thuNoon = Date.UTC(2026, 5, 4, 12, 17, 0);
    globalThis.Date = class extends OrigDate4 {
      constructor(...a) { super(a.length ? a[0] : thuNoon); }
      static now() { return thuNoon; }
    };
    try {
      const waits = [];
      await worker.scheduled(
        {},
        {
          TRADE_LEDGER: kv422,
          TELEGRAM_BOT_TOKEN: "tok",
          TELEGRAM_CHAT_ID: "8142877259,@ccrs_forex_signals,-1005701371238",
          TELEGRAM_PUBLIC_CHAT_ID: "@ccrs_forex_signals",
          TELEGRAM_VIP_CHAT_ID: "-1005701371238",
          GITHUB_TOKEN: "pat",
          _GH_RETRY_DELAYS_MS: [0, 0],
        },
        { waitUntil: (p) => waits.push(Promise.resolve(p)) }
      );
      await Promise.all(waits);
      assert.equal(gh422Calls, 1);
      assert.equal(sent422.length, 1);
      assert.equal(String(sent422[0].chat_id), "8142877259");
      assert.equal(sent422[0].text.includes("CLOUD RECONCILIATION ALERT"), true);
    } finally {
      globalThis.Date = OrigDate4;
      globalThis.fetch = origFetch422;
    }

    // /update command: owner-only balance update -> KV -> /export_trades + all menu commands smoke check
    const kvCmds = makeMockKV({
      active_trades: JSON.stringify({}),
      completed_trades: JSON.stringify([]),
    });
    const cmdMessages = [];
    const origFetchCmds = globalThis.fetch;
    globalThis.fetch = async (url, opts = {}) => {
      const u = String(url);
      if (u.includes("sendMessage") && opts.body) {
        cmdMessages.push(JSON.parse(opts.body));
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (u.includes("query1.finance.yahoo.com") || u.includes("tradingview.com")) {
        return new Response(JSON.stringify({ chart: { result: [] }, data: [] }), { status: 200 });
      }
      return origFetchCmds(url, opts);
    };
    const cmdEnv = {
      TRADE_LEDGER: kvCmds,
      TELEGRAM_BOT_TOKEN: "tok",
      TELEGRAM_CHAT_ID: "8142877259",
      TELEGRAM_WEBHOOK_SECRET: "tg-sec",
      WORKER_ADMIN_SECRET: "adm-sec",
      MANUAL_RISK_PCT: "0.50",
    };
    const sendTgCmd = async (text, userId = 8142877259) => {
      return worker.fetch(
        new Request("https://worker.example.com/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
          body: JSON.stringify({
            update_id: 1,
            message: { chat: { id: userId, type: "private" }, from: { id: userId }, text },
          }),
        }),
        cmdEnv
      );
    };
    try {
      // Non-owner cannot run /update
      const rUnauthUpd = await sendTgCmd("/update 9999", 999999);
      assert.equal(rUnauthUpd.status, 200);
      assert.equal(await kvCmds.get("manual_account_equity"), null);

      // Owner /update 2650 persists to KV & replies with updated balance + 0.06 lots estimate
      cmdMessages.length = 0;
      const rUpd = await sendTgCmd("/update 2650");
      assert.equal(rUpd.status, 200);
      assert.equal(await kvCmds.get("manual_account_equity"), "2650");
      assert.ok(cmdMessages.some((m) => m.text.includes("$2,650.00") && m.text.includes("0.06 Lots")));

      // Owner /update with no args shows current balance
      cmdMessages.length = 0;
      await sendTgCmd("/update");
      assert.ok(cmdMessages.some((m) => m.text.includes("$2,650.00")));

      // Owner /update with invalid arg rejects cleanly without overwriting KV
      cmdMessages.length = 0;
      await sendTgCmd("/update -50");
      assert.equal(await kvCmds.get("manual_account_equity"), "2650");
      assert.ok(cmdMessages.some((m) => m.text.includes("Invalid Balance")));

      // /export_trades exposes manual_account_equity
      const rExpBal = await worker.fetch(
        new Request("https://worker.example.com/export_trades", { headers: { Authorization: "Bearer adm-sec" } }),
        cmdEnv
      );
      assert.equal(rExpBal.status, 200);
      const expBalJson = await rExpBal.json();
      assert.equal(expBalJson.manual_account_equity, 2650);

      // Smoke check every Telegram menu command responds cleanly
      for (const c of ["/active", "/radar", "/prices", "/history", "/performance", "/patterns", "/strategy", "/status", "/close", "/cancel", "/menu"]) {
        cmdMessages.length = 0;
        const rc = await sendTgCmd(c);
        assert.equal(rc.status, 200, `Command ${c} failed`);
        assert.ok(cmdMessages.length >= 1, `Command ${c} sent no reply`);
      }
      assert.ok(cmdMessages[cmdMessages.length - 1].text.includes("/update"));
    } finally {
      globalThis.fetch = origFetchCmds;
    }
  }
  console.log("WORKER_SECURITY_CHECKS_OK");
} finally {
  globalThis.fetch = origFetch;
}

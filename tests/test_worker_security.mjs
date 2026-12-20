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

      // SafeBoost dynamic /update check when MANUAL_RISK_PCT is unset ($4,700 -> -6.0% DD on $5,000 -> 0.40% EVAL_DEFENSE -> 0.08 Lots)
      const sbEnv = { ...cmdEnv };
      delete sbEnv.MANUAL_RISK_PCT;
      cmdMessages.length = 0;
      const rSbUpd = await worker.fetch(
        new Request("https://worker.example.com/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
          body: JSON.stringify({ update_id: 99, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: "/update 4700" } }),
        }),
        sbEnv
      );
      assert.equal(rSbUpd.status, 200);
      assert.ok(cmdMessages.some((m) => m.text.includes("$4,700.00") && m.text.includes("0.40% · EVAL_DEFENSE") && m.text.includes("0.08 Lots")), `Expected SafeBoost 0.40% EVAL_DEFENSE reply, got: ${JSON.stringify(cmdMessages)}`);

      // /export_trades exposes manual_account_equity (now 4700 -> restore 2650 via /update 2650 for consistency)
      await sendTgCmd("/update 2650");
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
        if (c === "/strategy") {
          assert.ok(cmdMessages[0].text.includes("Bar-Close Break-Even"), "Expected Option A Bar-Close BE section in /strategy");
          assert.ok(cmdMessages[0].text.includes("+28.0p") && cmdMessages[0].text.includes("+2.0p"), "Expected +28.0p trigger and +2.0p lock in /strategy");
          assert.ok(cmdMessages[0].text.includes("07, 15–16 UTC"), "Expected Clean-3 Hours in /strategy");
          assert.ok(cmdMessages[0].text.includes("SafeBoost 4-Tier Risk"), "Expected SafeBoost 4-Tier in /strategy");
        }
      }
      assert.ok(cmdMessages[cmdMessages.length - 1].text.includes("/signals") && cmdMessages[cmdMessages.length - 1].text.includes("/plan"));

      // /radar ⚡ precision gate: only fire ⚡ when >90% entry probability (<=4m to close, all gates & 15M EMA20 rejection pass)
      const OrigDateRadar = globalThis.Date;
      const setMockTime = (isoStr) => {
        const ts = Date.parse(isoStr);
        globalThis.Date = class extends OrigDateRadar {
          constructor(...a) { super(a.length ? a[0] : ts); }
          static now() { return ts; }
        };
      };
      const tvMockCandles = {
        EURUSD: [1.0800, 1.0802, 1.0775, 1.0778, 42, 1.0790, 1.0820, 22], // SHORT rejection above EMA20? No, close 1.0778 < ema20 1.0790 & high 1.0802 >= 1.0790*0.9997
        USDCHF: [0.8502, 0.8520, 0.8498, 0.8518, 58, 0.8505, 0.8490, 24], // LONG: low 0.8498 <= 0.8505*1.0003, close 0.8518 > open 0.8502 (+16p > 1p, +13p? wait distPastEma = 13p > 6p!)
      };
      // Adjust USDCHF so distPastEma is 3.0 pips (<= 6.0p) and body is 2.0 pips (>= 1.0p)
      tvMockCandles.USDCHF = [0.8506, 0.8512, 0.8502, 0.8508, 58, 0.8505, 0.8490, 24];
      const kvRadar = makeMockKV({
        active_trades: JSON.stringify({
          USDCAD_15M: { trade_id: "CAD_OPEN", pair: "USDCAD", direction: "LONG", entry: 1.4466, stop_loss: 1.4444, take_profit: 1.4504, status: "OPEN", pip: 0.0001, digits: 5 },
        }),
        completed_trades: JSON.stringify([]),
      });
      globalThis.fetch = async (url, opts = {}) => {
        const u = String(url);
        if (u.includes("scanner.tradingview.com") && opts.body) {
          const req = JSON.parse(opts.body);
          const tk = (req.symbols?.tickers?.[0] || "").replace("FX_IDC:", "");
          const row = tvMockCandles[tk] || [1.0, 1.0, 1.0, 1.0, 50, 1.005, 1.01, 18];
          return new Response(JSON.stringify({ data: [{ d: row }] }), { status: 200 });
        }
        if (u.includes("query1.finance.yahoo.com") || u.includes("query2.finance.yahoo.com")) {
          return new Response(JSON.stringify({ chart: { result: [{ indicators: { quote: [{ close: Array(25).fill(1.0), high: Array(25).fill(1.0), low: Array(25).fill(1.0) }] } }] } }), { status: 200 });
        }
        if (u.includes("sendMessage") && opts.body) {
          cmdMessages.push(JSON.parse(opts.body));
          return new Response(JSON.stringify({ ok: true }), { status: 200 });
        }
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      };
      try {
        const radarEnv = { ...cmdEnv, TRADE_LEDGER: kvRadar };
        // 1. Even with active USDCAD LONG + final 2 mins (15:13 UTC), EURUSD SHORT & USDCHF LONG are blocked by USD Slot Full -> NO ⚡ in status lines
        setMockTime("2026-12-16T15:13:00Z"); // Wednesday 15:13 UTC
        await kvRadar.put("ccrs_radar", JSON.stringify({
          guard: "NORMAL",
          updated_epoch: Math.floor(Date.parse("2026-12-16T15:10:00Z") / 1000),
          pairs: {
            EURUSD: { d: -2.4, threshold: 1.75, corr_blocked: true, htf_ok: true, cooldown: false },
            USDCHF: { d: 2.3, threshold: 1.75, corr_blocked: false, htf_ok: true, cooldown: false },
            AUDUSD: { d: -1.1, threshold: 1.75 },
          },
        }));
        cmdMessages.length = 0;
        const sendRadar = (uid) => worker.fetch(
          new Request("https://worker.example.com/", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
            body: JSON.stringify({ update_id: uid, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: "/radar" } }),
          }),
          radarEnv
        );
        await sendRadar(2);
        const rTextBlocked = cmdMessages.find((m) => m.text && m.text.includes("MARKET RADAR")).text;
        assert.ok(rTextBlocked.includes("Blocked</b> · USD Slot Full"), `Expected USD Slot Full guard, got:\n${rTextBlocked}`);
        assert.ok(!rTextBlocked.includes("Imminent"), `Must NOT show ⚡ Imminent when USD Slot Full:\n${rTextBlocked}`);

        // 2. Remove active USDCAD LONG: now USDCHF at 15:13 UTC (2m left, HTF OK, live EMA20 rejection) MUST show ⚡ Imminent Buy,
        //    whereas at 15:05 UTC (10m left) MUST show Setup Forming (no ⚡ Imminent), and at 11:13/12:13/10:13 UTC MUST show Off-Hours!
        await kvRadar.put("active_trades", JSON.stringify({}));
        await kvRadar.put("ccrs_radar", JSON.stringify({
          guard: "NORMAL",
          updated_epoch: Math.floor(Date.parse("2026-12-16T15:10:00Z") / 1000),
          pairs: {
            EURUSD: { d: -2.4, threshold: 1.75, corr_blocked: false, htf_ok: false, cooldown: false },
            USDCHF: { d: 2.3, threshold: 1.75, corr_blocked: false, htf_ok: true, cooldown: false },
            USDCAD: { d: 1.1, threshold: 1.75 },
            AUDUSD: { d: -1.1, threshold: 1.75 },
          },
        }));
        cmdMessages.length = 0;
        await sendRadar(3);
        const rTextImminent = cmdMessages.find((m) => m.text && m.text.includes("MARKET RADAR")).text;
        assert.ok(rTextImminent.includes("⚡ <b>Imminent Buy</b>"), `Expected ⚡ Imminent Buy when all >90% gates pass:\n${rTextImminent}`);
        assert.ok(rTextImminent.includes("Filtered</b> (100% · HTF/ADX Conflict)"), `Expected HTF conflict filter on EURUSD:\n${rTextImminent}`);

        // Early in candle (15:05 UTC -> 10m left): Setup Forming, NO ⚡ Imminent
        setMockTime("2026-12-16T15:05:00Z");
        cmdMessages.length = 0;
        await sendRadar(4);
        const rTextEarly = cmdMessages.find((m) => m.text && m.text.includes("MARKET RADAR")).text;
        assert.ok(rTextEarly.includes("Setup Forming"), `Expected Setup Forming when 10m remain:\n${rTextEarly}`);
        assert.ok(!rTextEarly.includes("Imminent"), `Must NOT show ⚡ Imminent with 10m left:\n${rTextEarly}`);

        // Blocked Clean-3 Hours exclusions (08, 10, 11, 12, 13 UTC): Off-Hours, NO ⚡ Imminent
        for (const blockedTs of ["2026-12-16T08:13:00Z", "2026-12-16T11:13:00Z", "2026-12-16T12:13:00Z", "2026-12-16T13:13:00Z", "2026-12-16T10:13:00Z"]) {
          setMockTime(blockedTs);
          await kvRadar.put("ccrs_radar", JSON.stringify({
            guard: "NORMAL",
            updated_epoch: Math.floor((Date.parse(blockedTs) - 180000) / 1000),
            pairs: { USDCHF: { d: 2.3, threshold: 1.75, corr_blocked: false, htf_ok: true, cooldown: false } },
          }));
          cmdMessages.length = 0;
          await sendRadar(5);
          const rTextOff = cmdMessages.find((m) => m.text && m.text.includes("MARKET RADAR")).text;
          assert.ok(rTextOff.includes("Off-Hours"), `Expected Off-Hours at ${blockedTs}:\n${rTextOff}`);
          assert.ok(!rTextOff.includes("Imminent"), `Must NOT show ⚡ Imminent at ${blockedTs}:\n${rTextOff}`);
        }
      } finally {
        globalThis.Date = OrigDateRadar;
      }

      // Option A Bar-Close BE Watchdog Exit: be_active=true + stop_loss=entry+2.0p resolves as BREAK_EVEN (+0.09R)
      const OrigDateBE = globalThis.Date;
      const beMockTs = Date.parse("2026-12-17T15:10:00Z");
      globalThis.Date = class extends OrigDateBE {
        constructor(...a) { super(a.length ? a[0] : beMockTs); }
        static now() { return beMockTs; }
      };
      const kvBE = makeMockKV({
        active_trades: JSON.stringify({
          AUDUSD_15M: {
            trade_id: "AUD_BE_TEST",
            pair: "AUDUSD",
            direction: "LONG",
            entry: 0.65000,
            stop_loss: 0.65020, // +2.0p BE lock already active
            take_profit: 0.65350, // +35p
            sl_pips: 22.0,
            tp_pips: 35.0,
            rr: 1.59,
            pip: 0.0001,
            digits: 5,
            status: "OPEN",
            be_active: true,
            be_lock_pips: 2.0,
            opened_at: "2026-12-17T08:00:00Z",
          },
        }),
        completed_trades: JSON.stringify([]),
      });
      const beMessages = [];
      const origFetchBE = globalThis.fetch;
      globalThis.fetch = async (url, opts = {}) => {
        const u = String(url);
        if (u.includes("scanner.tradingview.com/forex/scan")) {
          return new Response(JSON.stringify({ data: [{ s: "FX_IDC:AUDUSD", d: [0.65020] }] }), { status: 200 });
        }
        if (u.includes("sendMessage") && opts.body) {
          beMessages.push(JSON.parse(opts.body));
          return new Response(JSON.stringify({ ok: true }), { status: 200 });
        }
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      };
      try {
        const waits = [];
        await worker.scheduled(
          {},
          {
            TRADE_LEDGER: kvBE,
            TELEGRAM_BOT_TOKEN: "tok",
            TELEGRAM_CHAT_ID: "8142877259",
            TELEGRAM_WEBHOOK_SECRET: "tg-sec",
          },
          { waitUntil: (p) => waits.push(Promise.resolve(p)) }
        );
        await Promise.all(waits);
        const completedBE = JSON.parse(await kvBE.get("completed_trades"));
        assert.equal(completedBE.length, 1);
        assert.equal(completedBE[0].outcome, "BREAK_EVEN");
        assert.equal(completedBE[0].realized_pips, 2.0);
        assert.equal(completedBE[0].realized_r, 0.09);
        assert.equal(completedBE[0].exit_alert_sent, true);
        const exitMsg = beMessages.find((m) => m.text && m.text.includes("BREAK-EVEN EXIT"));
        assert.ok(exitMsg, `Expected BREAK-EVEN EXIT alert, got: ${JSON.stringify(beMessages)}`);
      } finally {
        globalThis.fetch = origFetchBE;
        globalThis.Date = OrigDateBE;
      }

      // Option A Fast Edge Monitor: Worker cron detects completed 15M >= +28.0p close and sends Columbina Raiden Bot BE action alert immediately
      const OrigDateBeMon = globalThis.Date;
      let monNowMs = Date.parse("2026-12-17T09:32:00Z"); // 09:30 bar still unclosed at 09:32; 09:15 bar closed at 09:30
      globalThis.Date = class extends OrigDateBeMon {
        constructor(...a) { super(a.length ? a[0] : monNowMs); }
        static now() { return monNowMs; }
      };
      const kvBeMon = makeMockKV({
        active_trades: JSON.stringify({
          EURUSD_15M: {
            trade_id: "EUR_EDGE_BE_1",
            pair: "EURUSD",
            direction: "LONG",
            entry: 1.08000,
            stop_loss: 1.07780,
            take_profit: 1.08350,
            sl_pips: 22.0,
            tp_pips: 35.0,
            rr: 1.59,
            pip: 0.0001,
            digits: 5,
            status: "OPEN",
            be_active: false,
            opened_at: "2026-12-17T09:00:00Z",
          },
        }),
        completed_trades: JSON.stringify([]),
      });
      const beActionMsgs = [];
      let yahooBarsPayload = [
        { ts: Math.floor(Date.parse("2026-12-17T09:00:00Z") / 1000), c: 1.08120 }, // +12p
        { ts: Math.floor(Date.parse("2026-12-17T09:30:00Z") / 1000), c: 1.08280 }, // +28p UNCLOSED at 09:32 -> MUST ignore
      ];
      const origFetchBeMon = globalThis.fetch;
      globalThis.fetch = async (url, opts = {}) => {
        const u = String(url);
        if (u.includes("scanner.tradingview.com/forex/scan")) {
          return new Response(JSON.stringify({ data: [{ s: "FX_IDC:EURUSD", d: [1.08260] }] }), { status: 200 });
        }
        if (u.includes("finance.yahoo.com/v8/finance/chart")) {
          return new Response(JSON.stringify({
            chart: { result: [{ timestamp: yahooBarsPayload.map(b => b.ts), indicators: { quote: [{ close: yahooBarsPayload.map(b => b.c) }] } }] },
          }), { status: 200 });
        }
        if (u.includes("sendMessage") && opts.body) {
          beActionMsgs.push(JSON.parse(opts.body));
          return new Response(JSON.stringify({ ok: true }), { status: 200 });
        }
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      };
      try {
        const monEnv = {
          TRADE_LEDGER: kvBeMon,
          TELEGRAM_BOT_TOKEN: "tok",
          TELEGRAM_CHAT_ID: "8142877259",
          TELEGRAM_WEBHOOK_SECRET: "tg-sec",
          WORKER_ADMIN_SECRET: "adm-sec",
        };
        // 1) Only unclosed 09:30 bar is >= +28p -> NO BE action alert yet (and completed +26p also ignored)
        let waits = [];
        await worker.scheduled({}, monEnv, { waitUntil: (p) => waits.push(Promise.resolve(p)) });
        await Promise.all(waits);
        assert.equal(beActionMsgs.length, 0);

        // 2) Completed 09:15 bar closed >= +28.5p -> BE alert fires immediately on Columbina Raiden Bot!
        yahooBarsPayload = [
          { ts: Math.floor(Date.parse("2026-12-17T09:15:00Z") / 1000), c: 1.08285 }, // closed at 09:30 <= 09:32 (+28.5p >= +28.0p)
          { ts: Math.floor(Date.parse("2026-12-17T09:30:00Z") / 1000), c: 1.08290 },
        ];
        waits = [];
        await worker.scheduled({}, monEnv, { waitUntil: (p) => waits.push(Promise.resolve(p)) });
        await Promise.all(waits);
        assert.equal(beActionMsgs.length, 1);
        assert.ok(beActionMsgs[0].text.includes("ACTION: SET BREAK-EVEN (+2.0p)"));
        assert.ok(beActionMsgs[0].text.includes("1.08020"));
        const activeAfterBE = JSON.parse(await kvBeMon.get("active_trades"));
        assert.equal(activeAfterBE.EURUSD_15M.be_active, true);
        assert.equal(activeAfterBE.EURUSD_15M.be_alert_sent, true);
        assert.equal(activeAfterBE.EURUSD_15M.stop_loss, 1.08020);

        // 3) Stale scanner sync with be_active=false must NOT revert KV BE lock or be_alert_sent
        const syncRes = await worker.fetch(
          new Request("https://worker.example.com/", {
            method: "POST",
            headers: { "Content-Type": "application/json", Authorization: "Bearer adm-sec" },
            body: JSON.stringify({
              event: "sync_trades",
              active_trades: {
                EURUSD_15M: { trade_id: "EUR_EDGE_BE_1", pair: "EURUSD", direction: "LONG", entry: 1.08000, stop_loss: 1.07780, status: "OPEN", be_active: false },
              },
              completed_trades: [],
            }),
          }),
          monEnv
        );
        assert.equal(syncRes.status, 200);
        const activeAfterSync = JSON.parse(await kvBeMon.get("active_trades"));
        assert.equal(activeAfterSync.EURUSD_15M.be_active, true);
        assert.equal(activeAfterSync.EURUSD_15M.be_alert_sent, true);
        assert.equal(activeAfterSync.EURUSD_15M.stop_loss, 1.08020);

        // Option B /update & /strategy checks ($2,500 Eval @ -4.80% DD = $2,380 -> Option B A+ Recovery)
        const optBMsgs = [];
        const origFetchOptB = globalThis.fetch;
        globalThis.fetch = async (url, opts = {}) => {
          if (String(url).includes("sendMessage") && opts.body) {
            optBMsgs.push(JSON.parse(opts.body));
          }
          return new Response(JSON.stringify({ ok: true }), { status: 200 });
        };
        try {
          const optBEnv = {
            ...cmdEnv,
            TRADE_LEDGER: makeMockKV({}),
            INITIAL_BALANCE: "2500",
          };
          delete optBEnv.MANUAL_RISK_PCT;
          delete optBEnv.RISK_MODE;
          await worker.fetch(
            new Request("https://worker.example.com/", {
              method: "POST",
              headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
              body: JSON.stringify({ update_id: 901, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: "/update 2380" } }),
            }),
            optBEnv
          );
          await worker.fetch(
            new Request("https://worker.example.com/", {
              method: "POST",
              headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
              body: JSON.stringify({ update_id: 902, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: "/strategy" } }),
            }),
            optBEnv
          );
          const updText = optBMsgs.find((m) => m.text && m.text.includes("MANUAL BALANCE UPDATED")).text;
          assert.ok(updText.includes("Option B Recovery (DD -4.80%)"), `Expected Option B note, got:\n${updText}`);
          assert.ok(updText.includes("A+ CLEAR TREND ONLY"), `Expected A+ badge, got:\n${updText}`);
          assert.ok(updText.includes("1.50% · EVAL_APLUS_RECOVERY"), `Expected EVAL_APLUS_RECOVERY, got:\n${updText}`);
          const stratText = optBMsgs.find((m) => m.text && (m.text.includes("SAFEBOOST") || m.text.includes("SafeBoost 4-Tier Risk"))).text;
          assert.ok(stratText.includes("Option B Recovery"), `Expected Option B in /strategy, got:\n${stratText}`);
          assert.ok(stratText.includes("-2.50%"), `Expected aligned daily cap in /strategy, got:\n${stratText}`);

          // Verify /status & /radar alignment with Option B recovery state (manual balance $2,380 -> DD -4.80%)
          await worker.fetch(
            new Request("https://worker.example.com/", {
              method: "POST",
              headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
              body: JSON.stringify({ update_id: 903, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: "/status" } }),
            }),
            optBEnv
          );
          const statusMsg = optBMsgs.find((m) => m.text && m.text.includes("SYSTEM OPERATIONAL STATUS")).text;
          assert.ok(statusMsg.includes("Option B A+ (1.50% EVAL_APLUS_RECOVERY"), `Expected Option B A+ in /status, got:\n${statusMsg}`);
          assert.ok(statusMsg.includes("Option A Bar-Close BE"), `Expected Option A BE in /status, got:\n${statusMsg}`);
          assert.ok(statusMsg.includes("1:1.59 R:R Base"), `Expected 1:1.59 R:R in /status, got:\n${statusMsg}`);

          await worker.fetch(
            new Request("https://worker.example.com/", {
              method: "POST",
              headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
              body: JSON.stringify({ update_id: 906, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: "/performance" } }),
            }),
            optBEnv
          );
          const perfMsg = optBMsgs.find((m) => m.text && m.text.includes("STRATEGY PERFORMANCE")).text;
          assert.ok(perfMsg.includes("1:1.59 R:R Base") && perfMsg.includes("Option B Recovery"), `Expected aligned /performance metrics, got:\n${perfMsg}`);

          // Verify /radar shows Standby during 15:00 UTC and Armed (A+ Only) / Imminent A+ during 16:00 UTC under Option B DD
          const optBRadarKv = makeMockKV({
            manual_account_equity: "2380",
            ccrs_radar: JSON.stringify({
              guard: "NORMAL",
              updated_epoch: Math.floor(Date.parse("2026-12-16T15:10:00Z") / 1000),
              pairs: { USDCHF: { d: 2.3, threshold: 1.75, corr_blocked: false, htf_ok: true, cooldown: false } },
            }),
          });
          const optBRadarEnv = { ...optBEnv, TRADE_LEDGER: optBRadarKv };
          const origFetchOptBRadar = globalThis.fetch;
          globalThis.fetch = async (url, opts = {}) => {
            const u = String(url);
            if (u.includes("scanner.tradingview.com")) {
              return new Response(JSON.stringify({ data: [{ d: [0.8506, 0.8512, 0.8502, 0.8508, 58, 0.8505, 0.8490, 24] }] }), { status: 200 });
            }
            if (u.includes("query1.finance.yahoo.com") || u.includes("query2.finance.yahoo.com")) {
              return new Response(JSON.stringify({ chart: { result: [{ indicators: { quote: [{ close: Array(25).fill(0.8508), high: Array(25).fill(0.8512), low: Array(25).fill(0.8502) }] } }] } }), { status: 200 });
            }
            if (u.includes("sendMessage") && opts.body) {
              optBMsgs.push(JSON.parse(opts.body));
            }
            return new Response(JSON.stringify({ ok: true }), { status: 200 });
          };
          const OrigDateOptBRadar = globalThis.Date;
          let radTs = Date.parse("2026-12-16T15:13:00Z"); // 15:00 UTC bar (Non-A+ hour)
          globalThis.Date = class extends OrigDateOptBRadar {
            constructor(...a) { super(a.length ? a[0] : radTs); }
            static now() { return radTs; }
          };
          try {
            optBMsgs.length = 0;
            await worker.fetch(
              new Request("https://worker.example.com/", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
                body: JSON.stringify({ update_id: 904, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: "/radar" } }),
              }),
              optBRadarEnv
            );
            const r15 = optBMsgs.find((m) => m.text && m.text.includes("MARKET RADAR")).text;
            assert.ok(r15.includes("Standby</b>") && r15.includes("Option B A+ Only: 07/16 UTC"), `Expected 15:00 UTC Option B Standby, got:\n${r15}`);
            assert.ok(r15.includes("Option B Recovery:</b> Eval DD <code>-4.80%</code>"), `Expected Option B banner in /radar, got:\n${r15}`);

            radTs = Date.parse("2026-12-16T16:13:00Z"); // 16:00 UTC bar (A+ hour!)
            await optBRadarKv.put("ccrs_radar", JSON.stringify({
              guard: "NORMAL",
              updated_epoch: Math.floor(Date.parse("2026-12-16T16:10:00Z") / 1000),
              pairs: { USDCHF: { d: 2.3, threshold: 1.75, corr_blocked: false, htf_ok: true, cooldown: false } },
            }));
            optBMsgs.length = 0;
            await worker.fetch(
              new Request("https://worker.example.com/", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec" },
                body: JSON.stringify({ update_id: 905, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: "/radar" } }),
              }),
              optBRadarEnv
            );
            const r16 = optBMsgs.find((m) => m.text && m.text.includes("MARKET RADAR")).text;
            assert.ok(r16.includes("Imminent A+ Buy"), `Expected Imminent A+ Buy at 16:13 UTC, got:\n${r16}`);
          } finally {
            globalThis.Date = OrigDateOptBRadar;
            globalThis.fetch = origFetchOptBRadar;
          }
        } finally {
          globalThis.fetch = origFetchOptB;
        }
      } finally {
        globalThis.fetch = origFetchBeMon;
        globalThis.Date = OrigDateBeMon;
      }
    } finally {
      globalThis.fetch = origFetchCmds;
    }
  }
  // ── PROP6 Edge Worker Sync Auth & Telegram Command Tests ─────────────────
  {
    const p6Kv = makeMockKV({});
    const p6Env = {
      WORKER_ADMIN_SECRET: "adm-sec-p6",
      TELEGRAM_WEBHOOK_SECRET: "tg-sec-p6",
      TELEGRAM_BOT_TOKEN: "123:abc",
      TELEGRAM_CHAT_ID: "8142877259",
      TELEGRAM_OWNER_ID: "8142877259",
      TRADE_LEDGER: p6Kv,
    };
    const unauthGet = await worker.fetch(new Request("https://worker.example.com/export_prop6"), p6Env);
    assert.strictEqual(unauthGet.status, 401, "/export_prop6 must fail closed without Bearer token");

    const unauthPost = await worker.fetch(
      new Request("https://worker.example.com/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ event: "sync_prop6", prop6_state: { as_of_date: "2026-12-18" } }),
      }),
      p6Env
    );
    assert.strictEqual(unauthPost.status, 401, "sync_prop6 must fail closed without Bearer token");

    const sampleP6 = {
      version: "4.0.0-prop6",
      as_of_date: "2026-12-18",
      execution_mode: "PAPER_AUTO",
      challenge: "1step",
      pace: "standard",
      signals: {
        US500: { rsi2: 92.5, dist_trend_pct: -0.6, state: "FLAT" },
        NAS100: { rsi2: 94.7, dist_trend_pct: -1.2, state: "FLAT" },
        GER40: { rsi2: 79.4, dist_trend_pct: 1.6, state: "FLAT" },
        JPN225: { rsi2: 90.2, dist_trend_pct: -3.4, state: "FLAT" },
        XAUUSD: { dist_trend_pct: -15.1, state: "FLAT" },
        BTCUSD: { close: 45703, sma_trend: 60820, vol30_ann_pct: 83, state: "FLAT" },
      },
      primary_plan_key: "PROP_2500",
      plans: {
        PROP_2500: {
          account_usd: 2500, challenge: "1step", pace: "standard",
          guard_status: "OK_WITHIN_GUARD", total_open_risk_usd: 0, total_open_risk_pct: 0,
          daily_guard_usd: 125, total_dd_limit_usd: 150,
          positions: [{ cfd_name: "US500", active: false, notional_usd: 0, target_wt_pct: 0, hard_sl: 697.07, risk_usd: 0 }],
        },
      },
      account: { init_usd: 2500, equity_usd: 2500, live_equity_usd: 2500, stage: "STEP_1", status: "ACTIVE", total_pnl_pct: 0, max_dd_pct: 0 },
      active_trades: {},
      closed_trades: [],
      stats: { n_closed: 0, wins: 0, losses: 0, win_rate_pct: 0, net_pnl_usd: 0, profit_factor: 0 },
    };

    const syncRes = await worker.fetch(
      new Request("https://worker.example.com/", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: "Bearer adm-sec-p6" },
        body: JSON.stringify({ event: "sync_prop6", prop6_state: sampleP6 }),
      }),
      p6Env
    );
    assert.strictEqual(syncRes.status, 200, "Authorized sync_prop6 should succeed");

    const expRes = await worker.fetch(
      new Request("https://worker.example.com/export_prop6", { headers: { Authorization: "Bearer adm-sec-p6" } }),
      p6Env
    );
    assert.strictEqual(expRes.status, 200);
    const expJson = await expRes.json();
    assert.strictEqual(expJson.prop6_state.as_of_date, "2026-12-18");

    const p6Msgs = [];
    const origFetchP6 = globalThis.fetch;
    globalThis.fetch = async (url, opts = {}) => {
      if (String(url).includes("sendMessage") && opts.body) p6Msgs.push(JSON.parse(opts.body));
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    };
    try {
      for (const cmd of ["/signals", "/plan 2500", "/positions", "/equity", "/rules"]) {
        await worker.fetch(
          new Request("https://worker.example.com/", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec-p6" },
            body: JSON.stringify({ update_id: 950 + p6Msgs.length, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: cmd } }),
          }),
          p6Env
        );
      }
      assert.ok(p6Msgs.some((m) => m.text && m.text.includes("LIVE SIGNALS") && m.text.includes("BTCUSD")));
      assert.ok(p6Msgs.some((m) => m.text && m.text.includes("TRADE PLAN — $2,500")));
      assert.ok(p6Msgs.some((m) => m.text && m.text.includes("OPEN POSITIONS (0)")));
      assert.ok(p6Msgs.some((m) => m.text && m.text.includes("ACCOUNT &amp; CHALLENGE PROGRESS")));
      assert.ok(p6Msgs.some((m) => m.text && m.text.includes("Simple Strategy Rules")));

      // Verify owner can update balance via /equity <amount> and /plan reflects it immediately
      p6Msgs.length = 0;
      await worker.fetch(
        new Request("https://worker.example.com/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec-p6" },
          body: JSON.stringify({ update_id: 970, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: "/equity 10500" } }),
        }),
        p6Env
      );
      await worker.fetch(
        new Request("https://worker.example.com/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "tg-sec-p6" },
          body: JSON.stringify({ update_id: 971, message: { chat: { id: 8142877259, type: "private" }, from: { id: 8142877259 }, text: "/plan" } }),
        }),
        p6Env
      );
      assert.ok(p6Msgs.some((m) => m.text && m.text.includes("ACCOUNT BALANCE UPDATED") && m.text.includes("$10,500.00")));
      assert.ok(p6Msgs.some((m) => m.text && m.text.includes("TRADE PLAN — $10,500")));
    } finally {
      globalThis.fetch = origFetchP6;
    }
  }
  console.log("WORKER_SECURITY_CHECKS_OK");
} finally {
  globalThis.fetch = origFetch;
}

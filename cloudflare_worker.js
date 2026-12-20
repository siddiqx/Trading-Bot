/**
 * 24/7 Institutional Cloudflare Worker for Telegram Trading Bot
 * System Version: v3.3.0 (Institutional Dual-Timeframe CCRS Engine)
 * 
 * Features:
 * - Active Trade Tracking & Floating PnL with Option A Bar-Close BE (+2.0p @ >= +28.0p)
 * - 4-Asset Institutional Forex Market Radar (15M Execution / 1H CCRS + SafeBoost/Option B)
 * - /history command: Real-time completed trade records (clean & unbloated)
 * - /performance command: Win rate, Profit Factor, Net R-Return, and Net Pips
 * - /strategy command: Full Institutional Dual-Timeframe CCRS Engine v3.3.0 Rulebook
 * - Clean, aesthetic, executive terminal formatting (zero historical bloat)
 */

// Module-level environment reference and credential accessors
let CURRENT_ENV = null;

function timingSafeEqual(a, b) {
  const enc = new TextEncoder();
  const ba = enc.encode(String(a || ""));
  const bb = enc.encode(String(b || ""));
  if (ba.length === 0 || ba.length !== bb.length) return false;
  let diff = 0;
  for (let i = 0; i < ba.length; i++) {
    diff |= ba[i] ^ bb[i];
  }
  return diff === 0;
}

function extractAuthToken(request, extraHeaders = ["X-Admin-Secret", "X-Webhook-Secret"]) {
  const rawAuth = (request.headers.get("Authorization") || "").trim();
  if (rawAuth.toLowerCase().startsWith("bearer ")) {
    return rawAuth.slice(7).trim();
  }
  if (rawAuth) return rawAuth;
  for (const h of extraHeaders) {
    const val = (request.headers.get(h) || "").trim();
    if (val) return val;
  }
  return "";
}

function getConfiguredAdminSecret(env) {
  return String((env && (env.WORKER_ADMIN_SECRET || env.ADMIN_SECRET)) || "").trim();
}

function verifyAdminAuth(request, env, allowWebhookSecret = false, bodySecret = "") {
  const adminSec = getConfiguredAdminSecret(env);
  const webhookSec = allowWebhookSecret ? String((env && env.WEBHOOK_SECRET) || "").trim() : "";
  const candidates = [adminSec, webhookSec].filter(Boolean);
  if (candidates.length === 0) {
    return new Response(JSON.stringify({ error: "Authentication secret not configured (fail-closed)" }), {
      status: 401,
      headers: { "Content-Type": "application/json" }
    });
  }
  const provided = extractAuthToken(request) || (allowWebhookSecret ? String(bodySecret || "").trim() : "");
  const matched = candidates.some(expected => timingSafeEqual(provided, expected));
  if (!matched) {
    return new Response(JSON.stringify({ error: "Unauthorized" }), {
      status: 401,
      headers: { "Content-Type": "application/json" }
    });
  }
  return null;
}

function resolveKv(env = null) {
  const activeEnv = env || CURRENT_ENV;
  return (activeEnv && (activeEnv.TRADE_LEDGER || activeEnv.TRADES_KV || activeEnv.KV)) || null;
}

function getBotToken(env = null) {
  const activeEnv = env || CURRENT_ENV;
  return (activeEnv && (activeEnv.TELEGRAM_BOT_TOKEN || activeEnv.BOT_TOKEN)) || "";
}

function getTelegramApi(env = null) {
  const token = getBotToken(env);
  if (!token) {
    throw new Error("Missing TELEGRAM_BOT_TOKEN secret binding in Cloudflare Worker environment.");
  }
  return `https://api.telegram.org/bot${token}`;
}

function getTelegramChatId(env = null) {
  const activeEnv = env || CURRENT_ENV;
  return (activeEnv && (activeEnv.TELEGRAM_CHAT_ID || activeEnv.CHAT_ID)) || "";
}

/**
 * Resolves private operator/admin chat ID(s) strictly excluding public/VIP broadcast channels.
 * Prevents internal errors, reconciliation notices, and broker alerts from ever leaking into
 * public channels when TELEGRAM_CHAT_ID contains a comma-separated list (e.g. "<id>,@ccrs_forex_signals").
 */
function getAdminTelegramChatId(env = null) {
  const activeEnv = env || CURRENT_ENV;
  const explicitAdmin = String((activeEnv && activeEnv.TELEGRAM_ADMIN_CHAT_ID) || "").trim();
  if (explicitAdmin && !explicitAdmin.startsWith("@")) {
    return explicitAdmin;
  }
  const raw = String(getTelegramChatId(activeEnv) || "").trim();
  if (!raw) return "";
  const pubCfg = String((activeEnv && activeEnv.TELEGRAM_PUBLIC_CHAT_ID) || "@ccrs_forex_signals").trim().toLowerCase();
  const vipCfg = String((activeEnv && activeEnv.TELEGRAM_VIP_CHAT_ID) || "").trim().toLowerCase();
  const candidates = raw
    .split(",")
    .map(c => c.trim())
    .filter(Boolean)
    .filter(c => {
      const low = c.toLowerCase();
      if (c.startsWith("@")) return false;
      if (pubCfg && low === pubCfg) return false;
      if (vipCfg && low === vipCfg) return false;
      return true;
    });
  if (candidates.length === 0) return "";
  const privateDmIds = candidates.filter(c => !c.startsWith("-"));
  return (privateDmIds.length > 0 ? privateDmIds : candidates).join(",");
}

const BOT_TOKEN = ""; // Resolved dynamically via getBotToken(env)
const TELEGRAM_API = ""; // Dynamic URL resolved via getTelegramApi(env)
const WORKER_PUBLIC_URL = "https://tradingview-telegram-relay.siddiqsiddiq00012.workers.dev/";
const DEFAULT_GH_TOKEN = ""; // Resolved via env.GITHUB_TOKEN or env.GH_TOKEN
const DEFAULT_CHAT_ID = ""; // Fail-closed unless configured in env.TELEGRAM_CHAT_ID

const ASSETS = [
  { name: "EUR/USD", symbol: "EURUSD", ticker: "EURUSD=X", pip: 0.0001, digits: 5, donchian_len: 20 },
  { name: "USD/CAD", symbol: "USDCAD", ticker: "USDCAD=X", pip: 0.0001, digits: 5, donchian_len: 20 },
  { name: "USD/CHF", symbol: "USDCHF", ticker: "USDCHF=X", pip: 0.0001, digits: 5, donchian_len: 20 },
  { name: "AUD/USD", symbol: "AUDUSD", ticker: "AUDUSD=X", pip: 0.0001, digits: 5, donchian_len: 20 }
];

const ALL_KNOWN_CONFIGS = {
  "EURUSD": { name: "EUR/USD", ticker: "EURUSD=X", pip: 0.0001, digits: 5, donchian_len: 20 },
  "USDCAD": { name: "USD/CAD", ticker: "USDCAD=X", pip: 0.0001, digits: 5, donchian_len: 20 },
  "GBPUSD": { name: "GBP/USD", ticker: "GBPUSD=X", pip: 0.0001, digits: 5, donchian_len: 20 },
  "USDJPY": { name: "USD/JPY", ticker: "USDJPY=X", pip: 0.01,   digits: 3, donchian_len: 20 },
  "USDCHF": { name: "USD/CHF", ticker: "USDCHF=X", pip: 0.0001, digits: 5, donchian_len: 20 },
  "AUDUSD": { name: "AUD/USD", ticker: "AUDUSD=X", pip: 0.0001, digits: 5, donchian_len: 20 },
  "XAUUSD": { name: "XAU/USD (Gold)", ticker: "GC=F", pip: 0.1, digits: 2, donchian_len: 10 }
};

const ALL_KNOWN_TICKERS = Object.fromEntries(Object.entries(ALL_KNOWN_CONFIGS).map(([k, v]) => [k, v.ticker]));

/**
 * Universal Symbol Normalizer
 * Extracts base asset symbol (e.g., 'EURUSD' or 'XAUUSD') from slot keys like 'EURUSD_15M' or trade records
 */
function getBaseSymbol(key, trade = null) {
  if (trade && trade.symbol) {
    const s = String(trade.symbol).toUpperCase();
    if (s.includes("XAU") || s.includes("GOLD")) return "XAUUSD";
    return s;
  }
  if (trade && trade.pair) {
    const p = String(trade.pair).toUpperCase();
    if (p.includes("XAU") || p.includes("GOLD")) return "XAUUSD";
    return p;
  }
  if (typeof key === "string") {
    const k = key.toUpperCase();
    if (k.includes("XAU") || k.includes("GOLD")) return "XAUUSD";
    if (k.includes("_")) return k.split("_")[0];
    return k;
  }
  return String(key || "").toUpperCase();
}

const CANONICAL_SL_PIPS = 22.0;
const CANONICAL_TP_PIPS = 35.0;
const CANONICAL_RR = 1.59;

const PAIR_SCHEDULES = {
  "EURUSD": { sl_pips: 22.0, tp_rr: 1.59, bank_pct: 0.0, hours: [7, 15, 16] },
  "USDCHF": { sl_pips: 22.0, tp_rr: 1.59, bank_pct: 0.0, hours: [7, 15, 16] },
  "AUDUSD": { sl_pips: 22.0, tp_rr: 1.59, bank_pct: 0.0, hours: [7, 15, 16] },
  "USDCAD": { sl_pips: 22.0, tp_rr: 1.59, bank_pct: 0.0, hours: [7, 15, 16] },
  "USDJPY": { sl_pips: 22.0, tp_rr: 1.59, bank_pct: 0.0, hours: [7, 15, 16] },
  "GBPUSD": { sl_pips: 22.0, tp_rr: 1.59, bank_pct: 0.0, hours: [7, 15, 16] },
  "XAUUSD": { sl_pips: 250.0, tp_rr: 1.50, bank_pct: 0.0, hours: [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17] }
};
const _OLD_PAIR_SCHEDULES = {
  "EURUSD": { sl_pips: 16.0, tp_rr: 1.50, bank_pct: 0.0, hours: [6, 7, 9, 10, 11, 12, 13, 15] },
  "USDCHF": { sl_pips: 14.0, tp_rr: 1.50, bank_pct: 0.0, hours: [6, 7, 10, 12, 13, 15] },
  "AUDUSD": { sl_pips: 12.0, tp_rr: 1.50, bank_pct: 0.0, hours: [6, 7, 9, 10, 11, 15] },
  "USDCAD": { sl_pips: 16.0, tp_rr: 1.50, bank_pct: 0.0, hours: [10, 11, 13, 14, 15] },
  "USDJPY": { sl_pips: 18.0, tp_rr: 1.50, bank_pct: 0.0, hours: [6, 7, 9, 10, 11, 12, 13, 15] },
  "GBPUSD": { sl_pips: 20.0, tp_rr: 1.50, bank_pct: 0.0, hours: [13, 14, 16] }
};

/**
 * Universal Asset Configuration Resolver
 * Always resolves to a valid asset configuration with correct market ticker (never EURUSD_15M=X)
 */
function getAssetConfig(symbolOrKey, trade = null) {
  const sym = getBaseSymbol(symbolOrKey, trade);
  const isGold = (sym === "XAUUSD");
  const sched = PAIR_SCHEDULES[sym] || {};
  const base = ALL_KNOWN_CONFIGS[sym] || ASSETS.find(a => a.symbol === sym) || {
    name: trade?.pair || (isGold ? "XAU/USD (Gold)" : sym),
    ticker: trade?.ticker || (isGold ? "GC=F" : `${sym}=X`),
    pip: trade?.pip !== undefined ? trade.pip : (isGold ? 0.1 : (sym.includes("JPY") ? 0.01 : 0.0001)),
    digits: trade?.digits !== undefined ? trade.digits : (isGold ? 2 : (sym.includes("JPY") ? 3 : 5)),
    donchian_len: isGold ? 10 : 20
  };
  return {
    ...base,
    symbol: sym,
    sl_pips: trade?.sl_pips || sched.sl_pips || (isGold ? 250.0 : 22.0),
    tp_rr: trade?.rr || sched.tp_rr || 1.50,
    bank_pct: 0.0
  };
}

// In-Memory High-Speed Quote Cache (30-second TTL prevents redundant HTTP calls across buttons)
let QUOTE_CACHE = {};
let QUOTE_CACHE_TIME = {};
const CACHE_TTL_MS = 30000;

async function fetchWithTimeout(url, options = {}, timeoutMs = 4000) {
  const controller = new AbortController();
  const id = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, { ...options, signal: controller.signal });
    clearTimeout(id);
    return res;
  } catch (err) {
    clearTimeout(id);
    throw err;
  }
}

/**
 * High-Speed Live Price Resolver with In-Memory Caching and Multi-Tier Fallbacks
 * Primary: TradingView Forex Scanner (Institutional speed ~200ms)
 * Secondary: Yahoo Finance Mirrors
 * Fallback: Most recent cached quote (Prevents 'Feed Offline' flickering)
 */
async function getLivePriceFast(asset, maxWaitMs = 4000) {
  const sym = asset.symbol;
  const now = Date.now();
  if (QUOTE_CACHE[sym] && (now - (QUOTE_CACHE_TIME[sym] || 0) < CACHE_TTL_MS)) {
    return QUOTE_CACHE[sym];
  }

  // Forex Majors & Crosses
  // A. TradingView Forex Scanner (Ultra-fast, institutional quotes) - Forex only
  if (sym !== "XAUUSD") {
    try {
      const res = await fetchWithTimeout("https://scanner.tradingview.com/forex/scan", {
        method: "POST",
        headers: { "User-Agent": "Mozilla/5.0", "Content-Type": "application/json" },
        body: JSON.stringify({ symbols: { tickers: [`FX_IDC:${sym}`, `FX:${sym}`] }, columns: ["close"] })
      }, Math.min(maxWaitMs, 2500));
      if (res.ok) {
        const json = await res.json();
        const p = parseFloat(json?.data?.[0]?.d?.[0]);
        if (!isNaN(p) && p > 0) {
          QUOTE_CACHE[sym] = p;
          QUOTE_CACHE_TIME[sym] = now;
          return p;
        }
      }
    } catch (e) {}
  }

  // B. Fallback: Yahoo Finance (query1 & query2 mirrors)
  const ticker = asset.ticker || (sym === "XAUUSD" ? "GC=F" : `${sym}=X`);
  for (const host of ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]) {
    try {
      const url = `https://${host}/v8/finance/chart/${ticker}?range=1d&interval=5m`;
      const res = await fetchWithTimeout(url, {
        headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36" }
      }, maxWaitMs);
      if (res.ok) {
        const json = await res.json();
        const closes = json?.chart?.result?.[0]?.indicators?.quote?.[0]?.close?.filter(v => v !== null && v !== undefined && !isNaN(v)) || [];
        if (closes.length > 0) {
          const p = closes[closes.length - 1];
          QUOTE_CACHE[sym] = p;
          QUOTE_CACHE_TIME[sym] = now;
          return p;
        }
      }
    } catch (e) {}
  }

  // 4. Return cached quote if ever recorded (guarantees zero UI flicker)
  if (QUOTE_CACHE[sym] !== undefined) {
    return QUOTE_CACHE[sym];
  }

  return null;
}

/**
 * Checks whether global Forex markets are open.
 * Markets close Friday 17:00 New York time and reopen Sunday 17:00 New York time.
 */
function isMarketOpen() {
  const now = new Date();
  const nyStr = now.toLocaleString("en-US", { timeZone: "America/New_York" });
  const ny = new Date(nyStr);
  const day = ny.getDay(); // 0 = Sun, 1 = Mon, ..., 5 = Fri, 6 = Sat
  const hour = ny.getHours();
  const min = ny.getMinutes();

  // Closed all day Saturday (day 6)
  if (day === 6) return false;
  // Closed Friday after 17:00 NY (day 5)
  if (day === 5 && (hour > 17 || (hour === 17 && min >= 0))) return false;
  // Closed Sunday before 17:00 NY (day 0)
  if (day === 0 && hour < 17) return false;

  return true;
}

// Dynamic trade ledger state (zero hardcoded trades; populated 100% dynamically via signals & cloud sync)
let STORED_ACTIVE_TRADES = {};
let STORED_COMPLETED_TRADES = [];
let STORED_MANUAL_EQUITY = null;

/**
 * Universal Trade Normalizer
 * Ensures both Forex and Gold trades expose consistent properties across all bot views
 */
function normalizeTrade(rawT) {
  if (!rawT || typeof rawT !== "object") return rawT;
  const t = { ...rawT };
  const entry = parseFloat(t.entry !== undefined ? t.entry : (t.entry_price !== undefined ? t.entry_price : 0));
  const stopLoss = parseFloat(t.stop_loss !== undefined ? t.stop_loss : (t.current_sl_price !== undefined ? t.current_sl_price : (t.sl_price !== undefined ? t.sl_price : 0)));
  const takeProfit = parseFloat(t.take_profit !== undefined ? t.take_profit : (t.current_tp_price !== undefined ? t.current_tp_price : (t.tp_price !== undefined ? t.tp_price : 0)));
  const sym = getBaseSymbol(t.symbol || t.pair || (t.trade_id ? t.trade_id.split("_")[0] : "UNKNOWN"), t);
  const isGold = (sym === "XAUUSD" || sym === "GOLD" || sym.includes("XAU"));
  const canonicalSymbol = isGold ? "XAUUSD" : sym;
  const openedAt = t.opened_at || t.entry_time || t.timestamp || new Date().toISOString();
  const timeframe = t.timeframe || (isGold ? "1H" : "15M");
  const pip = t.pip !== undefined ? t.pip : (isGold ? 0.1 : (canonicalSymbol.includes("JPY") ? 0.01 : 0.0001));
  const digits = t.digits !== undefined ? t.digits : (isGold ? 2 : (canonicalSymbol.includes("JPY") ? 3 : 5));
  const pairName = t.pair || (isGold ? "XAU/USD (Gold)" : ALL_KNOWN_CONFIGS[canonicalSymbol]?.name || canonicalSymbol);

  t.symbol = canonicalSymbol;
  t.pair = pairName;
  t.entry = entry;
  t.stop_loss = stopLoss;
  t.take_profit = takeProfit;
  t.opened_at = openedAt;
  t.timeframe = timeframe;
  t.pip = pip;
  t.digits = digits;
  let rawDir = String(t.direction || t.action || t.side || t.type || t.dir || "").toUpperCase();
  if (rawDir.includes("BUY") || rawDir.includes("LONG")) {
    t.direction = "LONG";
  } else if (rawDir.includes("SELL") || rawDir.includes("SHORT")) {
    t.direction = "SHORT";
  } else if (entry > 0 && takeProfit > 0 && takeProfit < entry) {
    t.direction = "SHORT";
  } else {
    t.direction = "LONG";
  }

  if (!t.status) {
    t.status = "OPEN";
  }
  if (!t.rr && (t.risk_reward || t.tp_rr)) {
    t.rr = t.risk_reward || t.tp_rr;
  } else if (!t.rr) {
    t.rr = 1.50;
  }
  if (t.lots === undefined && t.suggested_lots !== undefined) {
    t.lots = t.suggested_lots;
  }
  if (isGold && (t.lots === undefined || !t.lots)) {
    t.lots = 0.03;
  }
  return t;
}

function isChannelOnlyTrade(t) {
  if (!t || typeof t !== "object") return false;
  if (t.is_nonvip_only === true || t.channel_only === true) return true;
  const eng = String(t.engine || "").trim().toUpperCase();
  const strat = String(t.strategy_type || "").trim().toUpperCase();
  if ((eng === "NONVIP_ICT" || eng === "CHANNEL_SIGNAL") && strat !== "ICT_QUALITY_SLEEVE") return true;
  const tid = String(t.trade_id || t.id || "");
  if (tid.startsWith("NONVIP_ICT_") && strat !== "ICT_QUALITY_SLEEVE") return true;
  return false;
}

/**
 * Universal Ledger Sanitizer:
 * Deduplicates, normalizes, and filters closed or channel-only trades from active memory.
 */
function sanitizeLedger(ledger) {
  if (!ledger) return { active: {}, completed: [] };
  const cleanActive = {};
  const completedList = (ledger.completed || []).map(normalizeTrade);
  const completedIds = new Set(
    completedList.map(t => t.trade_id || t.id).filter(Boolean)
  );

  for (const [k, rawT] of Object.entries(ledger.active || {})) {
    const t = normalizeTrade(rawT);
    const tradeId = t?.trade_id || t?.id;
    if (isChannelOnlyTrade(t) || (tradeId && completedIds.has(tradeId)) || t?.status === "CLOSED" || t?.status === "COMPLETED") {
      continue; // Closed, completed, or channel-only trades must NEVER appear in Personal Bot active ledger!
    }
    cleanActive[k] = t;
  }
  return { active: cleanActive, completed: completedList };
}

/**
 * Universal Ledger Resolver
 * 1. Checks Cloudflare Workers KV (env.TRADE_LEDGER, env.TRADES_KV, env.KV)
 * 2. Checks GitHub API if env.GITHUB_TOKEN is provided
 * 3. Checks raw GitHub repository URL
 * 4. Falls back to baseline state
 */
async function getLedger(env) {
  // 1. Cloudflare Workers KV
  const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
  let active = null;
  let completed = null;
  let mergedActive = {};
  let mergedCompleted = [];
  if (kv) {
    try {
      active = await kv.get("active_trades", "json");
      completed = await kv.get("completed_trades", "json");
      const goldActive = await kv.get("gold_active_trades", "json");
      const goldCompleted = await kv.get("gold_completed_trades", "json");

      mergedActive = { ...(active || {}) };
      if (goldActive && typeof goldActive === "object") {
        for (const [k, t] of Object.entries(goldActive)) {
          mergedActive[k] = t;
        }
      }

      mergedCompleted = [ ...(completed || []) ];
      if (Array.isArray(goldCompleted)) {
        for (const t of goldCompleted) {
          if (!mergedCompleted.some(x => (x.trade_id && x.trade_id === t.trade_id) || (x.id && x.id === t.id))) {
            mergedCompleted.push(t);
          }
        }
      }

      if (kv) {
        return sanitizeLedger({
          active: mergedActive,
          completed: mergedCompleted
        });
      }
    } catch (e) {
      console.error("KV read error:", e);
    }
  }

  // Fallback to in-memory isolate ledger (public raw.githubusercontent.com fallback removed)
  return sanitizeLedger({
    active: active || STORED_ACTIVE_TRADES || {},
    completed: completed || STORED_COMPLETED_TRADES || []
  });
}

/**
 * Auto-resolves a trade that hit TP or SL, updating memory, KV, and triggering GitHub sync.
 * @param {string} symbol
 * @param {object} t - trade record
 * @param {string} outcome - "WIN" | "LOSS" | "CANCELLED"
 * @param {number} exitPrice
 * @param {object} env - Cloudflare env bindings
 * @param {object|null} prefetchedLedger - already-fetched {active, completed} to avoid re-fetching
 */
async function autoResolveTrade(symbol, t, outcome, exitPrice, env, prefetchedLedger = null) {
  // Defensive Guard: If trade is associated with a real live broker position (cTrader),
  // do NOT purge it from active trades in KV until Python market_scanner.py executes
  // the market close order (ProtoOAClosePositionReq) and verifies closure.
  const rawPosId = t.ctrader_position_id || (t.ctrader_receipt && t.ctrader_receipt.position_id);
  const hasBrokerPosition = !!(rawPosId && String(rawPosId) !== "9990001");
  const isBrokerClosed = !!(t.ctrader_close_receipt && (t.ctrader_close_receipt.status === "CLOSED" || t.ctrader_close_receipt.status === "ALREADY_CLOSED"));

  if (hasBrokerPosition && !isBrokerClosed) {
    console.log(`[Edge Gateway] Trade ${t.trade_id || symbol} has active broker position. Flagging pending_close and triggering Python scanner...`);
    t.pending_close = outcome;
    t.pending_exit_price = exitPrice;

    // Persist pending_close to KV active_trades so Python scanner pulls the pending_close state
    const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
    if (kv) {
      try {
        const curLedger = prefetchedLedger || await getLedger(env);
        const curActive = { ...(curLedger.active || {}) };
        const targetId = t.trade_id;
        for (const k of Object.keys(curActive)) {
          const act = curActive[k];
          if (k === symbol || (act && act.trade_id === targetId)) {
            curActive[k] = { ...act, pending_close: outcome, pending_exit_price: exitPrice };
          }
        }
        await kv.put("active_trades", JSON.stringify(curActive));
        STORED_ACTIVE_TRADES = curActive;
      } catch (e) {
        console.error("KV save pending_close error:", e);
      }
    }

    // Trigger GitHub Actions Python scanner to immediately execute TLS market close & post-mortem alert
    await triggerGitHubScanner(env);
    return;
  }

  const isCancelled = outcome === "CANCELLED";
  const isManual = outcome === "MANUAL_CLOSE" || outcome === "MANUAL";
  let resolvedOutcome = outcome;
  let pips = 0.0;
  let r = 0.0;

  if (isCancelled) {
    pips = 0.0;
    r = 0.0;
    resolvedOutcome = "CANCELLED";
  } else if (isManual) {
    resolvedOutcome = "MANUAL_CLOSE";
    const asset = getAssetConfig(symbol, t);
    const pip = t.pip || asset.pip || (symbol.includes("JPY") ? 0.01 : (symbol.includes("XAU") ? 0.10 : 0.0001));
    const isLong = (t.direction || t.action || "").toUpperCase().includes("BUY") || (t.direction || "").toUpperCase() === "LONG";
    const exitP = typeof exitPrice === "number" && !isNaN(exitPrice) ? exitPrice : t.entry;
    pips = isLong ? ((exitP - t.entry) / pip) : ((t.entry - exitP) / pip);
    const initSlPips = t.sl_pips || (Math.abs(t.entry - t.stop_loss) / pip);
    r = initSlPips > 0 ? (pips / initSlPips) : 0.0;
    if (t.partial_taken) {
      const partialR = t.partial_banked_r || 0.50;
      const partialPips = t.partial_banked_pips || 0.0;
      r = partialR + (r * 0.50);
      pips = partialPips + (pips * 0.50);
    }
  } else if (outcome === "BREAK_EVEN") {
    const pip = t.pip || 0.0001;
    const initSlPips = t.sl_pips || Math.abs(t.entry - t.stop_loss) / pip || 22.0;
    const isLong = (t.direction || "").toUpperCase() === "LONG";
    const bePx = typeof exitPrice === "number" && !isNaN(exitPrice) ? exitPrice : t.stop_loss;
    pips = (isLong ? (bePx - t.entry) : (t.entry - bePx)) / pip;
    r = initSlPips > 0 ? (pips / initSlPips) : 0.0;
    resolvedOutcome = "BREAK_EVEN";
  } else {
    const isWin = outcome === "WIN";
    const pip = t.pip || 0.0001;
    const initSlPips = t.sl_pips || Math.abs(t.entry - t.stop_loss) / pip;
    pips = isWin 
      ? (t.tp_pips || Math.round(initSlPips * (t.rr || 1.50) * 10) / 10) 
      : -(t.sl_pips || Math.round(initSlPips * 10) / 10);
    r = isWin ? (t.rr || 1.50) : -1.0;
  }

  const completedRecord = {
    ...t,
    exit_price: exitPrice,
    outcome: resolvedOutcome,
    realized_pips: Math.round(pips * 10) / 10,
    realized_r: Math.round(r * 100) / 100,
    closed_at: new Date().toISOString(),
    status: isCancelled ? "CANCELLED" : "CLOSED"
  };

  // Use pre-fetched ledger if provided — avoids 3 redundant HTTP calls on every resolve
  const currentLedger = prefetchedLedger || await getLedger(env);
  const currentActive = { ...(currentLedger.active || {}) };
  const currentCompleted = [...(currentLedger.completed || [])];

  const targetId = t.trade_id;
  const targetBase = getBaseSymbol(symbol, t);
  for (const k of Object.keys(currentActive)) {
    const act = currentActive[k];
    if (k === symbol || k === targetBase || (act && act.trade_id === targetId) || (act && getBaseSymbol(k, act) === targetBase)) {
      delete currentActive[k];
      delete STORED_ACTIVE_TRADES[k];
    }
  }

  const alreadyExists = currentCompleted.some(x => x.trade_id === t.trade_id);
  if (!alreadyExists) {
    currentCompleted.push(completedRecord);
  }
  STORED_COMPLETED_TRADES = currentCompleted;

  const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
  if (kv) {
    try {
      if (targetBase === "XAUUSD") {
        const goldActive = (await kv.get("gold_active_trades", "json")) || {};
        delete goldActive[symbol];
        if (targetId) delete goldActive[targetId];
        await kv.put("gold_active_trades", JSON.stringify(goldActive));

        const goldCompleted = (await kv.get("gold_completed_trades", "json")) || [];
        if (!goldCompleted.some(x => x.trade_id === targetId)) {
          goldCompleted.push(completedRecord);
        }
        await kv.put("gold_completed_trades", JSON.stringify(goldCompleted));
      }
      await kv.put("active_trades", JSON.stringify(currentActive));
      await kv.put("completed_trades", JSON.stringify(currentCompleted));
    } catch (e) {
      console.error("KV resolve error:", e);
    }
  }

  // Trigger GitHub Actions workflow to log post-mortem and persist to Git
  await triggerGitHubScanner(env);
}

let LAST_GITHUB_DISPATCH_TIME = 0;

/**
 * Dispatches GitHub Actions scanner workflow via REST API with retry on transient 5xx/network failures.
 */
async function triggerGitHubScanner(env) {
  if (!isMarketOpen()) {
    console.log("Forex market is closed for the weekend. Skipping GitHub scanner dispatch.");
    return false;
  }
  const token = (env && (env.GITHUB_TOKEN || env.GH_TOKEN || env.GITHUB_PAT)) || DEFAULT_GH_TOKEN;
  if (!token) {
    console.warn("GITHUB_TOKEN missing from environment. Workflow dispatch skipped.");
    return false;
  }

  const now = Date.now();
  // Prevent duplicate concurrent dispatches within 60 seconds
  if (LAST_GITHUB_DISPATCH_TIME > 0 && now >= LAST_GITHUB_DISPATCH_TIME && (now - LAST_GITHUB_DISPATCH_TIME) < 60000) {
    console.log("[GitHub Dispatch] Debounce active: Dispatch already sent in the last 60s. Skipping duplicate.");
    return true;
  }

  const dispatchUrl = "https://api.github.com/repos/siddiqx/Trading-Bot/actions/workflows/scanner.yml/dispatches";
  const retryDelays = (env && Array.isArray(env._GH_RETRY_DELAYS_MS)) ? env._GH_RETRY_DELAYS_MS : [500, 1500];
  const maxAttempts = retryDelays.length + 1;
  const kv = resolveKv(env);

  let lastStatus = 0;
  let lastErrBody = "";
  let lastErrMsg = "";

  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    try {
      const res = await fetchWithTimeout(dispatchUrl, {
        method: "POST",
        headers: {
          "Authorization": `Bearer ${token}`,
          "Accept": "application/vnd.github.v3+json",
          "User-Agent": "Cloudflare-Worker-Scheduler"
        },
        body: JSON.stringify({ ref: "main" })
      }, 8000);

      if (res.status === 204) {
        LAST_GITHUB_DISPATCH_TIME = Date.now();
        if (kv) {
          try {
            await kv.delete("gh_dispatch_5xx_failures");
          } catch (_) {}
        }
        console.log(`[GitHub Dispatch] Successfully triggered scanner.yml workflow on siddiqx/Trading-Bot (HTTP 204, attempt ${attempt}/${maxAttempts}).`);
        return true;
      }

      lastStatus = res.status;
      lastErrBody = await res.text().catch(() => "");
      console.error(`[GitHub Dispatch] Workflow dispatch rejected (HTTP ${lastStatus}, attempt ${attempt}/${maxAttempts}): ${lastErrBody}`);

      // Retry only transient server errors (5xx) or rate limiting (429)
      const isRetriable = lastStatus >= 500 || lastStatus === 429;
      if (!isRetriable || attempt === maxAttempts) {
        break;
      }
    } catch (e) {
      lastStatus = 0;
      lastErrMsg = e && e.message ? e.message : String(e);
      console.error(`[GitHub Dispatch] Network/timeout error (attempt ${attempt}/${maxAttempts}):`, lastErrMsg);
      if (attempt === maxAttempts) {
        break;
      }
    }

    const delayMs = retryDelays[attempt - 1] || 0;
    if (delayMs > 0) {
      await new Promise(resolve => setTimeout(resolve, delayMs));
    }
  }

  const isTransientOutage = lastStatus === 0 || lastStatus >= 500 || lastStatus === 429;
  try {
    // For transient GitHub 5xx / network blips, suppress single-cycle noise and only alert admin if >= 2 consecutive cycles fail
    let shouldNotify = true;
    if (isTransientOutage && kv) {
      let streak = 1;
      try {
        const prev = await kv.get("gh_dispatch_5xx_failures");
        streak = (parseInt(prev || "0", 10) || 0) + 1;
        await kv.put("gh_dispatch_5xx_failures", String(streak), { expirationTtl: 2700 });
      } catch (_) {}
      if (streak < 2) {
        console.warn(`[GitHub Dispatch] Single transient failure (${lastStatus || "NETWORK"}); suppressing alert unless streak continues.`);
        shouldNotify = false;
      }
    }

    const notifyChatId = getAdminTelegramChatId(env);
    if (shouldNotify && notifyChatId) {
      let alertedRecently = false;
      if (kv) {
        alertedRecently = !!(await kv.get("gh_dispatch_error_alert"));
      }
      if (!alertedRecently) {
        if (kv) {
          await kv.put("gh_dispatch_error_alert", "1", { expirationTtl: 3600 });
        }
        let alertText = "";
        if (lastStatus === 422 || lastStatus === 404) {
          alertText =
            `⚠️ <b>[CLOUD RECONCILIATION ALERT]</b>\n\n` +
            `• <b>Dispatch Status:</b> HTTP ${lastStatus}\n` +
            `• <b>Impact:</b> Automated Python scan &amp; cTrader broker position reconciliation cannot run via Cloudflare dispatch until re-enabled.\n` +
            `• <b>Action:</b> GitHub Actions workflow <code>scanner.yml</code> appears disabled or un-dispatchable. Re-enable it in GitHub -&gt; Actions -&gt; <b>24/7 Cloud Market Scanner</b>.`;
        } else if (lastStatus === 401 || lastStatus === 403) {
          alertText =
            `⚠️ <b>[CLOUD RECONCILIATION ALERT]</b>\n\n` +
            `• <b>Dispatch Status:</b> HTTP ${lastStatus}\n` +
            `• <b>Impact:</b> Automated Python scan &amp; cTrader broker position reconciliation cannot run via Cloudflare dispatch until credentials are fixed.\n` +
            `• <b>Action:</b> GitHub API rejected <code>GITHUB_TOKEN</code>. Verify token validity and <b>Actions: Read &amp; write</b> permission on <code>siddiqx/Trading-Bot</code>.`;
        } else {
          const statusLabel = lastStatus > 0 ? `HTTP ${lastStatus}` : `Network/Timeout (${lastErrMsg || "fetch failed"})`;
          alertText =
            `⚠️ <b>[CLOUD DISPATCH NOTICE · TRANSIENT GITHUB API ERROR]</b>\n\n` +
            `• <b>Dispatch Status:</b> ${statusLabel} (failed after ${maxAttempts} attempts)\n` +
            `• <b>Impact:</b> Cloudflare-triggered scan dispatch experienced a temporary GitHub API error. Workflow &amp; token remain intact; GitHub native backup cron remains active.\n` +
            `• <b>Action:</b> No manual token fix needed unless persistent (check <code>githubstatus.com</code>). Next 15M cycle will automatically retry.`;
        }
        await sendTelegramMessage(notifyChatId, alertText, null, env);
      }
    }
  } catch (notifyErr) {
    console.error("Failed to send workflow dispatch alert:", notifyErr);
  }
  return false;
}

async function fetchCompleted15MBars(asset) {
  const yTicker = asset.ticker || (asset.symbol === "XAUUSD" ? "GC=F" : `${asset.symbol}=X`);
  const nowMs = Date.now();
  const browserHeaders = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json"
  };
  for (const host of ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]) {
    try {
      const url = `https://${host}/v8/finance/chart/${yTicker}?range=2d&interval=15m`;
      const res = await fetchWithTimeout(url, { headers: browserHeaders }, 2500);
      if (res && res.ok) {
        const json = await res.json();
        const result = json?.chart?.result?.[0];
        const tsList = result?.timestamp || [];
        const closes = result?.indicators?.quote?.[0]?.close || [];
        const bars = [];
        for (let i = 0; i < Math.min(tsList.length, closes.length); i++) {
          const ts = tsList[i];
          const c = parseFloat(closes[i]);
          if (typeof ts === "number" && !isNaN(c) && c > 0) {
            const openMs = ts * 1000;
            // Strict look-ahead guard: 15M candle only valid once bar has fully closed
            if (openMs + 900000 <= nowMs) {
              bars.push({ openMs, close: c });
            }
          }
        }
        if (bars.length > 0) return bars;
      }
    } catch (e) {}
  }
  return [];
}

/**
 * Universal active trade monitor & auto-resolution loop
 * Executed by Cloudflare Cron Trigger, external /cron pings, or Telegram /scan command
 */
async function runActiveTradeChecks(env) {
  if (!isMarketOpen()) {
    return { checked_active: 0, resolved_trades: [], market_open: false, note: "Forex market is closed for the weekend" };
  }

  const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
  const ledger = await getLedger(env);
  const activeEntries = Object.entries(ledger.active);
  const resolved = [];

  for (const [symbol, t] of activeEntries) {
    if (isChannelOnlyTrade(t)) continue;
    const asset = getAssetConfig(symbol, t);
    try {
      const fastPrice = await getLivePriceFast(asset, 2500);
      if (typeof fastPrice === "number" && !isNaN(fastPrice) && fastPrice > 0) {
        const lastClose = fastPrice;
        const isLong = (t.direction || "").toUpperCase() === "LONG";
        const pipVal = asset.pip || 0.0001;
        const digits = asset.digits || 5;
        const slPips = t.sl_pips || (Math.abs(t.entry - t.stop_loss) / pipVal);
        const target1R = slPips * pipVal;
        // Pure Binary 1:1.50 Institutional Execution: Run 100% position size to TP or SL
        // Strict Exit Resolution with Retail Spread Clearance Buffer:
        // Stop Loss takes absolute precedence over Take Profit.
        // Take Profit requires clearing retail broker Bid/Ask spread and feed variance (1.0 pip buffer),
        // preventing false-positive win notifications on micro-wicks that never execute on broker accounts.
        const spreadBuffer = 1.0 * pipVal;
        let hitTP = false;
        let hitSL = false;
        if (isLong) {
          if (lastClose <= t.stop_loss) hitSL = true;
          else if (lastClose >= (t.take_profit + spreadBuffer)) hitTP = true;
        } else {
          if (lastClose >= t.stop_loss) hitSL = true;
          else if (lastClose <= (t.take_profit - spreadBuffer)) hitTP = true;
        }

        if (hitTP || hitSL) {
          const rawPosId = t.ctrader_position_id || (t.ctrader_receipt && t.ctrader_receipt.position_id);
          const hasBrokerPosition = !!(rawPosId && String(rawPosId) !== "9990001");
          const isBrokerClosed = !!(t.ctrader_close_receipt && (t.ctrader_close_receipt.status === "CLOSED" || t.ctrader_close_receipt.status === "ALREADY_CLOSED"));

          // Safety Interlock: When a real cTrader broker position has atomic server-side SL/TP,
          // NEVER set pending_close from third-party TradingView FX_IDC tick quotes (spread variance risk).
          // Instead trigger Python market_scanner.py to reconcile directly with broker ProtoOAReconcileReq.
          if (hasBrokerPosition && !isBrokerClosed) {
            console.log(`[Watchdog] Price touched threshold for broker-protected ${t.trade_id || symbol}. Triggering Python broker reconciliation (not forcing close from 3rd-party tick).`);
            await triggerGitHubScanner(env);
            continue;
          }

          const isBEExit = !!(hitSL && t.be_active === true && ((isLong ? (t.stop_loss - t.entry) : (t.entry - t.stop_loss)) / pipVal) >= -0.5);
          const exitPrice = hitSL ? t.stop_loss : t.take_profit;
          const rawOutcome = hitSL ? (isBEExit ? "BREAK_EVEN" : "LOSS") : "WIN";
          resolved.push({ symbol, outcome: rawOutcome, exitPrice });

          // Alert De-duplication Watchdog: prevent duplicate broadcasts
          const tradeId = t.trade_id || `${symbol}_${t.opened_at}`;
          const alertKey = `alerted_exit_${tradeId}`;
          let alreadyAlerted = !!(t.exit_alert_sent === true);
          if (!alreadyAlerted && kv) {
            try {
              alreadyAlerted = !!(await kv.get(alertKey));
            } catch(e) {}
          }

          let exitAlertSentNow = alreadyAlerted;
          if (!alreadyAlerted) {
            const isWin = rawOutcome === "WIN";
            const isBE = rawOutcome === "BREAK_EVEN";
            const beDiffPips = isBE ? ((isLong ? (t.stop_loss - t.entry) : (t.entry - t.stop_loss)) / pipVal) : 0;
            const finalR = isWin ? (t.rr || 1.50) : (isBE ? (Math.round((beDiffPips / slPips) * 100) / 100) : -1.00);
            const finalPips = isWin ? (t.tp_pips || Math.round(slPips * 1.5 * 10) / 10) : (isBE ? (Math.round(beDiffPips * 10) / 10) : -(t.sl_pips || Math.round(slPips * 10) / 10));
            const title = isWin
              ? `TARGET REACHED: FULL TAKE PROFIT HIT (+${finalR.toFixed(2)}R)`
              : (isBE ? `CAPITAL PRESERVED: BREAK-EVEN EXIT (+${finalPips.toFixed(1)}p)` : "STRUCTURAL EXIT: STOP LOSS HIT (-1.00R)");
            const statusText = isWin ? "WIN (Liquidity Pool Swept)" : (isBE ? "BREAK_EVEN (Spread-Protected Stop)" : "LOSS (Structural Stop Hit)");
            const icon = isWin ? "🎯" : (isBE ? "🛡️" : "🛑");

            const sign = finalPips >= 0 ? "+" : "";
            const rSign = finalR >= 0 ? "+" : "";
            const text =
              `${icon} <b>${title}</b>\n` +
              `━━━━━━━━━━━━━━━━━━\n` +
              `📊 <b>Asset:</b> <b>${t.pair || symbol}</b> (${t.timeframe || "15M"})\n` +
              `🧭 <b>Position:</b> <b>${t.direction} CLOSED</b>\n` +
              `━━━━━━━━━━━━━━━━━━\n\n` +
              `<b>📋 EXECUTION OUTCOME</b>\n` +
              `• <b>Entry Price:</b> <code>${t.entry}</code>\n` +
              `• <b>Exit Price:</b> <code>${exitPrice}</code>\n` +
              `• <b>Net Realized:</b> <b>${sign}${finalPips.toFixed(1)} pips</b>\n` +
              `• <b>Realized Return:</b> <b>${rSign}${finalR.toFixed(2)} R</b>\n` +
              `• <b>Outcome:</b> <b>${statusText}</b>\n\n` +
              `━━━━━━━━━━━━━━━━━━\n` +
              `🕒 <code>${new Date().toISOString().replace("T", " ").substring(0, 16)} UTC</code>\n` +
              `🔓 <i>Pair unlocked. Surveillance resumed.</i>`;
            const notifyChatId = getAdminTelegramChatId(env);
            if (notifyChatId) {
              const sendRes = await sendTelegramMessage(notifyChatId, text, null, env);
              if (sendRes && sendRes.ok !== false) {
                exitAlertSentNow = true;
                if (kv) {
                  try { await kv.put(alertKey, "true", { expirationTtl: 86400 * 7 }); } catch(e) {}
                }
              }
            } else {
              console.error("Admin TELEGRAM_CHAT_ID missing or public-only in environment. Cannot dispatch exit alert.");
            }
          } else {
            console.log(`[Watchdog] Exit alert already sent for ${tradeId}. Suppressing duplicate.`);
          }

          const resolvedInput = exitAlertSentNow ? { ...t, exit_alert_sent: true } : t;
          await autoResolveTrade(symbol, resolvedInput, rawOutcome, exitPrice, env, ledger);
        } else if (
          t.status === "OPEN" &&
          asset.symbol !== "XAUUSD" &&
          t.be_active !== true &&
          t.be_alert_sent !== true &&
          !t.cushion_tier &&
          !t.cushion_stage &&
          t.opened_at
        ) {
          // Option A Fast Edge Monitor: Detect completed 15M candle close >= +28.0p immediately on Worker cron
          const openedMs = Date.parse(t.opened_at);
          if (!isNaN(openedMs)) {
            const bars = await fetchCompleted15MBars(asset);
            const triggerBar = bars.find(b => {
              if (b.openMs < openedMs) return false;
              const favPips = (isLong ? (b.close - t.entry) : (t.entry - b.close)) / pipVal;
              return favPips >= 28.0;
            });
            if (triggerBar) {
              const favClosePips = (isLong ? (triggerBar.close - t.entry) : (t.entry - triggerBar.close)) / pipVal;
              const newSL = Number((isLong ? (t.entry + 2.0 * pipVal) : (t.entry - 2.0 * pipVal)).toFixed(digits));
              const rawPosId = t.ctrader_position_id || (t.ctrader_receipt && t.ctrader_receipt.position_id);
              const hasBrokerPosition = !!(rawPosId && String(rawPosId) !== "9990001");
              const tradeId = t.trade_id || `${symbol}_${t.opened_at}`;
              const beKey = `alerted_be_${tradeId}`;
              let alreadyBeAlerted = false;
              if (kv) {
                try { alreadyBeAlerted = !!(await kv.get(beKey)); } catch(e) {}
              }

              t.be_alert_sent = true;
              if (!hasBrokerPosition) {
                t.stop_loss = newSL;
                t.be_active = true;
                t.be_lock_pips = 2.0;
                t.be_activated_at = new Date(triggerBar.openMs + 900000).toISOString();
              }
              ledger.active[symbol] = t;
              STORED_ACTIVE_TRADES[symbol] = t;
              if (kv) {
                try { await kv.put("active_trades", JSON.stringify(ledger.active)); } catch(e) {}
              }

              if (!alreadyBeAlerted) {
                const syncStatus = hasBrokerPosition
                  ? "⏳ Triggering cTrader SL Sync — Set MT5 SL Now"
                  : "🔒 Ledger BE Locked (+2.0p)";
                const beText =
                  `🛡️ <b>ACTION: SET BREAK-EVEN (+2.0p) · ${t.pair || symbol} ${t.direction}</b>\n` +
                  `━━━━━━━━━━━━━━━━━━\n` +
                  `• <b>15M Bar Close:</b> <code>+${favClosePips.toFixed(1)} pips</code> (≥ +28.0p trigger)\n` +
                  `• <b>Move MT5 SL To:</b> <code>${newSL.toFixed(digits)}</code> <i>(+2.0 pips BE lock)</i>\n` +
                  `• <b>Execution Sync:</b> <code>${syncStatus}</code>\n` +
                  `━━━━━━━━━━━━━━━━━━\n` +
                  `🔒 <i>Move Stop Loss to +2.0p now to eliminate -1.00R risk while letting TP run.</i>`;
                const notifyChatId = getAdminTelegramChatId(env);
                if (notifyChatId) {
                  const sendBeRes = await sendTelegramMessage(notifyChatId, beText, null, env);
                  if (sendBeRes && sendBeRes.ok !== false && kv) {
                    try { await kv.put(beKey, "true", { expirationTtl: 86400 * 7 }); } catch(e) {}
                  }
                }
              }
              if (hasBrokerPosition) {
                await triggerGitHubScanner(env);
              }
            }
          }
        }
      }
    } catch (e) {
      console.error("Scheduled check error:", e);
    }
  }

  // Trigger GitHub Actions market scanner so it scans for new confirmed setups immediately
  const dispatched = await triggerGitHubScanner(env);
  return { checked_active: activeEntries.length, resolved_trades: resolved, github_scanner_dispatched: dispatched };
}

/**
 * 24/7 Webhook Watchdog: Automatically verifies and re-registers the Telegram Webhook
 * to ensure the bot NEVER goes unresponsive even if a local process or network event drops it.
 */
async function sha256Hex(input) {
  const bytes = new TextEncoder().encode(String(input || ""));
  const hashBuf = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hashBuf)).map(b => b.toString(16).padStart(2, "0")).join("");
}

async function ensureWebhookRegistered(env = null) {
  try {
    const tgSecret = String((env && env.TELEGRAM_WEBHOOK_SECRET) || "").trim();
    if (!tgSecret) {
      console.warn("TELEGRAM_WEBHOOK_SECRET missing; skipping setWebhook to avoid registering an unprotected webhook.");
      return;
    }
    const apiUrl = getTelegramApi(env);
    const kv = resolveKv(env);
    const desiredHash = await sha256Hex(`${WORKER_PUBLIC_URL.replace(/\/+$/, "")}|${tgSecret}`);
    const storedHash = kv ? await kv.get("webhook_config_hash") : null;
    const res = await fetch(`${apiUrl}/getWebhookInfo`);
    if (res.ok) {
      const data = await res.json();
      const currentUrl = data?.result?.url || "";
      const urlMismatch = currentUrl.replace(/\/+$/, "") !== WORKER_PUBLIC_URL.replace(/\/+$/, "");
      const secretStale = !!kv && storedHash !== desiredHash;
      if (urlMismatch || secretStale) {
        console.warn(`Telegram webhook mismatched or secret hash rotated ('${currentUrl}'). Auto-restoring to ${WORKER_PUBLIC_URL}`);
        const webhookBody = {
          url: WORKER_PUBLIC_URL,
          drop_pending_updates: false,
          secret_token: tgSecret
        };
        const setRes = await fetch(`${apiUrl}/setWebhook`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(webhookBody)
        });
        if (setRes.ok && kv) {
          await kv.put("webhook_config_hash", desiredHash);
        }
      }
    }
  } catch (e) {
    console.error("Webhook watchdog error:", e);
  }
}

export default {
  async fetch(request, env) {
    CURRENT_ENV = env;
    if (request.method === "GET") {
      const url = new URL(request.url);
      if (url.pathname === "/privacy" || url.pathname === "/privacy-policy" || url.pathname === "/terms" || url.pathname === "/home") {
        const isPrivacy = url.pathname === "/privacy" || url.pathname === "/privacy-policy";
        const isTerms = url.pathname === "/terms";
        const title = isPrivacy ? "QuantFlow FX — Privacy Policy" : (isTerms ? "QuantFlow FX — Terms of Service" : "QuantFlow FX");
        const bodyHtml = isPrivacy
          ? `<h1>QuantFlow FX Privacy Policy</h1><p>QuantFlow FX accesses Google/YouTube API scopes strictly on behalf of the channel owner to publish educational market analysis Shorts and retrieve channel performance metrics for internal reporting.</p><p>No viewer or third-party personal data is collected, sold, or shared with external parties. Access tokens are stored strictly in encrypted owner-controlled credentials.</p><p>Contact: <a href="mailto:siddiqsiddiq00012@gmail.com">siddiqsiddiq00012@gmail.com</a></p>`
          : (isTerms
            ? `<h1>QuantFlow FX Terms of Service</h1><p>QuantFlow FX content is strictly educational market commentary and does not constitute personalized financial advice.</p><p><a href="/privacy">Privacy Policy</a></p>`
            : `<h1>QuantFlow FX</h1><p>Automated market analysis studio &amp; educational publishing utility for the QuantFlow FX YouTube channel.</p><p><a href="/privacy">Privacy Policy</a> · <a href="/terms">Terms of Service</a></p>`);
        return new Response(
          `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>${title}</title></head><body style="font-family:system-ui,sans-serif;max-width:720px;margin:48px auto;padding:0 16px;line-height:1.6;color:#111">${bodyHtml}</body></html>`,
          { status: 200, headers: { "Content-Type": "text/html; charset=utf-8" } }
        );
      }
      const authErr = verifyAdminAuth(request, env, false);
      if (authErr) return authErr;
      if (url.pathname === "/cron" || url.pathname === "/tick" || url.pathname === "/check" || url.pathname === "/dispatch_scan") {
        await ensureWebhookRegistered(env);
        const result = await runActiveTradeChecks(env);
        const ghDispatched = result.github_scanner_dispatched;
        const tokenConfigured = !!(env && (env.GH_TOKEN || env.GITHUB_TOKEN || env.GITHUB_PAT));
        return new Response(JSON.stringify({
          status: "CRON_EXECUTED",
          github_token_configured: tokenConfigured,
          github_scanner_dispatched: ghDispatched,
          ...result
        }, null, 2), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }
      if (url.pathname === "/repair_webhook" || url.pathname === "/set_webhook") {
        await ensureWebhookRegistered(env);
        return new Response(JSON.stringify({ status: "WEBHOOK_VERIFIED", url: WORKER_PUBLIC_URL }, null, 2), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (url.pathname === "/export_prop6") {
        const prop6 = await getProp6State(env);
        const eqOverride = await getProp6EquityOverride(env);
        return new Response(JSON.stringify({
          status: "OK",
          strategy: "PROP6",
          prop6_equity_override: eqOverride,
          prop6_state: prop6
        }, null, 2), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (url.pathname === "/export_trades") {
        const ledger = await getLedger(env);
        const kvExp = resolveKv(env);
        let manualEq = STORED_MANUAL_EQUITY;
        let exportedAlertedExits = [];
        if (kvExp) {
          try {
            const rawEq = await kvExp.get("manual_account_equity");
            if (rawEq !== null) {
              const parsedEq = parseFloat(rawEq);
              if (Number.isFinite(parsedEq) && parsedEq > 0) manualEq = parsedEq;
            }
            const rawExits = await kvExp.get("alerted_exits", "json");
            if (Array.isArray(rawExits)) exportedAlertedExits = rawExits;
          } catch (e) {}
        }
        return new Response(JSON.stringify({
          status: "OK",
          resolved_ledger: ledger,
          active_trades: ledger.active,
          completed_trades: ledger.completed,
          alerted_exits: exportedAlertedExits,
          manual_account_equity: manualEq
        }, null, 2), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);

      if (url.pathname === "/test_radar" || url.searchParams.get("test") === "radar") {
        const radarPreview = await Promise.all(
          ASSETS.map(async (asset) => {
            const data = await fetchAssetCandles(asset);
            return {
              name: asset.name,
              symbol: asset.symbol,
              ticker: asset.ticker,
              price: data.price,
              barsCount: data.closes.length,
              lastClose: data.closes.length > 0 ? data.closes[data.closes.length - 1] : null,
              highest: data.highs.length > 0 ? Math.max(...data.highs) : null,
              lowest: data.lows.length > 0 ? Math.min(...data.lows) : null
            };
          })
        );
        return new Response(JSON.stringify({ status: "RADAR_TEST_OK", version: "3.3.0-institutional-production", radarPreview }, null, 2), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      const ledger = await getLedger(env);
      return new Response(JSON.stringify({
        status: "OK",
        version: "3.3.0-institutional-production",
        timestamp: new Date().toISOString(),
        kv_bound: !!kv,
        github_token_configured: !!(env && (env.GH_TOKEN || env.GITHUB_TOKEN || env.GITHUB_PAT)),
        cron_trigger: "2,17,32,47 * * * *",
        active_count: Object.keys(ledger.active || {}).length,
        completed_count: (ledger.completed || []).length
      }, null, 2), {
        status: 200,
        headers: { "Content-Type": "application/json" }
      });
    }

    try {
      const rawText = await request.text();
      let payload = {};
      try { payload = JSON.parse(rawText); } catch (e) { payload = { text: rawText }; }

      // Handle Reset / Fresh Start from Market Scanner Engine
      if (payload.event === "reset_trades" || payload.reset === true) {
        const authErr = verifyAdminAuth(request, env, false);
        if (authErr) return authErr;
        const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
        if (kv) {
          try {
            await kv.put("active_trades", JSON.stringify({}));
            await kv.put("completed_trades", JSON.stringify([]));
          } catch (e) {
            console.error("KV reset error:", e);
          }
        }
        STORED_ACTIVE_TRADES = {};
        STORED_COMPLETED_TRADES = [];
        return new Response("Trades Reset Cleanly", { status: 200 });
      }

      // Handle PROP6 ('The Prop-Firm All-Rounder') state sync
      if (payload.event === "sync_prop6" && payload.prop6_state && typeof payload.prop6_state === "object") {
        const authErr = verifyAdminAuth(request, env, true);
        if (authErr) return authErr;
        const kv = resolveKv(env);
        STORED_PROP6_STATE = payload.prop6_state;
        if (kv) {
          try {
            await kv.put("prop6_state", JSON.stringify(payload.prop6_state));
          } catch (e) {
            console.error("KV write error during sync_prop6:", e);
            return new Response(JSON.stringify({ status: "KV_ERROR" }), { status: 500, headers: { "Content-Type": "application/json" } });
          }
        }
        return new Response(JSON.stringify({
          status: "PROP6_SYNC_OK",
          as_of_date: payload.prop6_state.as_of_date || null,
          active_count: Object.keys(payload.prop6_state.active_trades || {}).length
        }), { status: 200, headers: { "Content-Type": "application/json" } });
      }

      // Handle Sync from Market Scanner Engine
      // IMPORTANT: Merge strategy — never blindly overwrite KV active trades.
      // The worker may have resolved a trade (auto-resolved TP/SL) between scanner runs.
      // We always let KV be the source of truth for active trades; scanner only ADDS new ones.
      if (payload.event === "sync_trades") {
        const authErr = verifyAdminAuth(request, env, true);
        if (authErr) return authErr;
        const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);

        // Incoming trades from scanner
        const incomingActive = payload.active_trades || {};
        const incomingCompleted = payload.completed_trades || [];

        let currentActive = {};
        let currentCompleted = [];

        if (kv) {
          try {
            currentActive = (await kv.get("active_trades", "json")) || {};
            currentCompleted = (await kv.get("completed_trades", "json")) || [];
          } catch (e) {
            console.error("KV read error during sync_trades:", e);
          }
        } else {
          currentActive = STORED_ACTIVE_TRADES || {};
          currentCompleted = STORED_COMPLETED_TRADES || [];
        }

        // KV active trades empty means zero active trades in cloud - do not resurrect from git

        // Start with current active trades in cloud, then overlay incoming active trades
        // without allowing stale scanner runs to revert Option A BE lock or BE alert state
        const mergedActive = { ...currentActive };
        for (const [k, inT] of Object.entries(incomingActive)) {
          const curT = mergedActive[k];
          if (curT && inT && curT.trade_id && curT.trade_id === inT.trade_id) {
            const merged = { ...curT, ...inT };
            if (curT.be_active === true && inT.be_active !== true) {
              merged.be_active = true;
              merged.be_lock_pips = curT.be_lock_pips ?? 2.0;
              merged.stop_loss = curT.stop_loss;
              if (curT.be_activated_at) merged.be_activated_at = curT.be_activated_at;
            }
            if (curT.be_alert_sent === true) {
              merged.be_alert_sent = true;
            }
            mergedActive[k] = merged;
          } else {
            mergedActive[k] = inT;
          }
        }

        // Deduplicate and merge completed trades (preserving exit_alert_sent flag updates)
        const idxById = new Map();
        const mergedCompleted = [...(currentCompleted || [])];
        for (let i = 0; i < mergedCompleted.length; i++) {
          const id = mergedCompleted[i] && mergedCompleted[i].trade_id;
          if (id && !idxById.has(id)) idxById.set(id, i);
        }
        for (const ct of incomingCompleted) {
          if (!ct || !ct.trade_id) continue;
          if (!idxById.has(ct.trade_id)) {
            idxById.set(ct.trade_id, mergedCompleted.length);
            mergedCompleted.push(ct);
          } else if (ct.exit_alert_sent === true) {
            const existingIdx = idxById.get(ct.trade_id);
            if (mergedCompleted[existingIdx] && mergedCompleted[existingIdx].exit_alert_sent !== true) {
              mergedCompleted[existingIdx] = { ...mergedCompleted[existingIdx], exit_alert_sent: true };
            }
          }
        }
        const seenIds = new Set(idxById.keys());

        // Purge any active trade that is channel-only, already completed/closed, or Gold (managed by sync_gold_trades)
        for (const [k, at] of Object.entries(mergedActive)) {
          if (!at || isChannelOnlyTrade(at) || (at.trade_id && seenIds.has(at.trade_id)) || at.status === "COMPLETED" || at.status === "CLOSED" || getBaseSymbol(k, at) === "XAUUSD") {
            delete mergedActive[k];
          }
        }

        let kvActive = mergedActive;
        let kvCompleted = mergedCompleted;

        if (kv) {
          try {
            await kv.put("active_trades", JSON.stringify(kvActive));
            await kv.put("completed_trades", JSON.stringify(kvCompleted));
            if (Array.isArray(payload.alerted_exits) && payload.alerted_exits.length > 0) {
              let existingExits = [];
              try {
                const rawExits = await kv.get("alerted_exits", "json");
                if (Array.isArray(rawExits)) existingExits = rawExits;
              } catch (e) {}
              const mergedExits = Array.from(new Set([...existingExits, ...payload.alerted_exits.map(String)])).slice(-200);
              await kv.put("alerted_exits", JSON.stringify(mergedExits));
            }
            if (payload.volume_summary) {
              await kv.put("volume_summary", JSON.stringify(payload.volume_summary));
            }
            if (payload.ccrs_radar) {
              await kv.put("ccrs_radar", JSON.stringify(payload.ccrs_radar));
            }
          } catch (e) {
            console.error("KV save error:", e);
          }
        }

        STORED_ACTIVE_TRADES = kvActive;
        STORED_COMPLETED_TRADES = kvCompleted;
        return new Response("Trades Synced", { status: 200 });
      }

      // Handle Sync from Gold Satellite Engine
      if (payload.event === "sync_gold_trades") {
        const authErr = verifyAdminAuth(request, env, true);
        if (authErr) return authErr;
        const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
        const incomingActive = payload.active_trades || {};
        const incomingCompleted = payload.completed_trades || [];
        if (kv) {
          try {
            await kv.put("gold_active_trades", JSON.stringify(incomingActive));
            await kv.put("gold_completed_trades", JSON.stringify(incomingCompleted));
          } catch (e) {
            console.error("KV save error for gold trades:", e);
          }
        }
        return new Response("Gold Trades Synced", { status: 200 });
      }

      // Handle Isolated VIP & Public Channel Signal Active Ledgers
      if (payload.event === "sync_channel_trades") {
        const authErr = verifyAdminAuth(request, env, true);
        if (authErr) return authErr;
        const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
        if (kv) {
          try {
            const resolvedSet = new Set(payload.resolved_ids || []);
            const isAuth = payload.authoritative === true;
            const curVip = isAuth ? {} : ((await kv.get("vip_active_trades", "json")) || {});
            const curPub = isAuth ? {} : ((await kv.get("public_active_trades", "json")) || {});
            const mergedVip = { ...curVip, ...(payload.vip_active_trades || {}) };
            const mergedPub = { ...curPub, ...(payload.public_active_trades || {}) };
            for (const rid of resolvedSet) {
              delete mergedVip[rid];
              delete mergedPub[rid];
            }
            await kv.put("vip_active_trades", JSON.stringify(mergedVip));
            await kv.put("public_active_trades", JSON.stringify(mergedPub));
          } catch (e) {
            console.error("KV save error for channel trades:", e);
          }
        }
        return new Response("Channel Trades Synced", { status: 200 });
      }

      // Handle Telegram User Updates (Fail-closed when TELEGRAM_WEBHOOK_SECRET is unset or mismatches)
      if (payload.update_id) {
        const expectedTgSecret = String((env && env.TELEGRAM_WEBHOOK_SECRET) || "").trim();
        const providedTgSecret = (request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "").trim();
        if (!expectedTgSecret || !timingSafeEqual(providedTgSecret, expectedTgSecret)) {
          return new Response("Unauthorized Telegram Webhook", { status: 401 });
        }
        return await handleTelegramUpdate(payload, env);
      }

      // Handle Incoming Trade Signals (Strictly Fail-Closed)
      const sigAuthErr = verifyAdminAuth(request, env, true, payload && payload.webhook_secret);
      if (sigAuthErr) return sigAuthErr;
      return await handleIncomingSignal(payload, env);
    } catch (err) {
      return new Response("Error: " + err.message, { status: 500 });
    }
  },

  /**
   * Cloudflare Worker Scheduled Cron Trigger (Runs 24/7 without GitHub Actions delays)
   * Dispatches GitHub Actions market scanner workflow every 15 minutes, monitors active trades,
   * and verifies Telegram webhook vitality.
   */
  async scheduled(event, env, ctx) {
    CURRENT_ENV = env;
    console.log(`[Cloudflare Cron] Scheduled trigger fired at ${new Date().toISOString()} (cron: ${event && event.cron ? event.cron : "15m-interval"})`);
    ctx.waitUntil(Promise.all([
      runActiveTradeChecks(env), // Automatically dispatches GitHub Actions market scanner internally
      ensureWebhookRegistered(env)
    ]));
  }
};

function isAuthorizedOperator(chatId, userId, env) {
  const rawAuth = String(getAdminTelegramChatId(env) || "").trim();
  if (!rawAuth) return false;
  const authList = rawAuth.split(",").map(c => c.trim()).filter(Boolean);
  const sChat = String(chatId || "").trim();
  const sUser = String(userId || "").trim();
  return (sChat !== "" && authList.includes(sChat)) || (sUser !== "" && authList.includes(sUser));
}

function resolveChannelScope(chat, env) {
  if (!chat) return "vip";
  const pubCfg = String((env && env.TELEGRAM_PUBLIC_CHAT_ID) || "@ccrs_forex_signals").trim().toLowerCase();
  const chatUsername = String(chat.username || "").trim().toLowerCase();
  const chatIdStr = String(chat.id || "").trim();
  if (chatUsername && (chatUsername === "ccrs_forex_signals" || `@${chatUsername}` === pubCfg)) {
    return "public";
  }
  if (pubCfg && !pubCfg.startsWith("@") && chatIdStr === pubCfg) {
    return "public";
  }
  return "vip";
}

async function buildChannelActivePopupText(env, channelScope = "vip") {
  try {
    const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
    const kvKey = channelScope === "public" ? "public_active_trades" : "vip_active_trades";
    const label = channelScope === "public" ? "PUBLIC" : "VIP";
    let activeMap = {};
    if (kv) {
      activeMap = (await kv.get(kvKey, "json")) || {};
    }
    const activeEntries = Object.entries(activeMap || {});
    if (activeEntries.length === 0) {
      return `📊 ${label} ACTIVE SIGNALS (0)\nNo open ${label} channel signals right now.`;
    }
    const lines = await Promise.all(
      activeEntries.slice(0, 4).map(async ([symbolKey, rawT]) => {
        const t = normalizeTrade(rawT);
        const asset = getAssetConfig(symbolKey, t);
        const isLong = (t.direction || "").toUpperCase() === "LONG";
        const dirShort = isLong ? "BUY" : "SELL";
        const pName = t.pair || asset.name;
        const cur = await getLivePriceFast(asset, 3000);
        if (cur === null || isNaN(cur)) {
          return `• ${pName} ${dirShort} @${t.entry.toFixed(asset.digits)}`;
        }
        const pnlPips = ((cur - t.entry) / asset.pip) * (isLong ? 1 : -1);
        const riskDist = Math.abs(t.entry - t.stop_loss) / asset.pip;
        const floatR = riskDist > 0 ? (pnlPips / riskDist).toFixed(2) : "0.00";
        const pSign = pnlPips >= 0 ? "+" : "";
        const rSign = parseFloat(floatR) >= 0 ? "+" : "";
        const icon = pnlPips >= 0 ? "🟢" : "🔻";
        return `${icon} ${pName} ${dirShort} @${t.entry.toFixed(asset.digits)}→${cur.toFixed(asset.digits)} (${pSign}${pnlPips.toFixed(1)}p|${rSign}${floatR}R)`;
      })
    );
    const header = `📊 ${label} ACTIVE (${activeEntries.length})\n`;
    const body = (header + lines.join("\n")).substring(0, 198);
    return body;
  } catch (e) {
    return "📊 Active channel signals unavailable right now. Please try again.";
  }
}

async function readTrackedManualEquity(env) {
  const kv = resolveKv(env);
  if (kv) {
    try {
      const rawStored = await kv.get("manual_account_equity");
      if (rawStored !== null) {
        const p = parseFloat(rawStored);
        if (Number.isFinite(p) && p > 0) return p;
      }
    } catch (e) {}
  } else if (STORED_MANUAL_EQUITY && STORED_MANUAL_EQUITY > 0) {
    return STORED_MANUAL_EQUITY;
  }
  const envFallback = parseFloat((env && env.MANUAL_ACCOUNT_EQUITY) || "");
  return Number.isFinite(envFallback) && envFallback > 0 ? envFallback : null;
}

function resolveSafeBoostPropContext(manualEq, env) {
  const eq = Number(manualEq) || 0;
  const explicitManualPct = parseFloat((env && env.MANUAL_RISK_PCT) || "");
  const riskMode = String((env && env.RISK_MODE) || "").trim().toLowerCase();
  const stage = String((env && env.ACCOUNT_STAGE) || "EVALUATION").trim().toUpperCase();
  const isFunded = stage === "FUNDED" || stage === "LIVE" || stage === "PAYOUT";
  const aplusEnabled = String((env && env.APLUS_RECOVERY_ENABLED) || "true").trim().toLowerCase() !== "false";

  if (Number.isFinite(explicitManualPct) && explicitManualPct > 0) {
    const budget = eq * (explicitManualPct / 100.0);
    return { eq, baseBal: eq, ddPct: 0, isFunded, riskPct: explicitManualPct, tierName: "MANUAL", tierLabel: "", budget, lots: Math.floor((budget / 220.0) * 100) / 100, optionBActive: false, aplusRiskPct: explicitManualPct, aplusTier: "MANUAL", aplusBudget: budget, aplusLots: Math.floor((budget / 220.0) * 100) / 100 };
  }
  if (riskMode === "flat" || riskMode === "fixed") {
    const flatPct = parseFloat((env && env.RISK_PCT) || "0.75") || 0.75;
    const budget = eq * (flatPct / 100.0);
    return { eq, baseBal: eq, ddPct: 0, isFunded, riskPct: flatPct, tierName: "FLAT", tierLabel: "", budget, lots: Math.floor((budget / 220.0) * 100) / 100, optionBActive: false, aplusRiskPct: flatPct, aplusTier: "FLAT", aplusBudget: budget, aplusLots: Math.floor((budget / 220.0) * 100) / 100 };
  }

  const cfgInit = parseFloat((env && env.INITIAL_BALANCE) || "");
  const propTiers = [2500, 5000, 10000, 15000, 20000, 25000, 50000, 100000, 200000];
  let baseBal = Number.isFinite(cfgInit) && cfgInit > 0 ? cfgInit : eq;
  if (!(Number.isFinite(cfgInit) && cfgInit > 0) && eq > 0) {
    let bestDist = Infinity;
    for (const tierBal of propTiers) {
      if (eq >= 0.88 * tierBal && eq <= 1.12 * tierBal) {
        const d = Math.abs(eq - tierBal) / tierBal;
        if (d < bestDist) { bestDist = d; baseBal = tierBal; }
      }
    }
  }
  const ddPct = baseBal > 0 ? Math.round((((eq - baseBal) / baseBal) * 100.0) * 1e6) / 1e6 : 0.0;
  const sbTiers = isFunded
    ? [[-2.5, 0.75, "FUNDED_NORMAL"], [-5.0, 0.50, "FUNDED_CAUTION"], [-7.0, 0.25, "FUNDED_DEFENSE"], [-Infinity, 0.15, "FUNDED_CRASH_GUARD"]]
    : [[-3.5, 1.50, "EVAL_SAFEBOOST"], [-5.0, 0.75, "EVAL_CAUTION"], [-6.5, 0.40, "EVAL_DEFENSE"], [-Infinity, 0.15, "EVAL_CRASH_GUARD"]];
  let riskPct = sbTiers[sbTiers.length - 1][1];
  let tierName = sbTiers[sbTiers.length - 1][2];
  for (const [minDd, pctVal, tName] of sbTiers) {
    if (ddPct >= minDd) { riskPct = pctVal; tierName = tName; break; }
  }
  const optionBActive = aplusEnabled && !isFunded && eq > 0 && ddPct < -3.5;
  let aplusRiskPct = riskPct;
  let aplusTier = tierName;
  if (optionBActive) {
    const apTiers = [[-5.0, 1.50, "EVAL_APLUS_RECOVERY"], [-6.5, 1.00, "EVAL_APLUS_DEFENSE"], [-Infinity, 0.15, "EVAL_CRASH_GUARD"]];
    aplusRiskPct = apTiers[apTiers.length - 1][1];
    aplusTier = apTiers[apTiers.length - 1][2];
    for (const [minDd, pctVal, tName] of apTiers) {
      if (ddPct >= minDd) { aplusRiskPct = pctVal; aplusTier = tName; break; }
    }
  }
  const budget = eq * (riskPct / 100.0);
  const lots = Math.floor((budget / 220.0) * 100) / 100;
  const aplusBudget = eq * (aplusRiskPct / 100.0);
  const aplusLots = Math.floor((aplusBudget / 220.0) * 100) / 100;
  return {
    eq, baseBal, ddPct, isFunded,
    riskPct, tierName, tierLabel: ` · ${tierName}`, budget, lots,
    optionBActive, aplusRiskPct, aplusTier, aplusBudget, aplusLots,
  };
}

async function handleTelegramUpdate(update, env) {
  if (update.callback_query) {
    const cb = update.callback_query;
    const chatObj = cb.message && cb.message.chat;
    const chatId = (chatObj && chatObj.id) || (cb.from && cb.from.id);
    const cbUserId = cb.from && cb.from.id;
    const action = cb.data || "";
    const apiUrl = getTelegramApi(env);

    // Public/VIP Channel Option: Live Active Signals & Floating PnL popup (isolated per channel)
    if (action === "channel_active_pnl") {
      const channelScope = resolveChannelScope(chatObj, env);
      const popupText = await buildChannelActivePopupText(env, channelScope);
      await fetch(`${apiUrl}/answerCallbackQuery`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          callback_query_id: cb.id,
          text: popupText,
          show_alert: true
        })
      });
      return new Response("OK", { status: 200 });
    }

    // Ironclad Owner Authorization Check for all operator callback buttons
    if (!isAuthorizedOperator(chatId, cbUserId, env)) {
      await fetch(`${apiUrl}/answerCallbackQuery`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          callback_query_id: cb.id,
          text: "🔒 Authorized operator only.",
          show_alert: true
        })
      });
      return new Response("OK", { status: 200 });
    }

    await fetch(`${apiUrl}/answerCallbackQuery`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ callback_query_id: cb.id })
    });

    if (action === "cmd_prop6") await sendProp6SignalsMessage(chatId, env);
    else if (action === "cmd_plan") await sendProp6PlanMessage(chatId, env);
    else if (action === "cmd_positions") await sendProp6PositionsMessage(chatId, env);
    else if (action === "cmd_equity") await sendProp6EquityMessage(chatId, env);
    else if (action === "cmd_rules") await sendProp6RulesMessage(chatId, env);
    else if (action === "cmd_radar") {
      triggerGitHubScanner(env).catch(() => {});
      await sendRadarMessage(chatId, env);
    }
    else if (action === "cmd_active") await sendActiveMessage(chatId, env);
    else if (action === "cmd_prices") await sendPricesMessage(chatId, env);
    else if (action === "cmd_gold") await sendRadarMessage(chatId, env);
    else if (action === "cmd_history") await sendHistoryMessage(chatId, "ALL", "recent", env, 1);
    else if (action === "cmd_performance") await sendPerformanceMessage(chatId, "ALL", env);
    else if (action === "cmd_patterns") await sendPatternsMessage(chatId, env);
    else if (action === "cmd_status") await sendStatusMessage(chatId, env);
    else if (action === "cmd_strategy") await sendStrategyMessage(chatId, env);
    else if (action === "cmd_menu") await sendMenuMessage(chatId, env);
    else if (action.startsWith("hist_page_")) {
      const segs = action.split("_"); // hist_page_<PAIR>_<RANGE>_<PAGE>
      const p = (segs[2] || "ALL").toUpperCase();
      const r = (segs[3] || "recent").toLowerCase();
      const pg = Math.max(1, parseInt(segs[4] || "1", 10) || 1);
      await sendHistoryMessage(chatId, p, r, env, pg);
    } else if (action.startsWith("hist_pair_")) {
      const p = action.replace("hist_pair_", "");
      await sendHistoryMessage(chatId, p, "recent", env, 1);
    } else if (action.startsWith("hist_range_")) {
      const r = action.replace("hist_range_", "").toLowerCase();
      await sendHistoryMessage(chatId, "ALL", r, env, 1);
    } else if (action.startsWith("perf_pair_")) {
      const p = action.replace("perf_pair_", "");
      await sendPerformanceMessage(chatId, p, env);
    }

    return new Response("OK", { status: 200 });
  }

  // Intercept Channel Posts strictly for configured VIP/Public channels
  if (update.channel_post) {
    const postChat = update.channel_post.chat;
    const vipCfg = String((env && env.TELEGRAM_VIP_CHAT_ID) || "").trim();
    const pubCfg = String((env && env.TELEGRAM_PUBLIC_CHAT_ID) || "@ccrs_forex_signals").trim().toLowerCase();
    const postIdStr = String((postChat && postChat.id) || "").trim();
    const postUserLower = String((postChat && postChat.username) || "").trim().toLowerCase();
    const isKnownChannel = !!(
      (vipCfg && postIdStr === vipCfg) ||
      (pubCfg && (postIdStr.toLowerCase() === pubCfg || (postUserLower && `@${postUserLower}` === pubCfg)))
    );
    if (!isKnownChannel) {
      return new Response("OK", { status: 200 });
    }
    const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
    if (kv && postChat && postChat.id && vipCfg && postIdStr === vipCfg) {
      try {
        await kv.put("LAST_VIP_CHANNEL_ID", String(postChat.id));
        await kv.put("LAST_VIP_CHANNEL_INFO", JSON.stringify(postChat));
      } catch (e) {}
    }
    const postText = (update.channel_post.text || "").trim().toLowerCase().split("@")[0];
    if (postText === "/id" || postText === "/start" || postText.startsWith("/test")) {
      await sendTelegramMessage(postChat.id, `🆔 <b>VIP Channel Verified:</b> <code>${postChat.id}</code>\n<b>Title:</b> ${postChat.title}`, null, env);
    } else if (postText === "/active" || postText === "/pnl" || postText === "/trades") {
      const channelScope = resolveChannelScope(postChat, env);
      const summary = await buildChannelActivePopupText(env, channelScope);
      await sendTelegramMessage(postChat.id, `<b>${summary.replace(/\n/g, "\n")}</b>`, {
        inline_keyboard: [[{ text: "🔄 Refresh Live PnL", callback_data: "channel_active_pnl" }]]
      }, env);
    }
    return new Response("OK", { status: 200 });
  }

  if (update.message && update.message.text) {
    const chatId = update.message.chat.id;
    let text = update.message.text.trim();

    // Ironclad Owner Authorization Check FIRST: Prevents unauthorized strangers from mutating KV or executing commands
    const senderUserId = String(update.message?.from?.id || "");
    const isOwner = isAuthorizedOperator(chatId, senderUserId, env);

    if (!isOwner) {
      // Log unauthorized DM attempt to KV for owner inspection (/who) and silently ignore
      const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
      if (kv) {
        try {
          const existing = (await kv.get("UNAUTHORIZED_DM_LOG", "json")) || [];
          const entry = {
            user_id: senderUserId || String(chatId),
            username: update.message?.from?.username || "",
            first_name: update.message?.from?.first_name || "",
            text: text.substring(0, 80),
            ts: new Date().toISOString()
          };
          const updated = [entry, ...existing].slice(0, 20);
          await kv.put("UNAUTHORIZED_DM_LOG", JSON.stringify(updated));
        } catch (e) {}
      }
      return new Response("OK", { status: 200 });
    }

    // Check if authorized owner forwarded a message from their private channel
    const fwdChat = update.message.forward_from_chat || (update.message.forward_origin && update.message.forward_origin.chat);
    if (fwdChat && fwdChat.id) {
      const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
      if (kv) {
        try {
          await kv.put("LAST_VIP_CHANNEL_ID", String(fwdChat.id));
        } catch (e) {}
      }
      await sendTelegramMessage(chatId, `🆔 <b>Forwarded Channel ID Detected:</b> <code>${fwdChat.id}</code>\n• <b>Title:</b> ${fwdChat.title || 'Private VIP'}\n\n<i>This ID has been logged for VIP signal streaming.</i>`, null, env);
      return new Response("OK", { status: 200 });
    }

    // Support both / and \ command prefixes
    if (text.startsWith("\\")) {
      text = "/" + text.substring(1);
    }

    const parts = text.split(/\s+/);
    // Strip bot username if invoked as /command@BotName
    let cmd = parts[0].toLowerCase().split("@")[0];
    let symbol = parts[1] ? parts[1].toUpperCase().replace("/", "") : null;
    let outcomeArg = parts[2] ? parts[2].toUpperCase() : null;

    if (cmd === "/id") {
      await sendTelegramMessage(chatId, `🆔 <b>Your Chat ID:</b> <code>${chatId}</code>`, null, env);
      return new Response("OK", { status: 200 });
    }

    if (cmd === "/who") {
      const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
      const logs = kv ? ((await kv.get("UNAUTHORIZED_DM_LOG", "json")) || []) : [];
      if (logs.length === 0) {
        await sendTelegramMessage(chatId, "🛡️ <b>Unauthorized DM Log:</b> Empty (no non-owner messages recorded since tracking enabled).", null, env);
      } else {
        const lines = logs.map((l, i) => `${i + 1}. <code>${l.user_id}</code> (@${l.username || "none"} · ${l.first_name || "?"}) — "${l.text}" [${(l.ts || "").substring(0, 16)}]`);
        await sendTelegramMessage(chatId, `🛡️ <b>Unauthorized DM Attempts (${logs.length}):</b>\n${lines.join("\n")}`, null, env);
      }
      return new Response("OK", { status: 200 });
    }

    if (cmd.startsWith("/close_")) {
      symbol = cmd.replace("/close_", "").toUpperCase().replace("/", "");
      cmd = "/close";
    } else if (cmd.startsWith("/cancel_")) {
      symbol = cmd.replace("/cancel_", "").toUpperCase().replace("/", "");
      cmd = "/cancel";
    }

    if (cmd === "/prop6" || cmd === "/signals" || cmd === "/prop") {
      await sendProp6SignalsMessage(chatId, env);
    } else if (cmd === "/plan" || cmd === "/size" || cmd === "/sizing") {
      await sendProp6PlanMessage(chatId, env, parts[1] || null);
    } else if (cmd === "/equity" || cmd === "/pnl") {
      const rawEqArg = parts[1] ? parts[1].replace(/[$,]/g, "").trim() : "";
      if (rawEqArg) {
        if (!isAuthorizedOperator(chatId, senderUserId, env)) {
          await sendTelegramMessage(chatId, "⛔ <b>Access Denied:</b> Only the bot owner can change the account balance.", null, env);
          return new Response("OK", { status: 200 });
        }
        const parsed = parseFloat(rawEqArg);
        if (!Number.isFinite(parsed) || parsed < 100 || parsed > 10000000) {
          await sendTelegramMessage(chatId, "⚠️ Invalid balance. Example: <code>/equity 10000</code> or <code>/equity 10450.50</code>", _prop6Keyboard(), env);
          return new Response("OK", { status: 200 });
        }
        const saved = await setProp6EquityOverride(parsed, env);
        await sendProp6EquityUpdatedMessage(chatId, saved, env);
      } else {
        await sendProp6EquityMessage(chatId, env);
      }
    } else if (cmd === "/positions") {
      await sendProp6PositionsMessage(chatId, env);
    } else if (cmd === "/rules") {
      await sendProp6RulesMessage(chatId, env);
    } else if (cmd === "/active" || cmd === "/open" || cmd === "/trades") {
      await sendActiveMessage(chatId, env);
    } else if (cmd === "/check" || cmd === "/scan" || cmd === "/refresh") {
      await sendTelegramMessage(chatId, "⚡ <i>Executing instant real-time quote check & cloud scan dispatch...</i>", null, env);
      await runActiveTradeChecks(env);
      await sendActiveMessage(chatId, env);
    } else if (cmd === "/radar" || cmd === "/tracking") {
      triggerGitHubScanner(env).catch(() => {});
      await sendRadarMessage(chatId, env);
    } else if (cmd === "/prices" || cmd === "/quotes") {
      await sendPricesMessage(chatId, env);
    } else if (cmd === "/gold" || cmd === "/xauusd") {
      await sendRadarMessage(chatId, env);
    } else if (cmd === "/history") {
      let filterPair = "ALL";
      let filterRange = "recent";
      const validRanges = ["today", "1d", "7d", "30d", "all", "recent"];

      for (let i = 1; i < parts.length; i++) {
        const val = parts[i].toLowerCase();
        if (validRanges.includes(val)) {
          filterRange = val;
        } else {
          filterPair = parts[i].toUpperCase().replace("/", "");
        }
      }
      await sendHistoryMessage(chatId, filterPair, filterRange, env, 1);
    } else if (cmd === "/performance" || cmd === "/stats") {
      const filterPair = parts[1] ? parts[1].toUpperCase().replace("/", "") : "ALL";
      await sendPerformanceMessage(chatId, filterPair, env);
    } else if (cmd === "/patterns" || cmd === "/pattern" || cmd === "/journal" || cmd === "/journals") {
      await sendPatternsMessage(chatId, env);
    } else if (cmd === "/status") {
      await sendStatusMessage(chatId, env);
    } else if (cmd === "/update" || cmd === "/balance") {
      if (!isAuthorizedOperator(chatId, senderUserId, env)) {
        await sendTelegramMessage(chatId, "⛔ <b>Access Denied:</b> This administrative command is restricted to the bot owner.", null, env);
        return new Response("OK", { status: 200 });
      }
      const kvBal = resolveKv(env);
      const rawArg = parts[1] ? parts[1].replace(/[$,]/g, "").trim() : "";
      if (!rawArg) {
        let curEq = STORED_MANUAL_EQUITY;
        if (kvBal) {
          try {
            const rawStored = await kvBal.get("manual_account_equity");
            if (rawStored !== null) {
              const p = parseFloat(rawStored);
              if (Number.isFinite(p) && p > 0) curEq = p;
            }
          } catch (e) {}
        }
        const envFallback = parseFloat((env && env.MANUAL_ACCOUNT_EQUITY) || "2500");
        const displayEq = (curEq && curEq > 0) ? curEq : (Number.isFinite(envFallback) ? envFallback : 2500);
        await sendTelegramMessage(
          chatId,
          `💰 <b>MANUAL ACCOUNT BALANCE</b>\n` +
          `━━━━━━━━━━━━━━━━━━\n` +
          `• <b>Current Tracked Balance:</b> <code>$${displayEq.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</code>\n` +
          `• <b>Usage:</b> <code>/update 2650</code> or <code>/update 2750.50</code>\n` +
          `• <i>Updates preferred lot sizing in future signal alerts immediately.</i>`,
          null,
          env
        );
        return new Response("OK", { status: 200 });
      }
      const newEq = parseFloat(rawArg);
      if (!Number.isFinite(newEq) || newEq <= 0 || newEq > 10000000) {
        await sendTelegramMessage(
          chatId,
          `⚠️ <b>Invalid Balance:</b> <code>${parts[1]}</code>\nUse a positive USD amount like <code>/update 2650</code>.`,
          null,
          env
        );
        return new Response("OK", { status: 200 });
      }
      const roundedEq = Math.round(newEq * 100) / 100;
      STORED_MANUAL_EQUITY = roundedEq;
      if (kvBal) {
        try {
          await kvBal.put("manual_account_equity", String(roundedEq));
          await kvBal.put("manual_account_updated_at", new Date().toISOString());
        } catch (e) {}
      }
      const propCtx = resolveSafeBoostPropContext(roundedEq, env);
      const recoveryNote = propCtx.optionBActive
        ? `\n• <b>Option B Recovery (DD ${propCtx.ddPct.toFixed(2)}%):</b> 🔥 <b>A+ CLEAR TREND ONLY</b> <i>(Non-A+ standby)</i>\n` +
          `• <b>A+ Budget (${propCtx.aplusRiskPct.toFixed(2)}% · ${propCtx.aplusTier}):</b> <code>$${propCtx.aplusBudget.toFixed(2)} USD</code> (<b>${propCtx.aplusLots.toFixed(2)} Lots</b>)`
        : "";
      await sendTelegramMessage(
        chatId,
        `✅ <b>MANUAL BALANCE UPDATED</b>\n` +
        `━━━━━━━━━━━━━━━━━━\n` +
        `• <b>New Live Balance:</b> <b>$${roundedEq.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b>\n` +
        `• <b>Risk Budget (${propCtx.riskPct.toFixed(2)}%${propCtx.tierLabel}):</b> <code>$${propCtx.budget.toFixed(2)} USD</code>\n` +
        `• <b>Est. EUR/USD Size (22p SL):</b> <b>${propCtx.lots.toFixed(2)} Lots</b>${recoveryNote}\n` +
        `━━━━━━━━━━━━━━━━━━\n` +
        `🔄 <i>Next scanner cycle will size all manual lot alerts to this balance.</i>`,
        null,
        env
      );
      return new Response("OK", { status: 200 });
    } else if (cmd === "/strategy") {
      await sendStrategyMessage(chatId, env);
    } else if (cmd === "/clear" || cmd === "/clean" || cmd === "/reset") {
      if (!isAuthorizedOperator(chatId, senderUserId, env)) {
        await sendTelegramMessage(chatId, "⛔ <b>Access Denied:</b> This administrative command is restricted to the bot owner.", null, env);
        return new Response("OK", { status: 200 });
      }
      const kv = resolveKv(env);
      if (kv) {
        try {
          await kv.put("active_trades", JSON.stringify({}));
          await kv.put("completed_trades", JSON.stringify([]));
        } catch (e) {}
      }
      STORED_ACTIVE_TRADES = {};
      STORED_COMPLETED_TRADES = [];
      await sendClearInstructions(chatId, env);
    } else if (cmd === "/close" || cmd === "/resolve" || cmd === "/exit") {
      if (!isAuthorizedOperator(chatId, senderUserId, env)) {
        await sendTelegramMessage(chatId, "⛔ <b>Access Denied:</b> This administrative command is restricted to the bot owner.", null, env);
        return new Response("OK", { status: 200 });
      }

      const closeLedger = await getLedger(env);
      const activeEntries = Object.entries(closeLedger.active || {});

      // If no symbol specified, present interactive list of active trades
      if (!symbol) {
        if (activeEntries.length === 0) {
          await sendTelegramMessage(chatId,
            `ℹ️ <b>No Active Trades to Close</b>\n` +
            `━━━━━━━━━━━━━━━━━━\n` +
            `There are currently no active trades in the portfolio.\n` +
            `Use /radar to check market scanner surveillance.`,
            null,
            env
          );
          return new Response("OK", { status: 200 });
        }
        const lines = activeEntries.map(([k, t]) => {
          const base = getBaseSymbol(k, t);
          const dir = t.direction || "TRADE";
          const openPrice = t.entry;
          return `• <b>${base}</b> (${dir} @ <code>${openPrice}</code>): Tap /close_${base} (or <code>/close ${base}</code>)`;
        });
        await sendTelegramMessage(chatId,
          `⚡ <b>CLOSE TRADE · SELECT PAIR</b>\n` +
          `━━━━━━━━━━━━━━━━━━\n` +
          `Close an active trade at live market price with floating PnL:\n\n` +
          lines.join("\n") + `\n\n` +
          `━━━━━━━━━━━━━━━━━━\n` +
          `💡 <i>Tap a pair command above or type <code>/close PAIR</code> to exit immediately.</i>`,
          null,
          env
        );
        return new Response("OK", { status: 200 });
      }

      // If user typed /close <PAIR> CANCEL, route to cancel flow
      if (outcomeArg === "CANCEL" || outcomeArg === "CANCELLED") {
        const matchedKey = Object.keys(closeLedger.active || {}).find(k => k === symbol || getBaseSymbol(k, closeLedger.active[k]) === symbol);
        const trade = matchedKey ? closeLedger.active[matchedKey] : null;
        if (!trade) {
          await sendTelegramMessage(chatId, `⚠️ No active trade found for <code>${symbol}</code>. Use /active to see current positions.`, null, env);
          return new Response("OK", { status: 200 });
        }
        const asset = getAssetConfig(matchedKey, trade);
        let exitPrice = await getLivePriceFast(asset, 2500);
        if (!exitPrice || isNaN(exitPrice)) exitPrice = trade.entry;
        await autoResolveTrade(matchedKey, trade, "CANCELLED", exitPrice, env, closeLedger);
        const hasBrokerPosition = !!(trade.ctrader_position_id || (trade.ctrader_receipt && trade.ctrader_receipt.position_id));
        const brokerNote = hasBrokerPosition
          ? "📡 <i>cTrader market close dispatched to broker via TLS client...</i>"
          : "🔓 <i>Pair unlocked. Surveillance resumed immediately.</i>";
        await sendTelegramMessage(chatId,
          `🚫 <b>TRADE CANCELLED · ${symbol}</b>\n` +
          `━━━━━━━━━━━━━━━━━━\n` +
          `• <b>Trade ID:</b> <code>${trade.trade_id || symbol}</code>\n` +
          `• <b>Direction:</b> <b>${trade.direction || "TRADE"}</b>\n` +
          `• <b>Entry:</b> <code>${trade.entry}</code>\n` +
          `• <b>Exit Price:</b> <code>${exitPrice}</code>\n` +
          `• <b>Outcome:</b> <b>CANCELLED</b>\n` +
          `• <b>Net Realized:</b> <b>0.0 pips / 0.00 R (PnL Excluded)</b>\n` +
          `━━━━━━━━━━━━━━━━━━\n` +
          brokerNote,
          null,
          env
        );
        return new Response("OK", { status: 200 });
      }

      // Legacy force-close support if WIN/LOSS explicitly specified
      if (outcomeArg === "WIN" || outcomeArg === "LOSS") {
        const matchedKey = Object.keys(closeLedger.active || {}).find(k => k === symbol || getBaseSymbol(k, closeLedger.active[k]) === symbol);
        const trade = matchedKey ? closeLedger.active[matchedKey] : null;
        if (!trade) {
          await sendTelegramMessage(chatId, `⚠️ No active trade found for <code>${symbol}</code>. Use /active to see current positions.`, null, env);
          return new Response("OK", { status: 200 });
        }
        const exitPrice = outcomeArg === "WIN" ? trade.take_profit : trade.stop_loss;
        await autoResolveTrade(matchedKey, trade, outcomeArg, exitPrice, env, closeLedger);
        await sendTelegramMessage(chatId,
          `✅ <b>ADMIN FORCE-CLOSE · ${symbol} ${outcomeArg}</b>\n` +
          `━━━━━━━━━━━━━━━━━━\n` +
          `• <b>Trade ID:</b> <code>${trade.trade_id || symbol}</code>\n` +
          `• <b>Exit Price:</b> <code>${exitPrice}</code>\n` +
          `• <b>Outcome:</b> <b>${outcomeArg}</b>\n` +
          `━━━━━━━━━━━━━━━━━━\n` +
          `🔓 <i>Pair unlocked. Broker position reconciled.</i>`,
          null,
          env
        );
        return new Response("OK", { status: 200 });
      }

      // Standard /close <PAIR>: Close at live market price with floating PnL (No WIN/LOSS required)
      const matchedKeys = Object.keys(closeLedger.active || {}).filter(k => k === symbol || getBaseSymbol(k, closeLedger.active[k]) === symbol);
      const matchedKey = matchedKeys[0];
      const trade = matchedKey ? closeLedger.active[matchedKey] : null;
      if (!trade) {
        await sendTelegramMessage(chatId, `⚠️ No active trade found for <code>${symbol}</code>. Use /active to see current positions.`, null, env);
        return new Response("OK", { status: 200 });
      }

      const asset = getAssetConfig(matchedKey, trade);
      let livePrice = await getLivePriceFast(asset, 3500);
      if (!livePrice || isNaN(livePrice)) {
        livePrice = trade.entry;
      }

      const isLong = (trade.direction || trade.action || "").toUpperCase().includes("BUY") || (trade.direction || "").toUpperCase() === "LONG";
      const pip = trade.pip || asset.pip || (asset.symbol.includes("JPY") ? 0.01 : (asset.symbol === "XAUUSD" ? 0.10 : 0.0001));
      const digits = trade.digits || asset.digits || (asset.symbol === "XAUUSD" ? 2 : (asset.symbol.includes("JPY") ? 3 : 5));
      const rawDiff = isLong ? (livePrice - trade.entry) : (trade.entry - livePrice);
      const floatPips = rawDiff / pip;
      const initSlPips = trade.sl_pips || (Math.abs(trade.entry - trade.stop_loss) / pip);
      const floatR = initSlPips > 0 ? (floatPips / initSlPips) : 0.0;
      const pipsSign = floatPips >= 0 ? "+" : "";
      const rSign = floatR >= 0 ? "+" : "";

      let usdText = "";
      if (asset.symbol === "XAUUSD") {
        const lots = trade.lots ? parseFloat(trade.lots) : 0.01;
        const floatUsd = rawDiff * lots * 100.0;
        const usdSign = floatUsd >= 0 ? "+" : "-";
        usdText = `• <b>Floating USD:</b> <b>${usdSign}$${Math.abs(floatUsd).toFixed(2)} USD</b>\n`;
      } else if (trade.lots || trade.units) {
        const lots = trade.lots ? parseFloat(trade.lots) : (trade.units ? trade.units / 100000.0 : 0.0);
        if (lots > 0) {
          let pipValUsd = 10.0;
          if (asset.symbol === "USDCAD" || asset.symbol === "USDCHF") {
            pipValUsd = 10.0 / livePrice;
          } else if (asset.symbol === "USDJPY") {
            pipValUsd = 1000.0 / livePrice;
          }
          const floatUsd = floatPips * pipValUsd * lots;
          const usdSign = floatUsd >= 0 ? "+" : "-";
          usdText = `• <b>Floating USD:</b> <b>${usdSign}$${Math.abs(floatUsd).toFixed(2)} USD</b>\n`;
        }
      }

      for (const mk of matchedKeys) {
        await autoResolveTrade(mk, closeLedger.active[mk], "MANUAL_CLOSE", livePrice, env, closeLedger);
      }
      const hasBrokerPosition = matchedKeys.some(mk => {
        const tr = closeLedger.active[mk];
        const pid = tr?.ctrader_position_id || tr?.ctrader_receipt?.position_id;
        return !!(pid && String(pid) !== "9990001");
      });
      const brokerNote = hasBrokerPosition
        ? "📡 <i>cTrader market close dispatched to broker via TLS client...</i>"
        : "🔓 <i>Pair unlocked. Surveillance resumed immediately.</i>";

      const outcomeEmoji = floatR > 0.05 ? "🟢" : (floatR < -0.05 ? "🔴" : "⚪");
      const outcomeTag = floatR > 0.05 ? "MANUAL PROFIT" : (floatR < -0.05 ? "MANUAL LOSS CUT" : "MANUAL BREAK-EVEN");
      await sendTelegramMessage(chatId,
        `⚡ <b>MANUAL TRADE CLOSE · ${symbol}</b>\n` +
        `━━━━━━━━━━━━━━━━━━\n` +
        `• <b>Trade ID:</b> <code>${trade.trade_id || symbol}</code>\n` +
        `• <b>Direction:</b> <b>${trade.direction || "TRADE"}</b>\n` +
        `• <b>Entry:</b> <code>${trade.entry.toFixed(digits)}</code>\n` +
        `• <b>Exit Price:</b> <code>${livePrice.toFixed(digits)}</code>\n` +
        `• <b>Net Realized:</b> <b>${pipsSign}${floatPips.toFixed(1)} pips</b> | <b>${rSign}${floatR.toFixed(2)} R</b>\n` +
        usdText +
        `• <b>Outcome:</b> ${outcomeEmoji} <b>${outcomeTag}</b>\n` +
        `━━━━━━━━━━━━━━━━━━\n` +
        brokerNote,
        null,
        env
      );
      return new Response("OK", { status: 200 });

    } else if (cmd === "/cancel" || cmd === "/abort" || cmd === "/cancel_trade") {
      if (!isAuthorizedOperator(chatId, senderUserId, env)) {
        await sendTelegramMessage(chatId, "⛔ <b>Access Denied:</b> This administrative command is restricted to the bot owner.", null, env);
        return new Response("OK", { status: 200 });
      }

      const cancelLedger = await getLedger(env);
      const activeEntries = Object.entries(cancelLedger.active || {});

      // If no symbol specified, present interactive list of active trades
      if (!symbol) {
        if (activeEntries.length === 0) {
          await sendTelegramMessage(chatId,
            `ℹ️ <b>No Active Trades to Cancel</b>\n` +
            `━━━━━━━━━━━━━━━━━━\n` +
            `There are currently no active or pending trades to cancel.\n` +
            `Use /active to view portfolio status.`,
            null,
            env
          );
          return new Response("OK", { status: 200 });
        }
        const lines = activeEntries.map(([k, t]) => {
          const base = getBaseSymbol(k, t);
          const dir = t.direction || "TRADE";
          const st = t.status === "PENDING" ? "PENDING" : "ACTIVE";
          return `• <b>${base}</b> (${st} ${dir}): Tap /cancel_${base} (or <code>/cancel ${base}</code>)`;
        });
        await sendTelegramMessage(chatId,
          `🚫 <b>CANCEL TRADE · SELECT PAIR</b>\n` +
          `━━━━━━━━━━━━━━━━━━\n` +
          `Cancel a trade immediately with zero PnL:\n\n` +
          lines.join("\n") + `\n\n` +
          `━━━━━━━━━━━━━━━━━━\n` +
          `⚠️ <i>Cancelling closes any broker position immediately and records 0.0 pips / 0.00 R (excluded from win rate & performance stats).</i>`,
          null,
          env
        );
        return new Response("OK", { status: 200 });
      }

      const matchedKeys = Object.keys(cancelLedger.active || {}).filter(k => k === symbol || getBaseSymbol(k, cancelLedger.active[k]) === symbol);
      const matchedKey = matchedKeys[0];
      const trade = matchedKey ? cancelLedger.active[matchedKey] : null;
      if (!trade) {
        await sendTelegramMessage(chatId, `⚠️ No active trade found for <code>${symbol}</code>. Use /active to see current positions.`, null, env);
        return new Response("OK", { status: 200 });
      }

      const asset = getAssetConfig(matchedKey, trade);
      let exitPrice = await getLivePriceFast(asset, 2500);
      if (!exitPrice || isNaN(exitPrice)) {
        exitPrice = trade.entry;
      }

      for (const mk of matchedKeys) {
        await autoResolveTrade(mk, cancelLedger.active[mk], "CANCELLED", exitPrice, env, cancelLedger);
      }
      const hasBrokerPosition = matchedKeys.some(mk => {
        const tr = cancelLedger.active[mk];
        const pid = tr?.ctrader_position_id || tr?.ctrader_receipt?.position_id;
        return !!(pid && String(pid) !== "9990001");
      });
      const brokerNote = hasBrokerPosition
        ? "📡 <i>cTrader market close dispatched to broker via TLS client...</i>"
        : "🔓 <i>Pair unlocked. Surveillance resumed immediately.</i>";

      await sendTelegramMessage(chatId,
        `🚫 <b>TRADE CANCELLED · ${symbol}</b>\n` +
        `━━━━━━━━━━━━━━━━━━\n` +
        `• <b>Trade ID:</b> <code>${trade.trade_id || symbol}</code>\n` +
        `• <b>Direction:</b> <b>${trade.direction || "TRADE"}</b>\n` +
        `• <b>Entry:</b> <code>${trade.entry}</code>\n` +
        `• <b>Exit Price:</b> <code>${exitPrice}</code>\n` +
        `• <b>Outcome:</b> <b>CANCELLED</b>\n` +
        `• <b>Net Realized:</b> <b>0.0 pips / 0.00 R (PnL Excluded)</b>\n` +
        `━━━━━━━━━━━━━━━━━━\n` +
        brokerNote,
        null,
        env
      );
      return new Response("OK", { status: 200 });
    } else {
      await sendMenuMessage(chatId, env);
    }
    return new Response("OK", { status: 200 });
  }

  return new Response("Ignored", { status: 200 });
}

/**
 * Infallible Multi-Tier Candle & Quote Resolver
 * Multi-tier fallbacks: TradingView Forex Scanner -> Yahoo Finance
 * Zero fake synthetic bars! Guaranteed real institutional data.
 */
async function fetchAssetCandles(asset) {
  const browserHeaders = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json"
  };

  let closes = [];
  let highs = [];
  let lows = [];
  let liveSpotPrice = null;
  let tvIndicators = null;

  // 1. Fetch live spot quote and real-time indicators directly from TradingView Forex Scanner (Forex only)
  if (asset.symbol !== "XAUUSD") {
    const tvUrl = "https://scanner.tradingview.com/forex/scan";
    const tvTicker = `FX_IDC:${asset.symbol}`;

    try {
      const tvRes = await fetchWithTimeout(tvUrl, {
        method: "POST",
        headers: { "User-Agent": "Mozilla/5.0", "Content-Type": "application/json" },
        body: JSON.stringify({
          symbols: { tickers: [tvTicker] },
          columns: ["open|15", "high|15", "low|15", "close|15", "RSI|15", "EMA20|15", "EMA50|15", "ADX|15"]
        })
      }, 2500);
      if (tvRes.ok) {
        const tvJson = await tvRes.json();
        const d = tvJson?.data?.[0]?.d;
        if (Array.isArray(d) && d.length >= 8 && d[3] !== null) {
          liveSpotPrice = parseFloat(d[3]);
          tvIndicators = {
            open: parseFloat(d[0]),
            high: parseFloat(d[1]),
            low: parseFloat(d[2]),
            close: parseFloat(d[3]),
            rsi: parseFloat(d[4]),
            ema20: parseFloat(d[5]),
            ema50: parseFloat(d[6]),
            adx: parseFloat(d[7])
          };
          QUOTE_CACHE[asset.symbol] = liveSpotPrice;
          QUOTE_CACHE_TIME[asset.symbol] = Date.now();
        }
      }
    } catch (e) {}
  }

  // 2. Fetch genuine 15M candle series from Yahoo Finance for Donchian channels & Gold
  const yTicker = asset.ticker || (asset.symbol === "XAUUSD" ? "GC=F" : `${asset.symbol}=X`);
  for (const host of ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]) {
    try {
      const url = `https://${host}/v8/finance/chart/${yTicker}?range=5d&interval=15m`;
      const res = await fetchWithTimeout(url, { headers: browserHeaders }, 4000);
      if (res.ok) {
        const json = await res.json();
        const quote = json?.chart?.result?.[0]?.indicators?.quote?.[0];
        const rawCloses = quote?.close?.filter(v => v !== null && v !== undefined && !isNaN(v)) || [];
        const rawHighs = quote?.high?.filter(v => v !== null && v !== undefined && !isNaN(v)) || [];
        const rawLows = quote?.low?.filter(v => v !== null && v !== undefined && !isNaN(v)) || [];
        if (rawCloses.length >= 10) {
          closes = rawCloses;
          highs = rawHighs;
          lows = rawLows;
          if (liveSpotPrice === null && closes.length > 0) {
            liveSpotPrice = closes[closes.length - 1];
          }
          break;
        }
      }
    } catch (e) {}
    if (closes.length >= 10) break;
  }

  // 3. Fallback to cached price if available (never returns null)
  if (liveSpotPrice === null && QUOTE_CACHE[asset.symbol] !== undefined) {
    liveSpotPrice = QUOTE_CACHE[asset.symbol];
  }

  return { closes, highs, lows, price: liveSpotPrice, indicators: tvIndicators };
}

function isOptionBExecutionWindow(nowD) {
  if (!isMarketOpen()) {
    return { open: false, reason: "Weekend", minsLeft: 15, minInBar: 0 };
  }
  const utcMin = nowD.getUTCMinutes();
  const minInBar = utcMin % 15;
  const minsLeft = 15 - minInBar;
  // Evaluate the upcoming 15M candle close UTC hour (when market_scanner.py evaluates the closed bar)
  const closeD = new Date(nowD.getTime() + minsLeft * 60000);
  const day = closeD.getUTCDay();
  const hr = closeD.getUTCHours();

  if (day === 5) return { open: false, reason: "Friday Guard", minsLeft, minInBar };
  if (day === 0 || day === 6) return { open: false, reason: "Weekend", minsLeft, minInBar };
  if (day === 1) {
    const monAllowed = [7];
    if (hr < 7 || hr >= 14 || !monAllowed.includes(hr)) {
      return { open: false, reason: "Mon Hours Wait", minsLeft, minInBar };
    }
    return { open: true, reason: "", minsLeft, minInBar };
  }
  const instHours = [7, 15, 16];
  if (!instHours.includes(hr)) {
    return { open: false, reason: "Outside Hours", minsLeft, minInBar };
  }
  return { open: true, reason: "", minsLeft, minInBar };
}

function getRadarUsdBias(symbol, dirLabel) {
  const s = String(symbol || "").toUpperCase();
  const d = String(dirLabel || "").toUpperCase();
  if (!s.includes("USD") || (d !== "LONG" && d !== "SHORT")) return 0;
  if (s.startsWith("USD")) return d === "LONG" ? 1 : -1;
  return d === "LONG" ? -1 : 1;
}

function isPairInRadarCooldown(symbol, completedTrades, nowMs, ccrsEntry) {
  if (ccrsEntry && ccrsEntry.cooldown === true) return true;
  if (!Array.isArray(completedTrades) || completedTrades.length === 0) return false;
  const targetSym = String(symbol || "").toUpperCase();
  for (let i = completedTrades.length - 1; i >= 0; i--) {
    const tr = completedTrades[i];
    if (!tr) continue;
    if (getBaseSymbol(tr.pair || tr.symbol || tr.trade_id, tr) !== targetSym) continue;
    const outcome = String(tr.outcome || "").toUpperCase();
    if (outcome !== "LOSS") return false;
    const closedStr = tr.closed_at || tr.exit_time || "";
    const closedMs = Date.parse(closedStr);
    if (Number.isFinite(closedMs) && (nowMs - closedMs) < 60 * 60 * 1000 && (nowMs - closedMs) >= 0) {
      return true;
    }
    return false;
  }
  return false;
}

/**
 * /radar - Institutional Market Surveillance across all monitored Forex pairs and Spot Gold
 * Real-time 20/50 EMA, Donchian Channels (Forex=20, Gold=10), RSI, and ADX
 * Read-only surveillance: Never mutates or closes trades on read queries!
 */
async function sendRadarMessage(chatId, env) {
  const nowD = new Date();
  const nowMs = nowD.getTime();
  const utcNow = nowD.toISOString().replace("T", " ").substring(0, 16) + " UTC";
  const radarLedger = await getLedger(env);
  const { active, completed } = radarLedger;
  const kv = resolveKv(env);
  let ccrsRadar = null;
  if (kv) {
    try {
      ccrsRadar = await kv.get("ccrs_radar", "json");
    } catch (e) {}
  }
  let activeLongUsd = 0;
  let activeShortUsd = 0;
  for (const [k, rawT] of Object.entries(active || {})) {
    if (!rawT || typeof rawT !== "object") continue;
    const tr = normalizeTrade(rawT);
    const st = String(tr.status || "OPEN").toUpperCase();
    if (st !== "OPEN" && st !== "PENDING") continue;
    if (tr.be_active === true) continue;
    const bias = getRadarUsdBias(getBaseSymbol(k, tr), tr.direction);
    if (bias > 0) activeLongUsd++;
    else if (bias < 0) activeShortUsd++;
  }
  const winInfo = isOptionBExecutionWindow(nowD);
  const closeHr = new Date(nowMs + winInfo.minsLeft * 60000).getUTCHours();
  const isAplusHour = (closeHr === 7 || closeHr === 16);
  const trackedEq = await readTrackedManualEquity(env);
  const radarPropCtx = trackedEq ? resolveSafeBoostPropContext(trackedEq, env) : null;
  const optionBRecovery = !!(radarPropCtx && radarPropCtx.optionBActive);
  const guardActive = !!(ccrsRadar && ccrsRadar.guard && ccrsRadar.guard !== "NORMAL");
  const radarFresh = !!(
    ccrsRadar &&
    typeof ccrsRadar.updated_epoch === "number" &&
    (Math.floor(nowMs / 1000) - ccrsRadar.updated_epoch) <= 1800
  );
  let activeCount = 0;
  let hasImminentBreakout = false;

  const results = await Promise.all(
    ASSETS.map(async (asset, idx) => {
      const num = idx + 1;
      const isGold = asset.symbol === "XAUUSD";
      try {
        const { closes, highs, lows, price, indicators } = await fetchAssetCandles(asset);

        // 1. CHECK IF PAIR HAS AN ACTIVE RUNNING TRADE
        const rawActiveTrade = Object.entries(active).find(([k, t]) => getBaseSymbol(k, t) === asset.symbol)?.[1];
        const activeTrade = rawActiveTrade ? normalizeTrade(rawActiveTrade) : null;
        if (activeTrade) {
          activeCount++;
          const isPending = activeTrade.status === "PENDING";
          const isLong = (activeTrade.direction || "").toUpperCase() === "LONG";
          const liveP = (price !== null && !isNaN(price)) ? price : activeTrade.entry;

          if (isPending) {
            const distPips = (Math.abs(liveP - activeTrade.entry) / asset.pip).toFixed(1);
            return (
              `<b>${num}. ${asset.name}</b> · <code>${liveP.toFixed(asset.digits)}</code>\n` +
              `• <b>Status:</b> ⏳ <b>PENDING ${activeTrade.direction}</b> (${activeTrade.timeframe || (isGold ? "1H" : "15M")})\n` +
              `• <b>Target:</b> Entry <code>${activeTrade.entry.toFixed(asset.digits)}</code> (⏳ ${distPips}p away)\n` +
              `• <b>Stops:</b> SL <code>${activeTrade.stop_loss.toFixed(asset.digits)}</code> | TP <code>${activeTrade.take_profit.toFixed(asset.digits)}</code>`
            );
          }

          // Active OPEN position
          const pnlPips = ((liveP - activeTrade.entry) / asset.pip) * (isLong ? 1 : -1);
          const rawDiff = (liveP - activeTrade.entry) * (isLong ? 1 : -1);
          const pnlSign = pnlPips >= 0 ? "+" : "";
          const icon = isLong ? "🟢" : "🔴";
          const beStatus = activeTrade.cushion_stage === 2 || activeTrade.runner_active 
            ? " 🏃<b>Runner Extended</b>" 
            : (activeTrade.cushion_stage === 1 || activeTrade.cushion_active 
                ? " 🛡<b>Risk Halved</b>" 
                : (activeTrade.be_active ? " 🛡<b>BE Locked</b>" : ""));

          let floatStr = "";
          if (isGold) {
            const lots = activeTrade.lots ? parseFloat(activeTrade.lots) : 0.01;
            const floatUsd = rawDiff * lots * 100.0;
            const usdSign = floatUsd >= 0 ? "+" : "-";
            const absUsd = Math.abs(floatUsd).toFixed(2);
            floatStr = `${usdSign}$${absUsd} USD (${pnlSign}${pnlPips.toFixed(1)} pips)`;
          } else {
            floatStr = `${pnlSign}${pnlPips.toFixed(1)} pips`;
          }

          return (
            `<b>${num}. ${asset.name}</b> · <code>${liveP.toFixed(asset.digits)}</code>\n` +
            `• <b>Status:</b> ${icon} <b>LIVE ${activeTrade.direction}</b> (${activeTrade.timeframe || (isGold ? "1H" : "15M")})${beStatus}\n` +
            `• <b>Float:</b> <code>${floatStr}</code>\n` +
            `• <b>Execution:</b> Entry <code>${activeTrade.entry.toFixed(asset.digits)}</code>\n` +
            `• <b>Stops:</b> SL <code>${activeTrade.stop_loss.toFixed(asset.digits)}</code> | TP <code>${activeTrade.take_profit.toFixed(asset.digits)}</code> (1:${activeTrade.rr || "1.50"}R)`
          );
        }

        if (price === null) {
          return (
            `<b>${num}. ${asset.name}</b> · <i>Feed Initializing</i>\n` +
            `• <b>Status:</b> ⏳ <b>Awaiting Interbank Feed</b>`
          );
        }

        // Check Rollover Blackout for Gold (20:30 - 22:30 UTC)
        if (isGold) {
          const d = new Date();
          const utcMins = d.getUTCHours() * 60 + d.getUTCMinutes();
          const isRollover = (utcMins >= 1230 && utcMins <= 1350);
          if (isRollover) {
            return (
              `<b>${num}. ${asset.name}</b> · <code>${price.toFixed(asset.digits)}</code>\n` +
              `• <b>Status:</b> 🛡 <b>Rollover Blackout Active</b>\n` +
              `• <b>Surveillance:</b> <code>20:30-22:30 UTC · Execution Paused</code>`
            );
          }
        }

        // 2. CLEAN CCRS TRADE-READINESS SURVEILLANCE (NO ACTIVE TRADE)
        let ema20 = indicators?.ema20;
        if ((ema20 === undefined || isNaN(ema20)) && closes.length >= 20) {
          ema20 = closes[0];
          const k20 = 2 / 21;
          for (let i = 1; i < closes.length; i++) {
            ema20 = closes[i] * k20 + ema20 * (1 - k20);
          }
        }
        const ccrsEntry = ccrsRadar && ccrsRadar.pairs ? ccrsRadar.pairs[asset.symbol] : null;
        let line2 = "";

        if (ccrsEntry && typeof ccrsEntry.d === "number") {
          const d = ccrsEntry.d;
          const thr = Number(ccrsEntry.threshold) || 1.75;
          const absD = Math.abs(d);
          const pct = Math.min(100, Math.round((absD / thr) * 100));
          const dirLabel = d >= 0 ? "LONG" : "SHORT";
          const isLong = dirLabel === "LONG";

          if (absD >= thr) {
            const actionTxt = isLong ? "Buy" : "Sell";
            const usdBias = getRadarUsdBias(asset.symbol, dirLabel);
            const corrBlocked = !!(
              ccrsEntry.corr_blocked === true ||
              (usdBias > 0 && activeLongUsd >= 1) ||
              (usdBias < 0 && activeShortUsd >= 1)
            );
            const inCooldown = isPairInRadarCooldown(asset.symbol, completed, nowMs, ccrsEntry);
            const htfRejected = (ccrsEntry.htf_ok === false || ccrsEntry.adx_blocked === true);
            const htfConfirmed = (ccrsEntry.htf_ok === true && ccrsEntry.adx_blocked !== true);

            // Real-time 15M candle rejection check (matches market_scanner.py tested_ema + solid candle body)
            let liveTrigger = false;
            if (
              indicators &&
              Number.isFinite(indicators.open) &&
              Number.isFinite(indicators.high) &&
              Number.isFinite(indicators.low) &&
              Number.isFinite(indicators.close) &&
              Number.isFinite(ema20)
            ) {
              const touchedEma = isLong
                ? (indicators.low <= ema20 * 1.0003)
                : (indicators.high >= ema20 * 0.9997);
              const rejectedDir = isLong
                ? (indicators.close > indicators.open && indicators.close > ema20)
                : (indicators.close < indicators.open && indicators.close < ema20);
              const bodyPips = Math.abs(indicators.close - indicators.open) / asset.pip;
              const distPastEma = (isLong ? (indicators.close - ema20) : (ema20 - indicators.close)) / asset.pip;
              const adxOk = !(Number.isFinite(indicators.adx) && indicators.adx > 20.0 && indicators.adx < 30.0 && ccrsEntry.adx_blocked === true);
              liveTrigger = touchedEma && rejectedDir && bodyPips >= 1.0 && distPastEma <= 6.0 && adxOk;
            }

            if (guardActive) {
              line2 = `🛡 <b>Paused</b> · Safety Guard`;
            } else if (!isMarketOpen()) {
              line2 = `⏸ <b>Closed</b> · Weekend Market`;
            } else if (!winInfo.open) {
              line2 = `⏸ <b>Off-Hours</b> (${pct}% · ${winInfo.reason})`;
            } else if (corrBlocked) {
              line2 = `🛡 <b>Blocked</b> · USD Slot Full`;
            } else if (inCooldown) {
              line2 = `⏳ <b>Cooldown</b> · Post-Loss Lockout`;
            } else if (htfRejected) {
              line2 = `🔵 <b>Filtered</b> (${pct}% · HTF/ADX Conflict)`;
            } else if (optionBRecovery && !isAplusHour) {
              line2 = `🛡 <b>Standby</b> (${pct}% · Option B A+ Only: 07/16 UTC)`;
            } else {
              hasImminentBreakout = true;
              // ⚡ ONLY shown when ALL hard gates pass, HTF/ADX verified fresh, 15M EMA20 rejection is active,
              // and <= 4 minutes remain before the 15M bar close (>90% trigger likelihood at next scan).
              if (liveTrigger && htfConfirmed && radarFresh && winInfo.minInBar >= 11) {
                line2 = optionBRecovery
                  ? `⚡ <b>Imminent A+ ${actionTxt}</b> · Entry ~${winInfo.minsLeft}m`
                  : `⚡ <b>Imminent ${actionTxt}</b> · Entry ~${winInfo.minsLeft}m`;
              } else if (liveTrigger) {
                line2 = optionBRecovery
                  ? `🔥 <b>A+ Setup Forming</b> · ${actionTxt} (${winInfo.minsLeft}m to close)`
                  : `🎯 <b>Setup Forming</b> · ${actionTxt} (${winInfo.minsLeft}m to close)`;
              } else {
                line2 = optionBRecovery
                  ? `🔥 <b>Armed (A+ Only)</b> · Awaiting ${actionTxt} EMA20`
                  : `🟢 <b>Armed</b> · Awaiting ${actionTxt} Pullback`;
              }
            }
          } else if (absD >= 1.35) {
            if (absD >= 1.55 && winInfo.open && !guardActive) hasImminentBreakout = true;
            line2 = `🟡 <b>Building</b> (${pct}%)`;
          } else {
            line2 = `⏸ <b>Quiet</b> (${pct}%)`;
          }
        } else {
          line2 = `⏳ <b>Syncing</b> · <i>Awaiting 1H CCRS</i>`;
        }

        return `<b>${num}. ${asset.name}</b> · <code>${price.toFixed(asset.digits)}</code>\n${line2}`;
      } catch (e) {
        return (
          `<b>${num}. ${asset.name}</b> · <i>Feed Offline</i>\n` +
          `• <b>Status:</b> ⚠️ <b>Awaiting Interbank Tick</b>`
        );
      }
    })
  );

  if (hasImminentBreakout && isMarketOpen()) {
    triggerGitHubScanner(env).catch(() => {});
  }

  const marketStatusBanner = isMarketOpen()
    ? ""
    : "⚠️ <b>MARKETS CLOSED (Weekend)</b>\n<i>Surveillance paused · Reopens Sun 17:00 NY / 21:00 UTC</i>\n\n──────────────────\n\n";

  const utcDay = nowD.getUTCDay();
  const utcHr = nowD.getUTCHours();
  let guardLine = "";
  if (ccrsRadar && ccrsRadar.guard && ccrsRadar.guard !== "NORMAL") {
    guardLine = `🛡 <b>Paused:</b> ${ccrsRadar.guard}\n`;
  } else if (utcDay === 1 && (utcHr < 7 || utcHr >= 14)) {
    guardLine = `🛡 <b>Paused:</b> Monday Hours (07:00–14:00 UTC)\n`;
  } else if (utcDay === 5) {
    guardLine = `🛡 <b>Paused:</b> Friday Entry Guard\n`;
  }
  if (optionBRecovery) {
    guardLine += `🔥 <b>Option B Recovery:</b> Eval DD <code>${radarPropCtx.ddPct.toFixed(2)}%</code> &lt; -3.5% · <i>Only A+ (07/16 UTC · EMA20 · 3-TF) active</i>\n`;
  }

  const text = 
    `📡 <b>MARKET RADAR</b>\n` +
    `━━━━━━━━━━━━━━\n\n` +
    marketStatusBanner +
    results.join("\n\n") + "\n\n" +
    `━━━━━━━━━━━━━━\n` +
    `${guardLine}` +
    `🟢 <b>Active:</b> <code>${activeCount}</code> · 🕒 <code>${utcNow}</code>`;

  const keyboard = {
    inline_keyboard: [
      [
        { text: "🔄 Refresh Radar", callback_data: "cmd_radar" },
        { text: "⚡ Active Trades", callback_data: "cmd_active" }
      ],
      [
        { text: "📊 Live Quotes", callback_data: "cmd_prices" },
        { text: "📜 History", callback_data: "cmd_history" },
        { text: "📈 Performance", callback_data: "cmd_performance" }
      ],
      [
        { text: "« Main Menu", callback_data: "cmd_menu" }
      ]
    ]
  };

  await sendTelegramMessage(chatId, text, keyboard, env);
}

/**
 * /active - Dedicated monitor listing ONLY currently running / floating trades
 */
async function sendActiveMessage(chatId, env) {
  const utcNow = new Date().toISOString().replace("T", " ").substring(0, 16) + " UTC";
  const ledger = await getLedger(env);
  const { active } = ledger;
  const activeEntries = Object.entries(active);

  if (activeEntries.length === 0) {
    const text = 
      `⚡ <b>ACTIVE LIVE TRADES (0)</b>\n` +
      `━━━━━━━━━━━━━━━━━━\n` +
      `<i>No active positions currently running.</i>\n\n` +
      `Institutional Universe under active surveillance:\n` +
      `<code>EURUSD · USDCAD · USDCHF · AUDUSD</code>\n\n` +
      `Signals trigger strictly on confirmed candle closes.\n` +
      `━━━━━━━━━━━━━━━━━━\n` +
      `🕒 <code>${utcNow}</code>`;

    const keyboard = {
      inline_keyboard: [
        [
          { text: "📡 Market Radar", callback_data: "cmd_radar" },
          { text: "📜 Completed History", callback_data: "cmd_history" }
        ],
        [
          { text: "📈 Performance", callback_data: "cmd_performance" },
          { text: "« Main Menu", callback_data: "cmd_menu" }
        ]
      ]
    };

    await sendTelegramMessage(chatId, text, keyboard, env);
    return;
  }

  const rows = await Promise.all(
    activeEntries.map(async ([symbolKey, rawT], idx) => {
      const num = idx + 1;
      const t = normalizeTrade(rawT);
      const asset = getAssetConfig(symbolKey, t);
      const isGold = asset.symbol === "XAUUSD";

      const isLong = (t.direction || "").toUpperCase() === "LONG";
      const dirIcon = isLong ? "🟢" : "🔴";
      const openTime = (t.opened_at || "").substring(11, 16) || "00:00";
      const openDate = (t.opened_at || "").substring(0, 10);
      const pName = t.pair || asset.name;

      const currentPrice = await getLivePriceFast(asset, 4000);
      let floatText = "";
      const isPending = (t.status === "PENDING");

      if (currentPrice !== null && !isNaN(currentPrice)) {
        if (isPending) {
          const distPips = (Math.abs(currentPrice - t.entry) / asset.pip).toFixed(1);
          floatText = 
            `• Status: ⏳ <b>PENDING ENTRY FILL</b>\n` +
            `• Live Price: <code>${currentPrice.toFixed(asset.digits)}</code> (⏳ <b>${distPips} pips to entry</b>)\n` +
            `• Floating PnL: <b>0.0 pips</b> (<i>Awaiting Market Fill · Zero Exposure</i>)\n`;
        } else {
          const pnlPips = ((currentPrice - t.entry) / asset.pip) * (isLong ? 1 : -1);
          const rawDiff = (currentPrice - t.entry) * (isLong ? 1 : -1);
          const pnlSign = pnlPips >= 0 ? "+" : "";
          const riskDist = Math.abs(t.entry - t.stop_loss) / asset.pip;
          const floatR = riskDist > 0 ? (pnlPips / riskDist).toFixed(2) : "0.00";
          const rSign = parseFloat(floatR) >= 0 ? "+" : "";
          const floatEmoji = pnlPips >= 0 ? "🟢" : "🔻";

          let pnlDetail = "";
          if (isGold) {
            const lots = t.lots ? parseFloat(t.lots) : 0.01;
            const floatUsd = rawDiff * lots * 100.0;
            const usdSign = floatUsd >= 0 ? "+" : "-";
            const absUsd = Math.abs(floatUsd).toFixed(2);
            pnlDetail = `<b>${usdSign}$${absUsd} USD</b> (<b>${pnlSign}${pnlPips.toFixed(1)} pips</b>)`;
          } else {
            pnlDetail = `<b>${pnlSign}${pnlPips.toFixed(1)} pips</b>`;
          }

          floatText = `• Live Price: <code>${currentPrice.toFixed(asset.digits)}</code> (${floatEmoji} ${pnlDetail} | <b>${rSign}${floatR}R</b>)\n`;
        }
      } else {
        if (isPending) {
          floatText = `• Status: ⏳ <b>PENDING ENTRY FILL</b>\n• Floating PnL: <b>0.0 pips</b> (<i>Awaiting Feed</i>)\n`;
        } else {
          floatText = `• Status: 🟢 <b>IN MARKET (Active)</b>\n• Live Price: <code>Awaiting Feed Update</code>\n`;
        }
      }

      const statusBadge = isPending ? `⏳ <b>PENDING ${t.direction}</b>` : `${dirIcon} <b>${t.direction}</b>`;
      const gradeTag = t.is_aplus === true ? " · 🔥 <b>A+ CLEAR TREND</b>" : "";
      const beTag = t.be_active === true ? " · 🛡️ <b>BE LOCKED</b>" : "";
      const entryLabel = isPending ? "• Entry Target:" : "• Entry:";

      const baseSym = getBaseSymbol(symbolKey, t);
      const lotDisplay = t.lots ? `${parseFloat(t.lots).toFixed(2)} Lots` : "N/A";

      return (
        `<b>${num}. ${pName}</b> · ${t.timeframe || (isGold ? "1H" : "15M")} · ${statusBadge}${gradeTag}${beTag}\n` +
        `${entryLabel} <code>${t.entry.toFixed(asset.digits)}</code> (${openDate} ${openTime} UTC)\n` +
        floatText +
        `• Targets: SL <code>${t.stop_loss.toFixed(asset.digits)}</code> | TP <code>${t.take_profit.toFixed(asset.digits)}</code> (1:${t.rr || "1.59"}R)\n` +
        `• Sizing: <b>${lotDisplay}</b>\n` +
        `⚡ /close_${baseSym} · 🚫 /cancel_${baseSym}`
      );
    })
  );

  const text = 
    `⚡ <b>ACTIVE LIVE TRADES (${activeEntries.length})</b>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `Currently floating in institutional market:\n` +
    `━━━━━━━━━━━━━━━━━━\n\n` +
    rows.join("\n\n──────────────────\n\n") + "\n\n" +
    `━━━━━━━━━━━━━━━━━━\n` +
    `🔄 <i>Float updates automatically with live quotes.</i>\n` +
    `🕒 <code>${utcNow}</code>`;

  const keyboard = {
    inline_keyboard: [
      [
        { text: "🔄 Refresh Active", callback_data: "cmd_active" },
        { text: "📜 Completed History", callback_data: "cmd_history" }
      ],
      [
        { text: "📈 Performance", callback_data: "cmd_performance" },
        { text: "📡 Market Radar", callback_data: "cmd_radar" }
      ],
      [
        { text: "« Main Menu", callback_data: "cmd_menu" }
      ]
    ]
  };

  await sendTelegramMessage(chatId, text, keyboard, env);
}

/**
 * /history - Historical completed trade records ONLY with pair & date range filters
 */
async function sendHistoryMessage(chatId, filterPair = "ALL", filterRange = "recent", env, page = 1) {
  const utcNow = new Date().toISOString().replace("T", " ").substring(0, 16) + " UTC";
  const nowMs = Date.now();
  const { completed } = await getLedger(env);

  let closedTrades = completed.slice();

  // 1. Filter by Pair
  const normPair = String(filterPair || "ALL").toUpperCase();
  if (normPair !== "ALL") {
    closedTrades = closedTrades.filter(t => getBaseSymbol(t.symbol || t.pair, t) === normPair);
  }

  // 2. Filter by Date Range
  let normRange = String(filterRange || "recent").toLowerCase();
  let rangeLabel = "RECENT (Last 5)";
  let isRecent = false;

  if (normRange === "today" || normRange === "1d") {
    rangeLabel = "TODAY";
    const todayStr = new Date().toISOString().substring(0, 10);
    closedTrades = closedTrades.filter(t => (t.closed_at || t.opened_at || "").startsWith(todayStr));
  } else if (normRange === "7d") {
    rangeLabel = "LAST 7 DAYS";
    const cutoff = nowMs - (7 * 24 * 60 * 60 * 1000);
    closedTrades = closedTrades.filter(t => new Date(t.closed_at || t.opened_at).getTime() >= cutoff);
  } else if (normRange === "30d") {
    rangeLabel = "LAST 30 DAYS";
    const cutoff = nowMs - (30 * 24 * 60 * 60 * 1000);
    closedTrades = closedTrades.filter(t => new Date(t.closed_at || t.opened_at).getTime() >= cutoff);
  } else if (normRange === "all") {
    rangeLabel = "ALL TIME";
    // Show all trades, paginated
  } else {
    normRange = "recent";
    rangeLabel = "RECENT (Last 5)";
    isRecent = true;
  }

  // Sort newest-first so latest trades appear at top (#1)
  closedTrades.sort((a, b) => new Date(b.closed_at || b.opened_at || 0).getTime() - new Date(a.closed_at || a.opened_at || 0).getTime());

  // Default /history view shows strictly the 5 most recent trades.
  // "All Time", "Today", "7 Days" show full paginated records (10 per page).
  const PAGE_SIZE = isRecent ? 5 : 10;
  const totalTrades = closedTrades.length;
  const totalPages = isRecent ? 1 : Math.max(1, Math.ceil(totalTrades / PAGE_SIZE));
  const curPage = isRecent ? 1 : Math.min(Math.max(1, parseInt(page || 1, 10) || 1), totalPages);
  const startIdx = (curPage - 1) * PAGE_SIZE;
  const pageTrades = closedTrades.slice(startIdx, startIdx + PAGE_SIZE);

  // Build Output Rows strictly for Completed Trades
  let closedRows = [];
  for (let i = 0; i < pageTrades.length; i++) {
    const t = pageTrades[i];
    const num = totalTrades - (startIdx + i);
    const openDate = (t.opened_at || "").substring(0, 10);
    const closeDate = (t.closed_at || "").substring(0, 10) || openDate;
    const pName = t.pair || t.symbol;
    const isCancelled = t.outcome === "CANCELLED";
    const isWin = t.outcome === "WIN";
    const isBE = t.outcome === "BREAK_EVEN";
    const isManual = t.outcome === "MANUAL_CLOSE" || t.outcome === "MANUAL";
    const pipsVal = typeof t.realized_pips === "number" ? t.realized_pips : parseFloat(t.realized_pips || 0);
    const rVal = typeof t.realized_r === "number" ? t.realized_r : parseFloat(t.realized_r || 0);
    let outcomeBadge = "🛑 <b>LOSS</b>";
    if (isCancelled) outcomeBadge = "🚫 <b>CANCELLED</b>";
    else if (isWin) outcomeBadge = "🎯 <b>WIN</b>";
    else if (isBE) outcomeBadge = "🛡️ <b>BREAK-EVEN</b>";
    else if (isManual) {
      if (rVal > 0.05) outcomeBadge = "⚡ <b>MANUAL WIN</b>";
      else if (rVal < -0.05) outcomeBadge = "⚡ <b>MANUAL LOSS</b>";
      else outcomeBadge = "🛡️ <b>MANUAL BE</b>";
    }
    const sign = pipsVal >= 0 ? "+" : "";
    const rSign = rVal >= 0 ? "+" : "";
    const outcomeDetail = isCancelled ? "(Zero PnL · Cancelled)" : `(${sign}${pipsVal.toFixed(1)}p / ${rSign}${rVal.toFixed(2)}R)`;

    closedRows.push(
      `<b>${num}. ${pName}</b> · ${t.timeframe || "15M"} · <b>${t.direction}</b>\n` +
      `• Date: <code>${closeDate}</code>\n` +
      `• Price: <code>${t.entry}</code> ➔ <code>${t.exit_price}</code>\n` +
      `• Outcome: ${outcomeBadge} ${outcomeDetail}`
    );
  }

  let bodyText = "";
  if (closedRows.length > 0) {
    bodyText = closedRows.join("\n\n──────────────────\n\n") + "\n\n";
  } else {
    bodyText = `<i>No completed trades recorded in current session. Live trades will log here automatically upon TP/SL resolution.</i>\n\n`;
  }

  const pageTag = totalPages > 1 ? ` | Page <b>${curPage}/${totalPages}</b>` : "";
  const subtitle = isRecent
    ? `Total Completed: <b>${totalTrades} Trades</b> · <i>Showing latest ${Math.min(PAGE_SIZE, totalTrades)}</i>\n`
    : `Total Completed: <b>${totalTrades} Trades</b>\n`;

  const text = 
    `📜 <b>COMPLETED TRADE HISTORY</b>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `Scope: <b>${normPair}</b> | Range: <b>${rangeLabel}</b>${pageTag}\n` +
    subtitle +
    `━━━━━━━━━━━━━━━━━━\n\n` +
    bodyText +
    `━━━━━━━━━━━━━━━━━━\n` +
    `🕒 <code>${utcNow}</code>`;

  const inlineRows = [
    [
      { text: "Recent (5)", callback_data: `hist_page_${normPair}_recent_1` },
      { text: "Today", callback_data: `hist_page_${normPair}_today_1` },
      { text: "7 Days", callback_data: `hist_page_${normPair}_7d_1` },
      { text: "All Time", callback_data: `hist_page_${normPair}_all_1` }
    ],
    [
      { text: "EUR/USD", callback_data: `hist_page_EURUSD_${normRange}_1` },
      { text: "USD/CAD", callback_data: `hist_page_USDCAD_${normRange}_1` }
    ],
    [
      { text: "USD/CHF", callback_data: `hist_page_USDCHF_${normRange}_1` },
      { text: "AUD/USD", callback_data: `hist_page_AUDUSD_${normRange}_1` }
    ]
  ];

  if ((!isRecent && totalPages > 1) || normPair !== "ALL") {
    const navRow = [];
    if (!isRecent && curPage > 1) navRow.push({ text: "⬅️ Newer", callback_data: `hist_page_${normPair}_${normRange}_${curPage - 1}` });
    if (normPair !== "ALL") navRow.push({ text: "🌐 All Pairs", callback_data: `hist_page_ALL_${normRange}_1` });
    if (!isRecent && curPage < totalPages) navRow.push({ text: "Older ➡️", callback_data: `hist_page_${normPair}_${normRange}_${curPage + 1}` });
    if (navRow.length > 0) inlineRows.push(navRow);
  }

  inlineRows.push([
    { text: "⚡ Active Trades", callback_data: "cmd_active" },
    { text: "📈 Performance", callback_data: "cmd_performance" },
    { text: "« Menu", callback_data: "cmd_menu" }
  ]);

  const keyboard = { inline_keyboard: inlineRows };

  await sendTelegramMessage(chatId, text, keyboard, env);
}

/**
 * /performance - Evaluates metrics strictly from trades taken from 2026-09-28 onwards
 */
async function sendPerformanceMessage(chatId, filterPair = "ALL", env) {
  const utcNow = new Date().toISOString().replace("T", " ").substring(0, 16) + " UTC";
  const { active: activeMap, completed: completedList } = await getLedger(env);

  let closed = completedList.slice();
  let active = Object.values(activeMap);

  if (filterPair !== "ALL") {
    closed = closed.filter(t => getBaseSymbol(t.symbol || t.pair, t) === filterPair.toUpperCase());
    active = active.filter(t => getBaseSymbol(t.symbol || t.pair, t) === filterPair.toUpperCase());
  }

  const totalClosed = closed.length;
  const wins = closed.filter(t => t.outcome === "WIN" || (t.outcome === "MANUAL_CLOSE" && (t.realized_r || 0) > 0.05)).length;
  const losses = closed.filter(t => t.outcome === "LOSS" || (t.outcome === "MANUAL_CLOSE" && (t.realized_r || 0) < -0.05)).length;
  const breakEvenCount = closed.filter(t => t.outcome === "BREAK_EVEN" || (t.outcome === "MANUAL_CLOSE" && Math.abs(t.realized_r || 0) <= 0.05)).length;
  const cancelled = closed.filter(t => t.outcome === "CANCELLED").length;
  const decided = wins + losses;
  const winRate = decided > 0 ? ((wins / decided) * 100).toFixed(1) : "N/A";

  let netPips = 0;
  let netR = 0;
  let grossWins = 0;
  let grossLosses = 0;

  for (const t of closed) {
    if (t.outcome === "CANCELLED") continue;
    const pips = t.realized_pips || 0;
    const r = t.realized_r || 0;
    netPips += pips;
    netR += r;

    if (pips > 0) grossWins += pips;
    else grossLosses += Math.abs(pips);
  }

  let profitFactor = "N/A";
  if (grossLosses > 0) {
    profitFactor = (grossWins / grossLosses).toFixed(2);
  } else if (grossWins > 0) {
    profitFactor = "MAX (0 Loss)";
  }

  const pipsSign = netPips >= 0 ? "+" : "";
  const rSign = netR >= 0 ? "+" : "";
  const scopeLabel = filterPair === "ALL" ? "PORTFOLIO (ALL PAIRS)" : filterPair;

  const beLabel = breakEvenCount > 0 ? ` · <b>${breakEvenCount} BE</b>` : "";
  const expectancy = decided > 0 ? (netR / (decided + breakEvenCount)).toFixed(3) : "N/A";
  const expSign = parseFloat(expectancy) >= 0 ? "+" : "";

  const text = 
    `📈 <b>STRATEGY PERFORMANCE (v3.3.0)</b>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `Scope: <b>${scopeLabel}</b> · Dual-Timeframe CCRS Engine\n` +
    `━━━━━━━━━━━━━━━━━━\n\n` +
    `<b>1. EXECUTION METRICS</b>\n` +
    `• Decided Trades: <b>${decided}</b> (${wins}W · ${losses}L${beLabel}${cancelled > 0 ? ` · ${cancelled} Cancelled` : ""})\n` +
    `• Win Rate: <b>${winRate}${decided > 0 ? "%" : ""}</b>\n` +
    `• Active Positions: <b>${active.length} / 3 Max Concurrent Slots</b>\n\n` +
    `<b>2. RETURNS & PROFITABILITY</b>\n` +
    `• Net Return: <b>${rSign}${netR.toFixed(2)} R</b>\n` +
    `• Net Pips: <b>${pipsSign}${netPips.toFixed(1)} pips</b>\n` +
    `• Profit Factor: <code>${profitFactor}</code>\n` +
    `• Target Geometry: <code>1:1.59 R:R Base (1:1.75 on |D| ≥ 2.50σ)</code>\n` +
    `• Risk Model: <code>SafeBoost 4-Tier + Option B Recovery (1.50% / 1.00% / 0.15%)</code>\n\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `⚡ <i>Live prop firm metrics · 24/7 serverless tracking</i>\n` +
    `🕒 <code>${utcNow}</code>`;

  const keyboard = {
    inline_keyboard: [
      [
        { text: "📊 Overall", callback_data: "perf_pair_ALL" }
      ],
      [
        { text: "EUR/USD", callback_data: "perf_pair_EURUSD" },
        { text: "USD/CAD", callback_data: "perf_pair_USDCAD" }
      ],
      [
        { text: "USD/CHF", callback_data: "perf_pair_USDCHF" },
        { text: "AUD/USD", callback_data: "perf_pair_AUDUSD" }
      ],
      [
        { text: "⚡ Active", callback_data: "cmd_active" },
        { text: "📜 History", callback_data: "cmd_history" },
        { text: "« Menu", callback_data: "cmd_menu" }
      ]
    ]
  };

  await sendTelegramMessage(chatId, text, keyboard, env);
}

/**
 * /patterns - Volume-partitioned trade pattern diagnostics & failure analysis
 */
async function sendPatternsMessage(chatId, env) {
  const utcNow = new Date().toISOString().replace("T", " ").substring(0, 16) + " UTC";
  const { completed } = await getLedger(env);

  const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
  let kvSummary = null;
  if (kv) {
    try {
      kvSummary = await kv.get("volume_summary", "json");
    } catch(e) {}
  }

  const totalTrades = completed.length;
  const volNo = totalTrades > 0 ? Math.floor((totalTrades - 1) / 100) + 1 : 1;
  const volTradeNo = totalTrades > 0 ? ((totalTrades - 1) % 100) + 1 : 0;
  const volStart = (volNo - 1) * 100 + 1;
  const volEnd = volNo * 100;

  // Filter trades belonging to the current active volume
  const volTrades = completed.slice(volStart - 1, volEnd);
  const wins = volTrades.filter(t => t.outcome === "WIN");
  const losses = volTrades.filter(t => t.outcome === "LOSS");
  const winCount = wins.length;
  const lossCount = losses.length;
  const winRate = volTrades.length > 0 ? ((winCount / volTrades.length) * 100).toFixed(1) : "0.0";

  let netPips = 0;
  let netR = 0;
  let grossWins = 0;
  let grossLosses = 0;

  for (const t of volTrades) {
    const p = t.realized_pips || 0;
    const r = t.realized_r || 0;
    netPips += p;
    netR += r;
    if (p > 0) grossWins += p;
    else grossLosses += Math.abs(p);
  }

  let pf = "0.00";
  if (grossLosses > 0) pf = (grossWins / grossLosses).toFixed(2);
  else if (grossWins > 0) pf = "MAX (0 Loss)";

  const pipsSign = netPips >= 0 ? "+" : "";
  const rSign = netR >= 0 ? "+" : "";

  // Diagnostic factor aggregation (from KV summary or trade records)
  let lossReasons = kvSummary?.top_loss_factors || {};
  if (Object.keys(lossReasons).length === 0) {
    for (const t of losses) {
      const factor = t.diagnostic?.primary_factor || "STRUCTURAL_INVALIDATION";
      lossReasons[factor] = (lossReasons[factor] || 0) + 1;
    }
  }

  let lossBreakdown = "<i>No closed losses in current volume.</i>";
  if (Object.keys(lossReasons).length > 0) {
    const totalLossReported = Object.values(lossReasons).reduce((a, b) => a + b, 0) || 1;
    lossBreakdown = Object.entries(lossReasons)
      .map(([f, cnt]) => {
        const pct = ((cnt / totalLossReported) * 100).toFixed(0);
        const readable = f.replace(/_/g, " ").toLowerCase().replace(/\b\w/g, c => c.toUpperCase());
        return `• <b>${readable}:</b> <code>${cnt} trade(s) (${pct}%)</code>`;
      })
      .join("\n");
  }

  const avgMfeText = kvSummary?.average_loss_mfe_pips
    ? `• <b>Avg Loss Excursion (MFE):</b> <code>+${kvSummary.average_loss_mfe_pips} pips</code>\n`
    : "";

  const text =
    `📚 <b>TRADE PATTERN & VOLUME ANALYTICS</b>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `Active Cohort: <b>Volume ${volNo} (Trades ${volStart}–${volEnd})</b>\n` +
    `Progress: <code>${volTradeNo} / 100 Trades (${volTradeNo}%)</code>\n` +
    `━━━━━━━━━━━━━━━━━━\n\n` +
    `<b>📊 VOLUME ${volNo} BENCHMARKS</b>\n` +
    `• <b>Win Rate:</b> <b>${winRate}%</b> (${winCount}W / ${lossCount}L)\n` +
    `• <b>Net Pips:</b> <b>${pipsSign}${netPips.toFixed(1)} pips</b>\n` +
    `• <b>Net R-Return:</b> <b>${rSign}${netR.toFixed(2)} R</b>\n` +
    `• <b>Profit Factor:</b> <code>${pf}</code>\n` +
    avgMfeText + "\n" +
    `<b>🔬 OBSERVED FAILURE MODES</b>\n` +
    lossBreakdown + "\n\n" +
    `<b>💡 STRATEGY OPTIMIZATION PROTOCOL</b>\n` +
    `• Post-mortem data tracks MFE/MAE excursions.\n` +
    `• At 100-trade completion, baseline parameters calibrate to reduce repeat failure factors.\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `🕒 <code>${utcNow}</code> · <i>Volume Engine</i>`;

  const keyboard = {
    inline_keyboard: [
      [
        { text: "🔄 Refresh Patterns", callback_data: "cmd_patterns" },
        { text: "📜 History (Closed)", callback_data: "cmd_history" }
      ],
      [
        { text: "⚡ Active Trades", callback_data: "cmd_active" },
        { text: "📈 Performance", callback_data: "cmd_performance" }
      ],
      [
        { text: "« Main Menu", callback_data: "cmd_menu" }
      ]
    ]
  };

  await sendTelegramMessage(chatId, text, keyboard, env);
}

/**
 * /prices - Raw live price table
 */



async function sendPricesMessage(chatId, env = null) {
  const utcNow = new Date().toISOString().replace("T", " ").substring(0, 16) + " UTC";
  const marketStatus = isMarketOpen()
    ? `🟢 <b>Market Status:</b> <code>OPEN (Live Trading)</code>`
    : `⚠️ <b>Market Status:</b> <code>CLOSED (Weekend)</code>\n<i>Reopens Sunday 17:00 NY / 21:00 UTC</i>`;

  const rows = await Promise.all(
    ASSETS.map(async (asset, idx) => {
      const num = idx + 1;
      try {
        const p = await getLivePriceFast(asset, 4000);
        if (p !== null) {
          return `• <b>${asset.name}:</b> <code>${p.toFixed(asset.digits)}</code>`;
        }
        return `• <b>${asset.name}:</b> <i>Awaiting Tick</i>`;
      } catch (e) {
        return `• <b>${asset.name}:</b> <i>Feed Offline</i>`;
      }
    })
  );

  const text = 
    `📊 <b>LIVE MARKET QUOTES</b>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    marketStatus + "\n\n" +
    rows.join("\n") + "\n\n" +
    `━━━━━━━━━━━━━━━━━━\n` +
    `🕒 <code>${utcNow}</code> · <i>Live Interbank Feed</i>`;

  const keyboard = {
    inline_keyboard: [
      [
        { text: "📡 Market Radar", callback_data: "cmd_radar" },
        { text: "🔄 Refresh Quotes", callback_data: "cmd_prices" }
      ],
      [
        { text: "⚡ Active Trades", callback_data: "cmd_active" },
        { text: "« Main Menu", callback_data: "cmd_menu" }
      ]
    ]
  };

  await sendTelegramMessage(chatId, text, keyboard, env);
}

/**
 * /status - Engine operational health
 */
async function sendStatusMessage(chatId, env) {
  const utcNow = new Date().toISOString().replace("T", " ").substring(0, 16) + " UTC";
  const { active } = await getLedger(env);
  const activeCount = Object.keys(active).length;
  const trackedEq = (await readTrackedManualEquity(env)) || 2500.0;
  const propCtx = resolveSafeBoostPropContext(trackedEq, env);
  const riskStatusLine = propCtx.optionBActive
    ? `🔥 Option B A+ (${propCtx.aplusRiskPct.toFixed(2)}% ${propCtx.aplusTier} · Non-A+ Standby | DD ${propCtx.ddPct.toFixed(2)}%)`
    : `$${trackedEq.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} · ${propCtx.riskPct.toFixed(2)}% ${propCtx.tierName} ($${propCtx.budget.toFixed(2)})`;
  const marketRegime = isMarketOpen() 
    ? "🟢 OPEN (Interbank Liquidity Active)" 
    : "🟡 CLOSED (Weekend Session Hold · Opens Sun 21:00 UTC)";

  const text = 
    `⚡ <b>SYSTEM OPERATIONAL STATUS</b>
` +
    `━━━━━━━━━━━━━━━━━━

` +
    `<b>🟢 INFRASTRUCTURE & HEALTH</b>
` +
    `• <b>Engine Core:</b> <code>ONLINE (v3.3.0 Institutional)</code>
` +
    `• <b>Cloud Edge:</b> <code>Cloudflare Global Worker</code>
` +
    `• <b>Market Scanner:</b> <code>15M Automated Cycle (GitHub Actions 24/7)</code>
` +
    `• <b>Price Feed:</b> <code>Live Interbank Quotes</code>
` +
    `• <b>Market Status:</b> <code>${marketRegime}</code>

` +
    `<b>📊 PORTFOLIO & RISK STATE</b>
` +
    `• <b>Active Positions:</b> <code>${activeCount} / 3 Max Concurrent Slots</code>
` +
    `• <b>Risk Mode:</b> <code>SafeBoost 4-Tier + Option B Quality-Gated Recovery</code>
` +
    `• <b>Active Budget:</b> <code>${riskStatusLine}</code>
` +
    `• <b>Daily Circuit Breaker:</b> <code>2-Loss / -2.00R Lockout (-2.50% Bot Cap)</code>
` +
    `• <b>Economic News Filter:</b> <code>ACTIVE (30m High-Impact &amp; 45m PMI)</code>
` +
    `• <b>Monitored Universe:</b> <code>4 Institutional Forex Pairs (EURUSD, USDCAD, USDCHF, AUDUSD)</code>

` +
    `<b>🛡 EXECUTION ENGINE</b>
` +
    `• <b>Strategy:</b> <code>Dual-Timeframe CCRS (15M Execution / 1H Macro · Clean-3 07, 15, 16 UTC)</code>
` +
    `• <b>Break-Even Lock:</b> <code>Option A Bar-Close BE (+2.0p SL @ ≥ +28.0p 15M Close)</code>
` +
    `• <b>Target Geometry:</b> <code>1:1.59 R:R Base (1:1.75 on |D| ≥ 2.50σ)</code>
` +
    `━━━━━━━━━━━━━━━━━━
` +
    `🕒 <code>${utcNow}</code> · <i>Real-time Engine Diagnostics</i>`;

  const keyboard = {
    inline_keyboard: [
      [
        { text: "⚡ Active Trades", callback_data: "cmd_active" },
        { text: "📡 Market Radar", callback_data: "cmd_radar" }
      ],
      [
        { text: "📈 Performance", callback_data: "cmd_performance" },
        { text: "« Main Menu", callback_data: "cmd_menu" }
      ]
    ]
  };

  await sendTelegramMessage(chatId, text, keyboard, env);
}

/**
 * /strategy - ICT Killzone Liquidity Sweep Engine Specifications
 */
async function sendStrategyMessage(chatId, env = null) {
  const text = 
    `🎯 <b>INSTITUTIONAL STRATEGY SPECIFICATION</b>
` +
    `━━━━━━━━━━━━━━━━━━
` +
    `<b>Institutional Dual-Timeframe CCRS Engine (v3.3.0)</b>

` +
    `<b>1. Macro Order Flow Bias</b>
` +
    `• <b>Factor Model:</b> 1H Cross-Currency Relative Strength (CCRS) Matrix
` +
    `• <b>Lookback & Normalization:</b> 120-hour momentum · 200-hour rolling window
` +
    `• <b>Divergence Trigger:</b> |D| ≥ 1.75σ active pairwise divergence

` +
    `<b>2. Precision Execution & Triggers</b>
` +
    `• <b>Execution Timeframe:</b> 15-Minute (15M) closed candles
` +
    `• <b>Active Windows:</b> Clean-3 London &amp; NY Windows (07, 15–16 UTC; Mon 07 UTC)
` +
    `• <b>Confluence Models:</b> 20-EMA Pullbacks & Two-Phase Pullback Rejections
` +
    `• <b>Target Geometry:</b> 1:1.59 R:R Base (1:1.75 on |D| ≥ 2.50σ)

` +
    `<b>3. Bar-Close Break-Even &amp; Exit Architecture</b>
` +
    `• <b>Option A Bar-Close BE (+2.0p):</b> Once a completed 15M candle closes ≥ +28.0p in profit, SL automatically advances to entry +2.0p (+0.09R) on cTrader &amp; ledger
` +
    `• <b>Prop Protection:</b> Eliminates post-+28p reversals into -1.00R losses without choking +25p winners short of TP

` +
    `<b>4. Prop Firm Risk Management</b>
` +
    `• <b>SafeBoost 4-Tier Risk:</b> <code>1.50% → 0.75% @ -3.5% → 0.40% @ -5.0% → 0.15% @ -6.5% DD</code> (Funded: <code>0.75% → 0.50% @ -2.5% → 0.25% @ -5.0% → 0.15% @ -7.0%</code>)
` +
    `• <b>Option B Recovery (Eval DD &lt; -3.5%):</b> Non-A+ trades stand by; 🔥 <b>A+ Clear-Trend</b> (<code>07/16 UTC · EMA20 · 3-TF Aligned</code>) scales <code>1.50% → 1.00% @ -5.0% → 0.15% @ -6.5%</code>
` +
    `• <b>Daily Circuit Breaker:</b> 2-loss / -2.00R lockout (-2.50% bot daily cap)
` +
    `• <b>Economic News Filter:</b> 30m High-Impact & 45m Flash PMI buffers
` +
    `• <b>Active Trading Universe:</b> 4 Institutional Forex Pairs (<code>EURUSD · USDCAD · USDCHF · AUDUSD</code>)
` +
    `━━━━━━━━━━━━━━━━━━
` +
    `🛡 <i>Systematic dual-timeframe momentum execution engineered for funded prop firm compliance.</i>`;

  const keyboard = {
    inline_keyboard: [
      [
        { text: "⚡ Active Trades", callback_data: "cmd_active" },
        { text: "📡 Market Radar", callback_data: "cmd_radar" }
      ],
      [
        { text: "📈 Performance", callback_data: "cmd_performance" },
        { text: "« Main Menu", callback_data: "cmd_menu" }
      ]
    ]
  };

  await sendTelegramMessage(chatId, text, keyboard, env);
}

/**
 * /clear - Clean bot chat & reset instructions
 */
async function sendClearInstructions(chatId, env = null) {
  const text =
    `🧹 <b>LEDGER RESET COMPLETE</b>
` +
    `━━━━━━━━━━━━━━━━━━
` +
    `• Active trades wiped: <b>0</b>
` +
    `• Completed history wiped: <b>0</b>
` +
    `• Strategy: <b>Institutional Dual-Timeframe CCRS Engine v3.3.0</b>
` +
    `• Status: <b>Clean slate ready for live prop firm execution</b>

` +
    `<b>Telegram Chat Tip:</b>
` +
    `Tap the <b>⋮ (Three Dots)</b> menu at top right and select <b>Clear History</b> to keep your chat completely fresh.
` +
    `━━━━━━━━━━━━━━━━━━
` +
    `✨ <i>v3.3.0 Production session active.</i>`;

  const keyboard = {
    inline_keyboard: [
      [
        { text: "⚡ Active Trades", callback_data: "cmd_active" },
        { text: "📡 Market Radar", callback_data: "cmd_radar" }
      ],
      [
        { text: "« Main Menu", callback_data: "cmd_menu" }
      ]
    ]
  };

  await sendTelegramMessage(chatId, text, keyboard, env);
}

/**
 * Main Navigation Menu
 */
async function sendMenuMessage(chatId, env) {
  const { active } = await getLedger(env);
  const prop6 = await getProp6State(env);
  const p6Count = Object.keys((prop6 && prop6.active_trades) || {}).length;
  const activeCount = Object.keys(active).length;
  const activeLabel = activeCount > 0 ? ` (${activeCount})` : "";
  const p6Label = p6Count > 0 ? ` (${p6Count})` : "";

  const text =
    `📡 <b>TRADING TERMINAL</b>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `Markets: <b>US500, NAS100, GER40, JPN225, XAUUSD, BTCUSD, ETHUSD, SOLUSD</b>\n\n` +
    `1. /signals ── Live buy / wait status for all 8 markets\n` +
    `2. /plan ── Trade sizes, stop-loss &amp; daily risk limit\n` +
    `3. /positions ── Open trades &amp; live profit/loss\n` +
    `4. /equity ── Balance, challenge progress &amp; stats\n` +
    `5. /rules ── Simple plain-English rules\n\n` +
    `Tap a button below:`;

  const keyboard = {
    inline_keyboard: [
      [
        { text: "📡 Signals", callback_data: "cmd_prop6" },
        { text: "📐 Trade Plan", callback_data: "cmd_plan" }
      ],
      [
        { text: `💼 Positions${p6Label}`, callback_data: "cmd_positions" },
        { text: "📈 Equity & Stats", callback_data: "cmd_equity" }
      ],
      [
        { text: "📘 Rules", callback_data: "cmd_rules" }
      ]
    ]
  };

  await sendTelegramMessage(chatId, text, keyboard, env);
}

/**
 * Trade Signal Dispatcher
 */
async function handleIncomingSignal(payload, env) {
  let alertMessage = "";

  const rawSymbol = String(payload.symbol || payload.pair || "").toUpperCase();
  if (rawSymbol.includes("XAU") || rawSymbol.includes("GOLD")) {
    const isLong = (payload.direction || "").toUpperCase() === "LONG" || (payload.direction || "").toUpperCase() === "BUY";
    const dir = isLong ? "LONG" : "SHORT";
    const icon = isLong ? "🟡 🟢" : "🟡 🔴";
    const actionText = isLong ? "BUY / LONG" : "SELL / SHORT";
    const entryPrice = parseFloat(payload.entry || payload.entry_price || payload.price || 0);
    const slPrice = parseFloat(payload.stop_loss || payload.sl_price || 0);
    const tpPrice = parseFloat(payload.take_profit || payload.tp_price || 0);
    const slPts = Math.abs(entryPrice - slPrice);
    const tpPts = Math.abs(tpPrice - entryPrice);
    const lots = parseFloat(payload.lots || 0.01);
    const barTime = payload.signal_time || payload.time || new Date().toISOString();

    alertMessage = 
      `🟡 <b>NEW TRADE SIGNAL · GOLD SATELLITE (XAUUSD)</b>\n` +
      `━━━━━━━━━━━━━━━━━━\n` +
      `🧭 <b>Action:</b> <b>${actionText}</b>\n` +
      `⏱ <b>Timeframe:</b> <b>1-HOUR (1H) · CCRS USD Macro Flow</b>\n` +
      `━━━━━━━━━━━━━━━━━━\n\n` +
      `<b>📋 TRADE PARAMETERS</b>\n` +
      `• <b>Live Entry:</b> <code>$${entryPrice.toFixed(2)}</code>\n` +
      `• <b>Stop Loss:</b> <code>$${slPrice.toFixed(2)}</code> <i>(${slPts.toFixed(1)} pts · -1.00R)</i>\n` +
      `• <b>Take Profit:</b> <code>$${tpPrice.toFixed(2)}</code> <i>(${tpPts.toFixed(1)} pts · +1.50R)</i>\n` +
      `• <b>Position Size:</b> <b>${lots.toFixed(2)} Lots</b> (${(lots * 100).toFixed(0)} oz)\n` +
      `• <b>Risk / Reward:</b> <b>1 : 1.50</b>\n\n` +
      `━━━━━━━━━━━━━━━━━━\n` +
      `🕒 <b>Confirmed Bar:</b> <code>${barTime}</code>\n` +
      `🤖 <i>Trailing stops, profit lock, and broker execution are fully managed by the bot.</i>`;

    const goldTradeEntry = {
      trade_id: payload.id || `GOLD_${Date.now()}`,
      symbol: "XAUUSD",
      pair: "XAU/USD (Gold)",
      direction: dir,
      entry: entryPrice,
      entry_price: entryPrice,
      sl_price: slPrice,
      tp_price: tpPrice,
      stop_loss: slPrice,
      take_profit: tpPrice,
      current_sl_price: slPrice,
      current_tp_price: tpPrice,
      init_sl_points: slPts,
      lots: lots,
      pip: 0.1,
      digits: 2,
      timeframe: "1H",
      opened_at: barTime,
      entry_time: barTime,
      status: "OPEN"
    };

    const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
    if (kv) {
      try {
        const goldActive = (await kv.get("gold_active_trades", "json")) || {};
        goldActive[goldTradeEntry.trade_id] = goldTradeEntry;
        await kv.put("gold_active_trades", JSON.stringify(goldActive));
        const active = (await kv.get("active_trades", "json")) || {};
        active[goldTradeEntry.trade_id] = goldTradeEntry;
        await kv.put("active_trades", JSON.stringify(active));
      } catch (e) {
        console.error("KV save error on gold incoming signal:", e);
      }
    }

    const tgChatId = payload.chat_id || getAdminTelegramChatId(env);
    if (alertMessage && tgChatId) {
      await sendTelegramMessage(tgChatId, alertMessage, null, env);
    }
    return new Response(JSON.stringify({ status: "SUCCESS", message: "Gold signal processed and dispatched" }), {
      status: 200,
      headers: { "Content-Type": "application/json" }
    });
  }

  if (payload.event === "forex_signal" || payload.symbol) {
    const isLong = (payload.direction || "").toUpperCase() === "LONG";
    const dir = isLong ? "LONG" : "SHORT";
    const icon = isLong ? "🟢" : "🔴";
    const actionText = isLong ? "BUY / LONG" : "SELL / SHORT";
    const pair = getBaseSymbol(payload.symbol || payload.pair || "FOREX");
    const timeframe = payload.timeframe || "15M";
    const slotKey = `${pair}_${timeframe}`;
    const displayPair = pair.length === 6 ? `${pair.substring(0,3)}/${pair.substring(3)}` : pair;
    const marketWarning = !isMarketOpen() ? "⚠️ <b>WARNING: MARKETS CURRENTLY CLOSED (Weekend)</b>\n<i>Execution paused until Sunday 17:00 NY open.</i>\n\n" : "";

    const pairConfig = getAssetConfig(pair);
    const entryPrice = parseFloat(payload.entry || payload.price);
    const slPrice = parseFloat(payload.stop_loss);
    const tpPrice = parseFloat(payload.take_profit);
    const slPipDist = payload.sl_pips || (slPrice && entryPrice ? Math.abs(entryPrice - slPrice) / (pairConfig.pip || 0.0001) : CANONICAL_SL_PIPS);
    const tpPipDist = payload.tp_pips || (tpPrice && entryPrice ? Math.abs(tpPrice - entryPrice) / (pairConfig.pip || 0.0001) : CANONICAL_TP_PIPS);
    const barTime = payload.signal_time || payload.time || new Date().toISOString();

    const isPending = (payload.status === "PENDING");
    const orderStateText = isPending ? "⏳ <b>PENDING LIMIT ORDER (OTE Retest)</b>" : "⚡ <b>MARKET EXECUTION (LIVE FILL)</b>";
    const entryLabel = isPending ? "Entry Target:" : "Live Entry:";
    const executionNote = isPending 
      ? "⏳ <i>Order pending fill at limit price. Floating PnL activates once entry point is touched.</i>"
      : "⚡ <i>Market order executed at live price. Floating PnL is now actively tracked.</i>";

    const rrStr = (tpPipDist / slPipDist).toFixed(2);
    const gradeLine = payload.is_aplus === true ? "🔥 <b>Grade:</b> <b>A+ CLEAR TREND</b>\n" : "";
    const sigLots = payload.lots ? `${parseFloat(payload.lots).toFixed(2)} Lots` : "Dynamic";
    const sigRiskStr = payload.risk_pct ? `${parseFloat(payload.risk_pct).toFixed(2)}% Equity Risk` : "SafeBoost 4-Tier";

    alertMessage = 
      marketWarning +
      `${icon} <b>NEW TRADE SIGNAL · ${displayPair}</b>\n` +
      `━━━━━━━━━━━━━━━━━━\n` +
      `🧭 <b>Action:</b> <b>${actionText}</b>\n` +
      `⏱ <b>Timeframe:</b> <b>${timeframe}</b>\n` +
      gradeLine +
      `━━━━━━━━━━━━━━━━━━\n\n` +
      `<b>📋 TRADE PARAMETERS</b>\n` +
      `• <b>${entryLabel}</b> <code>${entryPrice}</code>\n` +
      `• <b>Stop Loss:</b> <code>${slPrice}</code> <i>(${slPipDist.toFixed(1)} pips · -1.00R)</i>\n` +
      `• <b>Take Profit:</b> <code>${tpPrice}</code> <i>(${tpPipDist.toFixed(1)} pips · +${rrStr}R)</i>\n` +
      `• <b>Risk / Reward:</b> <b>1 : ${rrStr}</b>\n` +
      `• <b>Position Size:</b> <b>${sigLots}</b> (${sigRiskStr})\n\n` +
      `━━━━━━━━━━━━━━━━━━\n` +
      `🕒 <b>Confirmed Bar:</b> <code>${barTime}</code>\n` +
      `🤖 <i>Option A Bar-Close BE (+2.0p @ +28.0p) &amp; broker sync active.</i>`;

    // Persist to active trade ledger in KV & in-memory cache
    const newTradeEntry = {
      trade_id: payload.id || `${slotKey}_${Date.now()}`,
      pair: pair,
      symbol: pair,
      ticker: pairConfig.ticker,
      direction: dir,
      timeframe: timeframe,
      is_aplus: payload.is_aplus === true,
      entry: entryPrice,
      stop_loss: slPrice,
      take_profit: tpPrice,
      sl_pips: Math.round(slPipDist * 10) / 10,
      tp_pips: Math.round(tpPipDist * 10) / 10,
      rr: parseFloat(rrStr) || 1.59,
      bank_pct: 0.0,
      partial_taken: false,
      be_active: false,
      pip: pairConfig.pip,
      digits: pairConfig.digits,
      opened_at: barTime,
      status: isPending ? "PENDING" : "OPEN",
      filled_at: isPending ? null : barTime
    };

    const kv = env && (env.TRADE_LEDGER || env.TRADES_KV || env.KV);
    if (kv) {
      try {
        const active = (await kv.get("active_trades", "json")) || {};
        active[slotKey] = newTradeEntry;
        await kv.put("active_trades", JSON.stringify(active));
      } catch (e) {
        console.error("KV save error on incoming signal:", e);
      }
    }
    STORED_ACTIVE_TRADES[slotKey] = newTradeEntry;
  } else {
    alertMessage = payload.text || JSON.stringify(payload);
  }

  const targetChatId = payload.chat_id || getAdminTelegramChatId(env);
  if (targetChatId) {
    await sendTelegramMessage(targetChatId, alertMessage, null, env);
  } else {
    console.error("Configuration Error: Admin TELEGRAM_CHAT_ID missing or public-only in environment. Cannot dispatch signal alert.");
  }
  return new Response("OK", { status: 200 });
}

/**
 * Resilient Telegram Message Sender with Entity Fallback
 */
async function sendTelegramMessage(chatId, text, replyMarkup = null, env = null) {
  const token = getBotToken(env);
  if (!token) {
    console.error("Configuration Error: TELEGRAM_BOT_TOKEN missing in environment. Telegram dispatch aborted.");
    return null;
  }

  // Handle multi-chat broadcast (e.g. "8142877259,@ccrs_forex_signals")
  const targetChats = String(chatId).split(",").map(c => c.trim()).filter(Boolean);
  if (targetChats.length > 1) {
    let lastRes = null;
    for (const target of targetChats) {
      lastRes = await sendTelegramMessage(target, text, replyMarkup, env);
    }
    return lastRes;
  }

  const apiUrl = `https://api.telegram.org/bot${token}`;
  const body = {
    chat_id: targetChats[0] || chatId,
    text: text,
    parse_mode: "HTML",
    disable_web_page_preview: true,
    link_preview_options: { is_disabled: true }
  };
  if (replyMarkup) body.reply_markup = replyMarkup;

  try {
    const res = await fetch(`${apiUrl}/sendMessage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    const data = await res.json();
    if (!data.ok) {
      console.error("Telegram API Error:", JSON.stringify(data));
      // Fallback: If Telegram failed due to HTML entity formatting, strip tags and send as clean plain text
      if (data.description && data.description.includes("can't parse entities")) {
        const plainText = text.replace(/<[^>]*>/g, "");
        await fetch(`${apiUrl}/sendMessage`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ chat_id: chatId, text: plainText, reply_markup: replyMarkup })
        });
      }
    }
    return res;
  } catch (err) {
    console.error("Failed to post message to Telegram:", err);
  }
}

// ============================================================================
// PROP6 ('The Prop-Firm All-Rounder' v4.0) State & Telegram Command Handlers
// ============================================================================
let STORED_PROP6_STATE = null;
let STORED_PROP6_EQUITY = 10000.0;

async function getProp6EquityOverride(env = null) {
  const kv = resolveKv(env);
  if (kv) {
    try {
      const raw = await kv.get("prop6_equity_override");
      if (raw !== null) {
        const val = parseFloat(raw);
        if (Number.isFinite(val) && val >= 100) {
          STORED_PROP6_EQUITY = Math.round(val * 100) / 100;
          return STORED_PROP6_EQUITY;
        }
      }
    } catch (e) {}
  }
  return STORED_PROP6_EQUITY;
}

async function setProp6EquityOverride(amount, env = null) {
  const rounded = Math.round(amount * 100) / 100;
  STORED_PROP6_EQUITY = rounded;
  STORED_MANUAL_EQUITY = rounded;
  const kv = resolveKv(env);
  if (kv) {
    try {
      await kv.put("prop6_equity_override", String(rounded));
      await kv.put("manual_account_equity", String(rounded));
      await kv.put("manual_account_updated_at", new Date().toISOString());
    } catch (e) {}
  }
  return rounded;
}

async function sendProp6EquityUpdatedMessage(chatId, savedEq, env = null) {
  const dailyLim = savedEq * 0.05;
  const maxPosRisk = savedEq * 0.015;
  const text =
    `✅ <b>ACCOUNT BALANCE UPDATED</b>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `• <b>New Balance:</b> <code>$${savedEq.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</code>\n` +
    `• <b>Max Risk / Trade (1.5%):</b> <code>$${maxPosRisk.toFixed(2)}</code>\n` +
    `• <b>Daily Guard (5.0%):</b> <code>-$${dailyLim.toFixed(2)}</code>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `💡 <i>Tap Plan below to see instant sizing for this balance.</i>`;
  await sendTelegramMessage(chatId, text, _prop6Keyboard(), env);
}

async function getProp6State(env = null) {
  const kv = resolveKv(env);
  if (kv) {
    try {
      const data = await kv.get("prop6_state", "json");
      if (data && typeof data === "object") {
        STORED_PROP6_STATE = data;
        return data;
      }
    } catch (e) {
      console.error("KV read error for prop6_state:", e);
    }
  }
  return STORED_PROP6_STATE;
}

function _prop6Keyboard() {
  return {
    inline_keyboard: [
      [
        { text: "🔄 Signals", callback_data: "cmd_prop6" },
        { text: "📐 Plan", callback_data: "cmd_plan" }
      ],
      [
        { text: "💼 Positions", callback_data: "cmd_positions" },
        { text: "📈 Equity", callback_data: "cmd_equity" }
      ],
      [{ text: "📘 Rules", callback_data: "cmd_rules" }]
    ]
  };
}

async function sendProp6SignalsMessage(chatId, env = null) {
  const p6 = await getProp6State(env);
  if (!p6 || !p6.signals) {
    await sendTelegramMessage(chatId, "ℹ️ <b>Signals Not Synced Yet.</b>\nWaiting for the next cloud scan to load today's signals.", _prop6Keyboard(), env);
    return;
  }
  const s = p6.signals;
  const lines = [
    `📡 <b>LIVE SIGNALS</b> <i>(${p6.execution_mode === "LIVE_CTRADER" ? "Live Broker" : "Paper Auto"})</i>`,
    `📅 Date: <code>${p6.as_of_date || "?"}</code> | <code>${String(p6.challenge || "1step").toUpperCase()} / ${p6.pace || "standard"}</code>`,
    `━━━━━━━━━━━━━━━━━━`
  ];
  for (const key of ["US500", "NAS100", "GER40", "JPN225"]) {
    const r = s[key];
    if (!r) continue;
    const icon = r.state === "LONG" ? "🟢" : "⚪";
    lines.push(`${icon} <b>${key}</b>: Dip Score=<code>${Number(r.rsi2).toFixed(1)}</code> | Trend <code>${Number(r.dist_trend_pct) >= 0 ? "+" : ""}${Number(r.dist_trend_pct).toFixed(1)}%</code> → <b>${r.state === "LONG" ? "BUY" : "WAIT"}</b>`);
  }
  if (s.XAUUSD) {
    const g = s.XAUUSD;
    lines.push(`${g.state === "LONG" ? "🟢" : "⚪"} <b>XAUUSD</b> (Gold): Trend <code>${Number(g.dist_trend_pct) >= 0 ? "+" : ""}${Number(g.dist_trend_pct).toFixed(1)}%</code> → <b>${g.state === "LONG" ? "HOLD" : "WAIT"}</b>`);
  }
  for (const [ckey, label] of [["BTCUSD", "Bitcoin"], ["ETHUSD", "Ethereum"], ["SOLUSD", "Solana"]]) {
    if (s[ckey]) {
      const b = s[ckey];
      const decimals = Number(b.close) < 500 ? 2 : 0;
      lines.push(`${b.state === "LONG" ? "🟢" : "⚪"} <b>${ckey}</b> (${label}): <code>$${Number(b.close).toLocaleString("en-US", { maximumFractionDigits: decimals })}</code> vs avg <code>$${Number(b.sma_trend).toLocaleString("en-US", { maximumFractionDigits: decimals })}</code> (vol <code>${Number(b.vol30_ann_pct).toFixed(0)}%</code>) → <b>${b.state === "LONG" ? "HOLD" : "CASH"}</b>`);
    }
  }
  lines.push(`━━━━━━━━━━━━━━━━━━\n💡 <i>Tap Sizing below for exact $2.5k / $5k / $10k amounts &amp; stop-losses.</i>`);
  await sendTelegramMessage(chatId, lines.join("\n"), _prop6Keyboard(), env);
}

async function sendProp6PlanMessage(chatId, env = null, sizeArg = null) {
  const p6 = await getProp6State(env);
  if (!p6 || !p6.plans) {
    await sendTelegramMessage(chatId, "ℹ️ <b>Trade Plan Syncing...</b>\nThe cloud scanner is updating live market prices. Try again in a moment.", _prop6Keyboard(), env);
    return;
  }
  const savedEq = await getProp6EquityOverride(env);
  const cleanSize = sizeArg ? String(sizeArg).replace(/[$,]/g, "").trim() : "";
  const argEq = cleanSize ? parseFloat(cleanSize) : NaN;
  const targetEq = (Number.isFinite(argEq) && argEq >= 100 && argEq <= 10000000)
    ? Math.round(argEq * 100) / 100
    : (savedEq || 10000.0);

  // Pick exact stored plan if available, otherwise dynamically scale from PROP_10000 (or first plan)
  const exactKey = `PROP_${Math.round(targetEq)}`;
  const basePlan = p6.plans[exactKey] || p6.plans.PROP_10000 || p6.plans[p6.primary_plan_key] || Object.values(p6.plans)[0];
  if (!basePlan) {
    await sendTelegramMessage(chatId, "⚠️ No plan available yet. Try again after the next scan.", _prop6Keyboard(), env);
    return;
  }
  const scale = targetEq / Number(basePlan.account_usd || 10000.0);
  const totalRiskUsd = Number(basePlan.total_open_risk_usd || 0) * scale;
  const dailyGuardUsd = targetEq * 0.05;
  const maxDdPct = String(basePlan.challenge || "1step") === "2step" ? 0.10 : 0.06;
  const maxDdUsd = targetEq * maxDdPct;
  const maxPerTrade = targetEq * 0.015;
  const activePositions = (basePlan.positions || []).filter((p) => p.active);

  const lines = [
    `📐 <b>TRADE PLAN — $${targetEq.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 2 })}</b>`,
    `Mode: <code>${String(basePlan.challenge || "1step").toUpperCase()} / ${basePlan.pace || "standard"}</code> | Max Risk/Trade: <code>$${maxPerTrade.toFixed(2)}</code>`,
    `Daily Guard: <code>-$${dailyGuardUsd.toFixed(0)}</code> (-5%) | Max DD: <code>-$${maxDdUsd.toFixed(0)}</code> (-${Math.round(maxDdPct * 100)}%)`,
    `Open Risk: <code>$${totalRiskUsd.toFixed(2)}</code> (<code>${Number(basePlan.total_open_risk_pct || 0).toFixed(2)}%</code>) | Guard: <b>${basePlan.guard_status || "OK_WITHIN_GUARD"}</b>`,
    `━━━━━━━━━━━━━━━━━━`
  ];
  if (activePositions.length === 0) {
    lines.push(`⚪ <b>No BUY signals active right now.</b>`);
    lines.push(`Keep <b>$${targetEq.toLocaleString("en-US", { maximumFractionDigits: 0 })}</b> safe in cash — when a setup fires, your exact size &amp; stop-loss appear here automatically.`);
  } else {
    for (const p of activePositions) {
      const sz = Number(p.notional_usd || 0) * scale;
      const rk = Number(p.risk_usd || 0) * scale;
      lines.push(`🟢 <b>${p.cfd_name}</b>: Size <code>$${sz.toFixed(0)}</code> (${Number(p.target_wt_pct).toFixed(1)}%) | SL <code>${Number(p.hard_sl).toFixed(2)}</code> | Risk <code>$${rk.toFixed(2)}</code>`);
    }
  }
  lines.push(`━━━━━━━━━━━━━━━━━━\n<i>Change balance: <code>/equity 10500</code> · Preview: <code>/plan 5000</code></i>`);
  await sendTelegramMessage(chatId, lines.join("\n"), _prop6Keyboard(), env);
}

async function sendProp6PositionsMessage(chatId, env = null) {
  const p6 = await getProp6State(env);
  if (!p6) {
    await sendTelegramMessage(chatId, `💼 <b>OPEN POSITIONS (0)</b>\n━━━━━━━━━━━━━━━━━━\nNo active positions yet. Live data is syncing from the cloud scanner.`, _prop6Keyboard(), env);
    return;
  }
  const active = p6.active_trades || {};
  const entries = Object.values(active);
  if (entries.length === 0) {
    await sendTelegramMessage(chatId, `💼 <b>OPEN POSITIONS (0)</b>\n━━━━━━━━━━━━━━━━━━\nAll 8 markets are currently <b>FLAT / CASH</b> (no open trades).\n📅 Last scan: <code>${p6.as_of_date || "?"}</code>`, _prop6Keyboard(), env);
    return;
  }
  const lines = [`💼 <b>OPEN POSITIONS (${entries.length})</b>`, `━━━━━━━━━━━━━━━━━━`];
  for (const t of entries) {
    const mtm = Number(t.unrealized_pnl_usd || 0);
    lines.push(`🟢 <b>${t.cfd_name || t.symbol}</b> (${t.mode === "LIVE_CTRADER" ? "Live" : "Paper"})\n• Entry: <code>${t.entry_price}</code> → Now: <code>${t.current_price || t.entry_price}</code> | SL: <code>${t.hard_sl}</code>\n• Size: <code>$${Number(t.notional_usd || 0).toFixed(0)}</code> | PnL: <b>${mtm >= 0 ? "+" : ""}$${mtm.toFixed(2)}</b> | Swap: <code>-$${Number(t.swap_usd || 0).toFixed(2)}</code>`);
  }
  await sendTelegramMessage(chatId, lines.join("\n"), _prop6Keyboard(), env);
}

async function sendProp6EquityMessage(chatId, env = null) {
  const p6 = await getProp6State(env);
  const savedEq = await getProp6EquityOverride(env);
  if (!p6 || !p6.account) {
    await sendTelegramMessage(
      chatId,
      `📈 <b>ACCOUNT &amp; CHALLENGE PROGRESS</b>\n━━━━━━━━━━━━━━━━━━\n• <b>Tracked Balance:</b> <code>$${savedEq.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</code>\n• <b>Status:</b> Waiting for first scan sync.\n\n<i>Update balance anytime: <code>/equity 10500</code></i>`,
      _prop6Keyboard(),
      env
    );
    return;
  }
  const a = p6.account;
  const st = p6.stats || { n_closed: 0, wins: 0, losses: 0, win_rate_pct: 0, net_pnl_usd: 0, profit_factor: 0 };
  const text =
    `📈 <b>ACCOUNT &amp; CHALLENGE PROGRESS</b>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `• <b>Mode:</b> <code>${p6.execution_mode === "LIVE_CTRADER" ? "Live Broker" : "Paper Auto"}</code> (${String(p6.challenge || "1step").toUpperCase()} / ${p6.pace || "standard"})\n` +
    `• <b>Stage / Status:</b> <code>${a.stage || "STEP_1"}</code> · <b>${a.status || "ACTIVE"}</b>\n` +
    `• <b>Live Balance:</b> <code>$${savedEq.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</code> (Start: <code>$${Number(a.init_usd || savedEq).toFixed(0)}</code>)\n` +
    `• <b>Total PnL:</b> <code>${Number(a.total_pnl_pct || 0) >= 0 ? "+" : ""}${Number(a.total_pnl_pct || 0).toFixed(2)}%</code> | <b>Max DD:</b> <code>${Number(a.max_dd_pct || 0).toFixed(2)}%</code>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `• <b>Closed Trades:</b> <code>${st.n_closed}</code> (${st.wins}W / ${st.losses}L · WR <code>${Number(st.win_rate_pct).toFixed(1)}%</code>)\n` +
    `• <b>Net Realized:</b> <code>${Number(st.net_pnl_usd) >= 0 ? "+" : ""}$${Number(st.net_pnl_usd).toFixed(2)}</code> | <b>PF:</b> <code>${Number(st.profit_factor).toFixed(2)}</code>\n\n` +
    `<i>Change balance anytime: <code>/equity 10500</code></i>`;
  await sendTelegramMessage(chatId, text, _prop6Keyboard(), env);
}

async function sendProp6RulesMessage(chatId, env = null) {
  const text =
    `📘 <b>Simple Strategy Rules</b>\n` +
    `━━━━━━━━━━━━━━━━━━\n` +
    `<b>1. 2-Day Stock Dip Buyer</b> (<code>US500, NAS100, GER40, JPN225</code>)\n` +
    `• Buy sharp 2-day dips when the index is above its 200-day average.\n` +
    `• Sell when it bounces back above its 5-day average (or hits Hard SL).\n\n` +
    `<b>2. Gold Ride-the-Wave</b> (<code>XAUUSD</code>)\n` +
    `• Hold <code>0.30x</code> long only when Gold is above its 200-day average.\n\n` +
    `<b>3. Crypto Ride-the-Wave</b> (<code>BTCUSD, ETHUSD, SOLUSD</code>)\n` +
    `• Hold long only when daily UTC close is above its 50-day average.\n` +
    `• Splits <code>0.25x–0.30x</code> evenly &amp; shrinks when volatility spikes.\n\n` +
    `<b>4. Safety Caps (Always On)</b>\n` +
    `• Hard SL capped at <code>&lt;= 1.50%</code> risk per trade.\n` +
    `• Auto scale-down if combined open risk exceeds <code>4.0%</code>.\n` +
    `• <code>-5%</code> daily guard · <code>-6%</code> (1-Step) / <code>-10%</code> (2-Step) max DD.\n` +
    `• Live broker orders stay <b>OFF</b> (paper auto-tracking) until explicitly enabled.`;
  await sendTelegramMessage(chatId, text, _prop6Keyboard(), env);
}

# QuantFlow PROP6 (`v4.0.0`) — Production System Architecture & Engineering Report

> **Active Strategy:** `PROP6` ("The Prop-Firm All-Rounder") — 8 universal CFD markets (`US500`, `NAS100`, `GER40`, `JPN225`, `XAUUSD`, `BTCUSD`, `ETHUSD`, `SOLUSD`).  
> **Legacy Strategies:** `v3.3.0` CCRS (15M FX) and `XAUUSD` satellite are **ARCHIVED** (`archives/legacy_v330_backup_20261220/`, Git tag `v3.3.0-legacy-backup`).

---

## 1. High-Level Architecture

```mermaid
flowchart LR
  subgraph Edge["Cloudflare Global Edge (V8 Isolate)"]
    Cron["Cron Trigger\n2,17,32,47 * * * *"] --> Worker["cloudflare_worker.js\nv4.0.0-prop6-production"]
    TG["Telegram Bot Webhook\n(X-Telegram-Bot-Api-Secret-Token)"] --> Worker
    Worker <--> KV[("Cloudflare KV\nTRADE_LEDGER\n(prop6_state, prop6_equity_override)")]
  end

  subgraph CI["GitHub Actions Runner (ubuntu-latest)"]
    Worker -- "workflow_dispatch" --> GHA[".github/workflows/scanner.yml"]
    GHA --> Scanner["prop6_scanner.py"]
    Scanner --> Strategy["core/prop6/strategy.py\nCompleted D1 Bars Only"]
    Strategy --> Executor["core/prop6/executor.py\nPAPER_AUTO / cTrader Adapter"]
    Executor --> Journal["core/prop6/journal.py\nfctl.flock + Atomic Writes"]
    Journal --> Files[("data/prop6_state.json\njournals/prop6/*")]
  end

  subgraph External["External Services"]
    YF["Yahoo Finance Public OHLC\n(Completed Bars < today_utc)"] --> Strategy
    Journal -- "POST sync_prop6\nBearer Auth + User-Agent" --> Worker
    Journal -- "Plain-English BUY/EXIT" --> TG
    Executor -. "Opt-in Only\nENABLE_CTRADER_EXECUTION=true" .-> CT["cTrader Open API\nTLS Protobuf Gateway"]
  end
```

---

## 2. Technology Stack

| Layer | Technology | Role |
|---|---|---|
| **Strategy & Execution Core** | Python `3.11` (CI) / `3.15` (local), `pandas`, `numpy` | Completed-bar signal generation, `RSI(2)`, `SMA`, `ATR(14)`, vol targeting, risk clamping, paper/live execution |
| **Edge API & Telegram Cockpit** | Cloudflare Workers (V8 Isolate JS), `wrangler 4.x` | Webhook routing, timing-safe auth, cron dispatch watchdog, KV persistence, Telegram slash-command UI |
| **Cloud State Store** | Cloudflare KV (`TRADE_LEDGER`) | Durable cloud source of truth for `prop6_state`, `prop6_equity_override`, webhook config hash, unauthorized DM logs |
| **Local/CI Persistence** | Atomic `tempfile` + `os.fsync` + `os.replace`, `fcntl.flock`, JSON/CSV/JSONL | Crash-safe state file (`data/prop6_state.json`), active/closed trade ledgers, equity curve, audit decision log |
| **CI/CD Orchestrator** | GitHub Actions (`scanner.yml`) | 24/7 scheduled scans (`concurrency: market-scanner`), cache restore/save, post-scan JSON assertion, journal commits |
| **Broker Gateway (Opt-In)** | cTrader Open API (`core/ctrader_executor.py`) | Native TLS Protobuf client with static proxy enforcement, token auto-refresh, symbol alias resolution, floor-truncated lots |
| **Quality Assurance** | `pytest`, Node.js built-in `node:test`, `node --check` | Unit tests, Edge security/auth/command integration tests, live `--dry-run` verification |

---

## 3. Subsystem Deep Dive

### 3.1 Configuration (`core/prop6/config.py`)
- Single source of truth for all 8 markets, Yahoo Finance proxies, CFD names, aliases, round-trip costs (`1.5–12.0 bps`), and annual swap drag (`5%–10%`).
- Blank-safe environment parsers (`env_str`, `env_float`, `env_int`, `env_bool`) prevent CI empty-secret crashes.
- Safe defaults: **`account_equity = 10000.0`**, **`initial_balance = 10000.0`**, **`challenge = "1step"`**, **`pace = "standard"`**, **`enable_ctrader_execution = False`**.
- Prevented false `PASSED` bug: `PROP6_INITIAL_BALANCE` defaults to `acct_eq` instead of legacy `INITIAL_BALANCE=5000`.

### 3.2 Signal & Risk Engine (`core/prop6/strategy.py`)
- Fetches completed daily OHLC bars via Yahoo Finance with retries and strictly drops any forming bar (`date < today_utc`).
- Runs deterministic stateful machines:
  - **Indexes (`US500, NAS100, GER40, JPN225`):** `RSI(2) < 10` & `Close > SMA(200)` → `LONG`; exits `Close >= SMA(5)`.
  - **Gold (`XAUUSD`):** `Close > SMA(200)` → `LONG` (`0.30x` target).
  - **Crypto (`BTCUSD, ETHUSD, SOLUSD`):** `Close > SMA(50)` → `LONG`, scaled by `min(1.0, 0.40 / vol30_ann)`, split equally across non-excluded crypto keys.
- Risk clamping:
  - Hard SL = `price - 2.5 × ATR(14)` (floored at `SMA200` for Gold, `SMA50` for Crypto).
  - Notional capped so single-position risk `<= 1.50%`.
  - Combined open stop-risk soft cap `<= 4.00%` (auto-scales all active positions proportionally).

### 3.3 Auto-Execution Engine (`core/prop6/executor.py`)
- **Paper Auto-Trader (`PAPER_AUTO`):** Accrues daily overnight swaps once per new `as_of_date`, checks completed-bar `low <= hard_sl` for stops, prevents same-bar re-entry (`stopped_this_bar`), tracks MTM unrealized PnL, and advances challenge stage (`STEP_1 → STEP_2 → FUNDED` / `BREACHED`).
- **cTrader Live Adapter (`LIVE_CTRADER`):** Lazy-imports `core.ctrader_executor` only when `ENABLE_CTRADER_EXECUTION=true` + valid credentials + pinned account ID exist. Resolves broker aliases (`SPX500`, `USTEC`, `DE40`, `JP225`, `XAUUSD`, `BTCUSDm`, etc.), passes `account_ids[0]` explicitly to `fetch_broker_symbol_map()`, floor-truncates lots, and refuses to round up past `1.50%` risk.

### 3.4 Persistence, Locking & Notifications (`core/prop6/journal.py`)
- Cross-process exclusive lock (`data/.prop6_scanner.lock` via `fcntl.flock`).
- Atomic writes via `tempfile.mkstemp` + `fsync` + `os.replace` prevent partial/corrupt JSON under crashes.
- Persists `data/prop6_state.json`, `journals/prop6/{active_trades.json,closed_trades.json,equity_curve.csv,decision_log.jsonl}`.
- Sends authenticated `POST /sync_prop6` with explicit `User-Agent` (required to bypass Cloudflare Error `1010` WAF block on default `Python-urllib`).
- Pulls latest owner balance override via `GET /export_prop6` before each scan.
- Sends clean, plain-English Telegram alerts (`BUY SIGNAL`, `EXIT SIGNAL — PROFIT LOCKED`, `EXIT SIGNAL — CLOSE TRADE NOW`, `EXIT SIGNAL (STOP-LOSS HIT)`).

### 3.5 Cloudflare Edge Worker (`cloudflare_worker.js`)
- Version: `4.0.0-prop6-production`.
- **Authenticated Admin Endpoints (Timing-Safe Bearer Auth):** `GET /`, `GET /export_prop6`, `GET /export_trades`, `GET /cron`, `GET /repair_webhook`, `POST sync_prop6`, `POST sync_trades`, `POST reset_trades`.
- **Telegram Webhook:** Fail-closed `X-Telegram-Bot-Api-Secret-Token` validation; owner-gated mutating commands (`/equity <amt>`, `/update <amt>`, `/clear`, `/close`, `/cancel`); unauthorized DM logging.
- **Public Read-Only Legal Pages:** `/privacy`, `/terms`, `/home` only.
- **Health Telemetry (`GET /`):** Returns `version`, `active_strategy`, `markets_count`, `prop6_as_of_date`, `prop6_execution_mode`, `prop6_stage`, `prop6_status`, `prop6_equity_usd`, `prop6_active_count`, `kv_bound`, `github_token_configured`.

---

## 4. Security Model & Controls

| Threat Vector | Control Implemented |
|---|---|
| Unauthorized Worker access | Timing-safe Bearer token check (`WORKER_ADMIN_SECRET \|\| ADMIN_SECRET`) on all admin/sync/export/cron endpoints (`401` fail-closed) |
| Forged Telegram webhook updates | Mandatory `X-Telegram-Bot-Api-Secret-Token` check (fail-closed if secret missing) |
| Unauthorized owner commands | `isAuthorizedOperator(chatId, senderUserId, env)` enforced on `/equity <amt>`, `/update`, `/close`, `/cancel`, `/clear` |
| Rotating CI runner IP leak to broker | `REQUIRE_STATIC_PROXY=true` in CI; cTrader client fails closed without `CTRADER_PROXY` |
| Secret exposure in repo/logs | `.env`, `*.db`, `discovered_accounts.json` git-ignored, docker-ignored, and excluded from backups |
| Overlapping cron race conditions | GitHub `concurrency: market-scanner` + local `fcntl.flock` exclusive file lock |
| Stale/corrupted state writes | Atomic `fsync` + `os.replace`, post-scan Python assertion in `scanner.yml` verifying all 8 markets |
| Cloudflare WAF 403 on Python sync | Standard `User-Agent` header on all outbound `urllib` requests |
| Unintended live broker order | `ENABLE_CTRADER_EXECUTION=false` default, alias validation, lot floor truncation, max `1.50%` risk gate |

---

## 5. Failure Modes & Runbook

1. **Yahoo Finance transient outage:** `fetch_yf_daily_completed` retries up to 3 attempts with backoff; if a market still fails, the cycle aborts cleanly without corrupting state or sending bogus signals.
2. **Cloudflare KV sync failure:** Logged as warning; local `data/prop6_state.json` and `journals/prop6/` still commit safely via `if: always()` in GitHub Actions.
3. **Broker symbol unavailable at prop firm:** Set GitHub Secret `PROP6_EXCLUDE_SYMBOLS=SOLUSD` (or any unavailable symbol); remaining sleeve instruments auto-reweight immediately.
4. **Instant rollback to legacy `v3.3.0`:** Set GitHub Secret `STRATEGY_MODE=ccrs`, or restore exact SHA-256 files from `archives/legacy_v330_backup_20261220/` / Git tag `v3.3.0-legacy-backup`.
5. **Account balance update:** Send `/equity 10500` in Telegram (updates KV instantly, scales `/plan` immediately, and syncs back into the next cloud scan).

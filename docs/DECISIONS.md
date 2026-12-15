# TITAN decision log

Decisions are changed only by Omar, and every change is recorded here with a date. Claude must not
silently change risk limits, acceptance thresholds or architecture decisions.

## 2026-12-13 — Phase 0 approval (Omar)

Omar approved the architecture (`docs/ARCHITECTURE.md`) and the phased development process
(`docs/PHASE0_AUDIT.md`), with these decisions:

### Risk
| Item | Decision | Config key |
|---|---|---|
| Initial risk per trade | 0.10%–0.25% of equity | `risk_per_trade_min_pct`, `risk_per_trade_max_pct` |
| Maximum risk per trade | 0.50%, only for a strategy that has passed validation | `risk_per_trade_validated_max_pct` |
| Combined open risk | 0.50% initially | `max_open_risk_pct` |
| Absolute combined ceiling | 1.00%; raising toward it needs Omar's explicit approval | `max_open_risk_ceiling_pct` |
| Max open positions | 2, same direction only (initially) | `max_open_positions`, `allow_opposite_positions` |
| Basis | Actual account equity and broker specs read from the terminal | — |
| Drawdown lockouts | Configurable, stricter than FTMO, not bypassable by AI. Current values: daily restrict 2% / stop 3% (FTMO 5%), total restrict 5% / stop 7% (FTMO 10%) | `daily_loss_*`, `total_loss_*` |

### Weekend
- Holding is allowed only where the account type and current FTMO rules allow it (Swing: allowed, re-verify before deployment).
- Configurable per strategy (`weekend_holding = STRATEGY_OPT_IN`). A strategy must declare it supports holding.
- Gap risk is counted in the guardian's worst-case loss. Until the gap allowance has been measured from data, `weekend_gap_allowance_points = null` and **no position is held over the weekend**.
- Spread, swap and reopening volatility: no new entries in the last `weekend_no_new_entries_minutes_before_close` minutes before the close or the first `weekend_reopen_no_entries_minutes` after reopening. Triple-swap and weekend swap costs are included in the worst-case cost.
- No trade is ever opened to exploit the market close.

### Deployment
- Development and initial testing on Omar's PC. Design supports moving to a Windows VPS later (paths and secrets from config/environment, no machine-specific hard-coding). A VPS is not required for development.
- Secure configuration (secrets never in the repo) and reliable recovery after restarts (persistent state + reconciliation before new orders).

### FTMO server and account
- The EA detects server, login, company and margin mode automatically. No server name is hard-coded.
- Trading stays disabled until Omar confirms the detected server and login during account setup (`account.expected_server`, `account.expected_login`).

### NasdaqDay
- TITAN is fully independent: it does not modify, merge with or depend on NasdaqDay. Its location is not needed.

### Process
- Live trading disabled (`live_trading_enabled = false`). Each phase: run its tests, report results, then wait for approval.
- Pre-registered strategy acceptance thresholds in `docs/PHASE0_AUDIT.md` §8 are approved as part of the process and are frozen.

### Backtesting must validate the real MQL5 code (new requirement)
- Strategy approval evidence comes **only** from running the compiled TITAN EA (same `.ex5` as for demo) in the MT5 Strategy Tester on real ticks, so the actual MQL5 strategy, risk and execution code is what gets tested.
- Python orchestrates tester runs, validates data, and computes walk-forward, Monte Carlo, stress and FTMO-simulation results from the EA's own trade and decision logs.
- Python reference models are for research only; their results never count toward approval.
- Execution behaviour (SL verification, retcode handling, partial fills, duplicates after restart) is tested in the tester and on demo, not simulated in Python.

## 2026-12-14 — Sustainable payout objective (Omar)

**Business objective:** a robust system that can produce consistent FTMO rewards, with an initial
planning goal of **≥ $1,000 payout per eligible reward period** on the $100k 2-Step account.

| Reward ratio | Gross simulated profit needed | % of $100k |
|---|---|---|
| 80% (2-Step default) | $1,250.00 | 1.25% |
| 90% (Scaling Plan / Premium conditions met) | $1,111.12 | 1.11% |

Verified 2026-12-14 on [ftmo.com](https://ftmo.com/en/faq/how-do-i-withdraw-my-profits/): 2-Step reward is 80%
of simulated profit, rising to 90% if Scaling Plan or Premium Programme conditions are met; a claim
can be requested on the 14th day after the first trade or any later day.

**Rules (binding):**
1. Account protection and FTMO objectives come first.
2. Optimise for consistent, positive risk-adjusted performance and long-term survival.
3. ~1.25% per period is sought only when market conditions support it. It is a **planning figure,
   not a trading target**.
4. The payout target is **never an input** to risk %, position size, strategy selection, trade
   frequency or the Risk Guardian. Enforced: `payout_planning.influences_trading` must be `false`
   or the config is rejected.
5. A missed target never triggers more trades, bigger size, martingale, revenge trading or recovery
   sizing.
6. Gross profit, reward share, estimated payout and actual payout are tracked **separately**
   (`reward_periods` table).
7. Not every period will be profitable; reports must show losing and flat periods.
8. Part of each withdrawal is reserved for future challenge fees (see the reserve policy below).
   Money needed for essential expenses is never used to recover trading losses.

**Engineering note (Claude):** 1.25% per 14-day period at 0.10–0.25% risk per trade means about
+5 R (at 0.25%) to +12.5 R (at 0.10%) net per period. At a realistic expectancy of +0.2 R per trade
that's ~25–60 winning-expectancy trades per period, more than the current 3-trades/day cap and the
"don't force trades" rule are likely to produce. Over a year it is ~30%+, which is high for this risk
level. Backtests (Phase 5) will show what the strategies actually support; if it's less, the target
is what changes, not the risk.

## 2026-12-14 — Replacement-challenge reserve policy (Omar)

| Rule | Value | Where enforced |
|---|---|---|
| Contribution rate | **50%** of every *actual received* payout | `research/reserve.py` |
| Reserve target | current fee of one replacement $100k 2-Step challenge × **1.25** | `ReservePolicy.target` |
| After target is reached | **25%** of future payouts | `contribution()` |
| Payout that crosses the target | 50% until the target is hit, 25% of the remainder of that payout | `contribution()` |
| Fee unknown | stay at 50% (safer) | `contribution()` |
| Balance falls below target again (fee rises, or after an approved purchase) | back to 50% | `contribution()` |
| Source of money | only payouts FTMO has actually paid; simulated profit and estimated payouts never count | DB trigger on `reserve_ledger` |
| Separation | reserve balance tracked in its own ledger, never mixed with trading capital or equity | `reserve_ledger` table |
| Purchases | **never automatic**; every challenge purchase needs Omar's approval | `auto_purchase=false` (config rejects `true`); withdrawals require `approved_by` |
| Trading | reserve target/balance never influence trading or risk | config + import-boundary test |

**Challenge fee (updated 2026-12-14 by Omar):** provisional standard fee **$619 USD** →
reserve target **$773.75 USD** (incl. 25% buffer). This is *not* Omar's confirmed purchase price
(`challenge_fee_status = PROVISIONAL`). Before buying, Omar provides the actual checkout amount;
the config is then updated to that amount and the status set to `CONFIRMED`. The fee stays a
config value, never hard-coded.

## 2026-12-14 — Expansion requirements R1–R10 (Omar)

Omar added: Risk Sentinel, economic calendar restrictions with safe fallback, strategy health
monitoring with automatic suspension, performance drift detection, execution protection, recovery
system, version control with rollback, real MT5 Strategy Tester verification, emergency kill switch
with persistent lockouts, and independent expected-vs-actual reporting. Each needs backend logic,
tests, failure handling and documented acceptance criteria. Live trading stays disabled.
Design and dependencies: `docs/EXPANSION_PLAN.md` (awaiting Omar's approval before implementation).

## 2026-12-14 — R1–R10 decisions (Omar)

### Ownership rule (applies to the main EA, the Sentinel, the kill switch and recovery)
A position or pending order is **TITAN-owned only if positively identified**: symbol is the
account's XAUUSD symbol **and** magic number is in TITAN's range (7700000–7700099) **and** its
ticket/position id is recorded in TITAN's persisted state or decision journal.
- Magic number alone is **not** proof of ownership.
- If ownership can't be verified, TITAN **does not close or modify** that position or order (not even
  to add an SL). It raises a critical alert and sets a lockout (no new entries) until Omar resolves it.
- Manual trades and other EAs' positions are never touched.

### Kill switch (R9)
| Mode | Effect | Trigger |
|---|---|---|
| `KILL` (manual kill switch) | Block all new entries, cancel TITAN-owned pending orders, **close all TITAN-owned open positions** | Manual |
| `ENTRY_BLOCK` (emergency entry block) | Block new entries only; existing TITAN positions keep their normal management (SL, TP, trailing, exits) | Manual, and automatic lockouts |
- Both modes are **persistent across EA, terminal and PC restarts**, and reset manually only (with a logged reason).
- Failed closes are retried with backoff. Each failure raises an alert. The kill state stays active until every TITAN-owned position is confirmed closed or Omar intervenes.

### Economic calendar (R2)
- If calendar data is **unavailable, stale, incomplete or can't be verified → no new trades** (fail closed). The fixed-time-window fallback is dropped.
- Windows: **30 min before/after** ordinary high-impact events, **60 min before/after FOMC, NFP and CPI**.
- Existing positions are **not** closed because news is approaching. Normal risk and SL rules continue.

### Notifications (R1, R5, R6, R9, R3)
- Channels: **MT5 push notifications and email** (both).
- Alert on: emergency shutdowns, risk violations, execution failures, strategy suspensions,
  disconnections, recovery failures.
- **Duplicate-alert protection**: the same alert key isn't re-sent within a cooldown window; a summary
  counts the suppressed repeats. A change in severity is always sent.
- Note: MT5 limits how often notifications can be sent (rate-limited by the terminal), which is
  another reason for de-duplication. Exact limits verified on Omar's terminal during implementation.

### Strategy suspension (R3) — conditionally approved
- Automatic suspension is allowed. Exact thresholds are in `docs/EXPANSION_PLAN.md` §R3 and in
  config `strategy_health`, which stays **`active: false` until Omar approves the documented thresholds**.
- Reactivation requires a successful retest **and** Omar's explicit approval. Python can never reactivate
  a strategy on its own; the EA accepts reactivation only with an approval record from Omar.

### Testing
- Partial failures, disconnections and failed position closures must be tested (tester and demo).
- Live trading stays disabled throughout development and testing.

## 2026-12-14 — TradingView restriction and data-source policy (Omar)

1. **TradingView**: no bulk collection, scraping, downloading, extraction or transfer of TradingView
   market data into TITAN's database, Python learning engine or any other storage, and no automated
   TradingView data-extraction system. Only permitted uses that keep the data inside TradingView
   (e.g. optional Pine Script idea checks), within its terms and subscription limits. Pine results are
   exploratory and never validate TITAN's MQL5 strategy or execution.
2. **Primary data: FTMO MT5** for XAUUSD ticks/bars, bid/ask, historical spreads, broker execution
   assumptions, Strategy Tester backtests, execution and slippage analysis. Coverage must be audited
   (`TITAN_DataCoverage.mq5`) before any claim about history length.
3. **Secondary: Dukascopy**: investigate as an independent supplement; review licensing, document
   permitted use, verify timestamps/timezones, check quality, compare with FTMO, keep attribution and
   versions. Never assumed to reproduce FTMO execution.
   *Finding (2026-12-14):* Dukascopy's website terms allow personal non-commercial use but forbid using
   its content "to construct a database of any kind" and automated bots without written consent.
   Status: **blocked pending Dukascopy's written permission** (`docs/DATA_SOURCE_REGISTER.md`).
4. **External economic data** from permitted sources (Fed, CPI, PCE, NFP, calendars, dollar index,
   Treasury yields, CFTC COT, CME gold information) with publication timestamps and source metadata;
   look-ahead prevented. *Finding:* ICE's DXY and CME market data are licensed; use FTMO's DXY CFD or the
   Fed's dollar index, and CFTC COT for futures positioning, unless a licence is obtained.
5. **Ten-year target kept**: best legally permitted, reliable combination of sources; unavailable
   periods are reported, never fabricated or silently filled.
6. **Validation**: MT5 Strategy Tester on the real MQL5 EA, **including visual testing** so Omar can
   watch entries, exits, decisions and risk controls candle by candle. Python backtests and Pine
   experiments are supplementary only.
7. Documentation added/updated: `CLAUDE_CODE_INSTRUCTIONS.md`, `docs/DATA_INTELLIGENCE.md`,
   `docs/DATA_SOURCE_REGISTER.md`, `docs/BACKTESTING_VALIDATION_PLAN.md`, acceptance tests D1–D7 and V1–V5.
8. Previously approved requirements are unchanged: controlled learning, four agents, seven
   strategies, independent Risk Guardian, R1–R10. Live trading stays disabled until all validation and
   human approval stages are complete.

### 2026-12-14 (07:51 UTC) — Omar restated and confirmed the five R1–R10 decisions
Confirmed as recorded above, with these clarifications:
- `KILL` (stop entries, cancel TITAN-owned pending orders, close TITAN-owned positions) is the **default**
  emergency mode; `ENTRY_BLOCK` is the second mode.
- If MT5 is disconnected or a position can't be closed: keep the persistent lockout, alert, retry safely,
  and **report unresolved positions accurately** from broker data.
- R3: acceptance tests for **every** suspension condition; Python may suspend but never reactivate.
- **No implementation of R1–R10 until Omar approves the revised architecture and plan.** Live trading
  stays disabled.

## 2026-12-14 (07:52 UTC) — Revised plan approved (Omar: "its all approved")
Approved: PR 3 as it stands, i.e. R1–R10 design and acceptance tests, dependency map and updated
phase plan, the exact R3 suspension thresholds, the data-source policy and the TradingView audit
recommendation.
- R3 thresholds are approved (`strategy_health.thresholds_approved = true`). `strategy_health.active`
  stays `false` until the R3 code exists and its acceptance tests pass; switching it on is reported
  to Omar when that happens.
- Phase order unchanged: Phase 1 must pass its tests (MQL5 compile, unit-test script, account
  detection on Omar's PC) before Phase 2 starts. Live trading stays disabled.

## 2026-12-15 — Quantpedia as main strategy-idea source (Omar)
- Omar: use Quantpedia (https://quantpedia.com) as the **main source** of strategy ideas; set aside the
  earlier "weekly pay plan" request relayed from another chat.
- Omar's brief: evaluate authorized access (no scraping, bulk copying or restricted extraction; permissions
  before automated access, storage or integration), design a research-intelligence module, regime and
  portfolio intelligence, and allow new strategies beyond the seven, all through the existing 8-stage
  validation and his approval. Quantpedia performance is never proof for FTMO XAUUSD.
- **Proposal only, no implementation until Omar approves** `docs/QUANTPEDIA_PROPOSAL.md`. Live trading stays disabled.

## 2026-12-15 — Multi-AI advisory architecture requested (Omar)
- Omar asked for three independent perspectives: TITAN's own intelligence, Claude (Anthropic API) and
  ChatGPT (OpenAI API) as advisers, with a standard timestamped, source-tagged advisory packet, structured
  verdicts (BUY/SELL/NO TRADE, confidence, evidence, risks, improvements, invalidation conditions), no
  forced agreement, recorded disagreement, no majority vote over deterministic risk controls, AI failure
  never disabling MQL5 protection, no AI order placement, risk-limit changes or strategy activation.
- Design added as **R11** in `docs/EXPANSION_PLAN.md` (dependencies, phase plan, acceptance tests A11.1-A11.10).
  **Not implemented until Omar approves.** Live trading stays disabled.

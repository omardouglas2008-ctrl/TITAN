# PROJECT TITAN — Phase 0: Repository Audit and Implementation Plan

Date: 2026-12-13. Author: Claude (Claude Code). Status: **approved by Omar on 2026-12-13** with the decisions in `docs/DECISIONS.md` (they override §5 and §10 where different).

Inputs merged: (1) Master Build Specification + engineering personality, (2) Master Development &
Backtesting Directive. Where they differ, directive 2 wins (it is newer). Both ChatGPT links
Omar shared could not be read from this environment (JavaScript-only pages, and `chatgpt.com`
is blocked by the session's network policy), so anything decided only in those chats is **not**
reflected here yet.

---

## 1. Repository inventory

**`omardouglas2008-ctrl/TITAN` (GitHub)** was empty when audited (no commits). Everything
below was written by Claude in this session and is proposed in this PR:

| Path | What it is | State |
|---|---|---|
| `README.md`, `.gitignore` | Project overview; ignores data, logs, secrets, `.ex5` | Done |
| `docs/ARCHITECTURE.md` | Architecture and design decisions D1–D10 | Design only |
| `docs/FTMO_RULES.md` | FTMO rules with sources and verification status | Partly verified |
| `docs/PHASE0_AUDIT.md` | This document | — |
| `docs/stage-reports/stage-01.md` | Report for the first architecture pass | — |
| `config/ftmo_2step_swing_100k.json` | FTMO limits + stricter internal limits | Proposal, needs approval |
| `python/titan/common/config.py` | Risk-config loader that rejects unsafe configs | Implemented, tested |
| `python/titan/common/ftmo_time.py` | FTMO day boundaries (Prague midnight, DST) | Implemented, tested |
| `python/tests/` | 18 pytest tests for the two modules above | Passing |
| `python/titan/*/` (agents, backtest, bridge, data, dashboard, regime, research, storage) | Empty packages | Placeholder |
| `mql5/Experts/TITAN/`, `mql5/Include/TITAN/*` | Empty folders | Placeholder |
| `schemas/` | Empty | Placeholder |

**Not inspected (computer offline during this session):** MT5 installation and data folder,
broker server and XAUUSD contract specs, Python version on the trading PC, location of
`NasdaqDay.mq5`. Other GitHub repos (e.g. `aitos-bot`) were not opened; TITAN does not need them.

## 2. Architecture assessment

The architecture is in `docs/ARCHITECTURE.md`. Summary and the changes made for directive 2:

- **Authority:** the MQL5 EA is the only component that sends orders; the Risk Guardian lives
  in the EA. Python/Claude can propose or veto, never execute. Sound; unchanged.
- **AI outage:** changed to **fail closed** (D4). Previously an option existed to trade without AI; removed.
- **Positions:** changed from "one position total" to **hedging-first, netting-aware** with a
  magic number per strategy (D8) and a portfolio exposure cap (D9). ⚠️ **Flag:** on one instrument
  multiple positions do not diversify. Proposed default is max 2 positions, same direction only,
  total open risk ≤ 1.0%. Omar should confirm.
- **Backtesting:** added as its own phase (Phase 5). MT5 Strategy Tester is the authoritative
  engine; Python provides walk-forward, Monte Carlo, stress, FTMO simulation and reporting (D10).
- **Weaknesses / open risks in the design:**
  1. Strategy logic exists in MQL5 (live) and Python (research). Drift risk → parity tests required.
  2. Every entry depends on the AI layer (fail closed). An API outage or slow responses = no trading.
     Claude latency and cost per review must be measured in Phase 7.
  3. File-based bridge latency (~1 s) is fine for M15 entries but rules out M5 refinement that needs
     sub-second reaction. M5 stays optional.
  4. The EA cannot protect the account when the terminal, PC or broker connection is down. A VPS is
     strongly recommended.

## 3. Implemented vs placeholder

| Component | Status |
|---|---|
| Risk config validation (Python) | **Implemented and tested** (18 tests) |
| FTMO trading-day / DST logic (Python reference) | **Implemented and tested** |
| Everything else: EA, Risk Guardian (MQL5), regime detector, 7 strategies, selection, execution, bridge, agents, database, backtesting, dashboard | **Not started** (folders only) |

## 4. Missing functionality (all of it, by phase)

Foundation (config, models, logging, DB, MT5 connection, account-mode detection, health checks);
Risk Guardian; multi-timeframe market intelligence and regime detection; 7 strategy modules;
backtesting framework (data validation, execution simulation, reports, walk-forward, Monte Carlo,
stress, FTMO simulation); strategy competition and portfolio exposure; 4 Claude agents with
validated outputs; execution engine with reconciliation; dashboard with manual controls;
integration and demo validation; strategy approval system (8 stages); experiment registry.

## 5. Security and trading-risk assessment

**Security**
- Anthropic API key and any broker credentials: environment variables or Windows Credential
  Manager (`keyring`), never in the repo, config files or logs. `.gitignore` already excludes `.env`.
- The repo is private; it must stay private (strategy and account details).
- The bridge folder (`Common\Files\TITAN`) is writable by any local process. Mitigation: the EA
  validates schema, sequence numbers and TTL, and treats bridge input as a *veto or approval only*;
  even a forged "approve" can't pass the Risk Guardian or create a trade that the EA didn't propose.
- Dashboard binds to `127.0.0.1` only; kill switch is a request the EA validates.
- Claude output is untrusted text: parsed strictly against JSON schemas, never executed or eval'd.

**Trading risk**
- No strategy has evidence of an edge yet. Default: all strategies disabled.
- Gaps (weekend, major news) can jump past SL and internal buffers. Swing accounts allow weekend
  holding, so a policy is needed: proposed default is to close or not hold positions over the weekend
  unless a strategy's backtest shows it needs to (decision for Omar).
- FTMO daily limit is measured from *balance at midnight*, so floating losses on positions opened the
  previous day count fully against the new day. The guardian uses equity minus worst-case open risk.
- Overfitting with 7 strategies × many parameters is the biggest research risk. Mitigated by
  pre-registered thresholds, an untouched OOS set and a full experiment log.
- Proposed internal limits: daily stop 3% (restrict at 2%), total stop 7% (restrict at 5%).

## 6. Dependencies and environment

| Item | Requirement | Notes |
|---|---|---|
| OS | Windows 10/11 or Windows Server (VPS) | MT5 terminal and the `MetaTrader5` Python package are Windows-only |
| MetaTrader 5 | Current build, FTMO server login | Hedging account expected; verified at startup |
| MetaEditor | Ships with MT5 | Needed to compile; **not available in Claude's Linux container**, so compile happens on Omar's PC |
| Python | 3.11+ | `MetaTrader5`, `pandas`, `numpy`, `pydantic`, `anthropic`, `sqlalchemy` (or stdlib `sqlite3`), `fastapi` + `uvicorn` (dashboard), `pytest`, `keyring` |
| Anthropic API | API key with spend limit | Model IDs and pricing checked at Phase 7 |
| Storage | SQLite (WAL) + nightly backup | Postgres only if needed later |
| Data | See §9 | |

## 7. Development phases (directive 2)

| Phase | Scope | Where it runs |
|---|---|---|
| 0 | Audit and plan (this document) | — |
| 1 | Foundation: config, data models, logging, DB, MT5 connection, account-mode detection, broker spec read-out, health checks, bridge skeleton | MQL5 + Python |
| 2 | Risk Guardian (deterministic, MQL5) + Python reference + tests | MQL5 + Python |
| 3 | Market intelligence: MTF features, regime detector | MQL5 + Python |
| 4 | Seven strategy modules, each with unit tests, all disabled by default | MQL5 + Python reference |
| 5 | Backtesting framework: data validation, tester orchestration, reports, walk-forward, Monte Carlo, stress, FTMO simulation, experiment registry | Python + MT5 tester |
| 6 | Strategy competition: scoring, conflicts, exposure, auto-suspension | MQL5 |
| 7 | Four Claude agents: schemas, validation, timeouts, fail-closed | Python |
| 8 | Execution engine: orders, SL verification, reconciliation, magic-number ownership | MQL5 |
| 9 | Dashboard and monitoring, manual controls | Python |
| 10 | Integration, regression, backtest and demo tests. Live trading stays disabled. | All |

One PR per phase, tests run and reported, then stop for approval.

**2026-12-14:** requirements R1–R10 were added to these phases. See `docs/EXPANSION_PLAN.md`. From Phase 2 on, every phase also needs MT5 Strategy Tester integration tests (R8) to pass on Omar's PC.

## 8. Tests and acceptance criteria per phase

| Phase | Required tests | Accept when |
|---|---|---|
| 1 | Config validation; logger; DB migrations; MT5 connect/disconnect; account mode detection (hedging/netting); broker spec read-out; health check states | All tests pass; EA compiles with 0 errors/0 warnings on Omar's MetaEditor; EA on demo logs correct specs and refuses to run on a non-XAUUSD chart or unknown account mode |
| 2 | Lot sizing vs hand calculations for several tick values/steps; rounding never increases risk; daily/total floors incl. DST days; headroom with open positions; duplicate prevention; kill switch persistence across restart; stale data → NO TRADE | 100% of guardian rule tests pass in Python reference and identical cases pass in MQL5 (test script in tester); no path places an order without SL |
| 3 | Feature correctness vs reference values; no look-ahead (features use closed bars only); regime label stability; separation of forward returns between regimes | No look-ahead found; regimes show measurable differences, otherwise detector is simplified |
| 4 | Per-strategy unit tests on synthetic and recorded bars: entry, exit, SL/TP, NO TRADE paths; Python ↔ MQL5 parity on the same bars | Each strategy produces identical signals in both implementations on the test set |
| 5 | Data validator (gaps, duplicates, timestamps, DST); cost model; reproducibility (same inputs → same outputs); walk-forward window logic; Monte Carlo; FTMO simulator vs hand-built scenarios | Known-answer tests pass; a re-run reproduces identical reports |
| 6 | Conflict resolution; exposure caps; correlated duplicate blocking; auto-suspension and predefined reactivation | All rule tests pass |
| 7 | Schema validation; malformed/late/contradictory output → NO TRADE; timeouts; no secret in logs; cost cap | Fail-closed proven by tests with a fake API; real API smoke test on demo |
| 8 | Order validation; SL verified after fill or position closed; retcode handling; requotes; partial fills; restart reconciliation; no duplicates after reconnect | Tester + demo tests pass; every order event logged |
| 9 | Dashboard data endpoints; kill switch and strategy disable reach the EA | Manual controls verified on demo |
| 10 | Full regression; multi-week demo forward test | Demo results within the backtest's expected range; no unhandled errors; Omar's explicit approval before any live account |

**Strategy approval stages** (per strategy version): Development → Historical backtest → OOS
validation → Walk-forward → Monte Carlo & stress → Demo forward test → Human approval → Live
eligibility. Failing any stage stops the strategy there.

**Pre-registered acceptance thresholds (proposal: Omar approves these *before* any test is run;
they can't be loosened after results are seen):**

| Metric (after realistic costs) | Threshold |
|---|---|
| OOS trades | ≥ 100 (fewer = "insufficient evidence", not "pass") |
| OOS profit factor | ≥ 1.25 |
| OOS expectancy | > +0.10 R per trade |
| Walk-forward | ≥ 70% of OOS windows with positive expectancy; walk-forward efficiency ≥ 0.5 |
| Max drawdown at 0.5% risk | ≤ 6% in backtest; Monte Carlo 95th percentile ≤ 8% |
| FTMO simulation | Monte Carlo probability of hitting the 5% daily or 10% total limit ≤ 5% |
| Cost stress | PF ≥ 1.10 with spread × 1.5 and +50% slippage |
| Baseline | Beats random-entry with the same SL/TP and frequency at 95% confidence |
| Parameter stability | Neighbouring parameter values keep PF ≥ 1.10 (no isolated peak) |
| Demo forward | ≥ 30 trades or 8 weeks; results inside the Monte Carlo 5–95% band |

## 9. Historical XAUUSD data requirements

- **Primary:** real ticks from the FTMO MT5 server (what the EA will actually trade), via MT5's
  "Every tick based on real ticks" tester mode. Available depth depends on FTMO's server; to be
  measured in Phase 1.
- **Secondary (independent check, longer history):** a reputable tick source such as Dukascopy
  XAUUSD ticks. Used to cross-check broker data and extend history; differences in spread and
  session timing must be documented.
- **Period:** ideally 2015 → present, so the data covers low-volatility ranges, the 2020 crash, 2022 rate-hike
  regime and the 2024–2026 rally. Proposed chronological split (fixed before any testing):
  development 2015–2021, validation 2022–2023, **untouched OOS 2024-01-01 → latest** (used once per
  strategy version). ⚠️ The OOS period is dominated by a strong gold uptrend; results must be read by
  regime, not just in total.
- **Validation checks:** missing bars/ticks, duplicate timestamps, out-of-order ticks, zero/negative
  spreads, price spikes, weekend data, broker time zone and DST shifts. Gaps are flagged, never filled
  with invented prices.
- **Costs:** spread from tick data (plus stressed versions); FTMO commission per lot from the actual
  account; swaps from symbol spec (and historical if available); slippage model calibrated on demo fills.
- **Metadata stored** with every backtest: source, date range, hash of data files, cost model, EA and
  config version, software versions.

## 10. Unresolved questions and assumptions

**Questions for Omar**
1. Approve this plan, the internal limits (3% / 7%), and the pre-registered thresholds in §8?
2. Max simultaneous positions: 2 (same direction only, ≤ 1.0% total open risk). OK?
3. Weekend holding: close before the weekend by default, unless a strategy's tests justify holding?
4. Where will MT5 run in production: home PC or Windows VPS?
5. Is the FTMO account already purchased? Which MT5 server? (needed for specs and history in Phase 1)
6. Can you paste the two ChatGPT conversations? They may contain decisions I haven't seen.
7. Where is `NasdaqDay.mq5` on your PC? (only so I can be sure never to touch it)

**Assumptions until told otherwise**
- FTMO account is hedging mode (to be verified at EA startup).
- Commission and contract size will be read from the terminal, never hard-coded.
- FTMO rules as listed in `docs/FTMO_RULES.md`; unverified items are checked before Phase 2 sign-off.
- Live trading remains disabled throughout Phases 1–10.

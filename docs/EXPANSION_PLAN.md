# TITAN — Expansion requirements R1–R10: design, dependencies, acceptance criteria

Requested by Omar on 2026-12-14. Status: **plan only, awaiting approval. No code for R1–R10
is written yet.** Live trading stays disabled throughout.

Every requirement below runs in backend code (MQL5 or Python) with persisted state, failure
handling and tests. The dashboard only *displays* their state and *sends requests*; it never holds
safety logic.

Principle reused from the architecture: anything that must protect the account lives in **MQL5**
(works without Python). Anything analytical (statistics, reports, comparisons) lives in **Python**
and can only ever make TITAN *stricter* (block or suspend), never looser.

---

## R1 — Risk Sentinel (independent watchdog)

**Design**
- A second, separate EA: `TITAN_Sentinel.mq5`, attached to its own chart. It contains **no
  strategy or order-opening code**. It shares only the read-only limit library with the main EA.
- Every 1 s (timer) it recomputes, independently of the main EA: equity, FTMO daily and total
  floors, internal lockout levels, open worst-case risk of TITAN-magic positions, missing SLs,
  pending orders, position count/direction, and the main EA's heartbeat (terminal global variable
  updated every timer cycle).
- Actions, in order of severity: log + alert → set the persistent lockout (R9) → cancel TITAN
  pending orders → close TITAN positions (only on a hard breach: internal total/daily *stop* level
  or a position without SL that can't be fixed). It never touches non-TITAN magic numbers.
- Python sentinel (`titan/sentinel/`) watches from outside: status-file age, DB writes, EA and
  Sentinel heartbeats; sends alerts. It cannot trade.

**Failure handling**: Sentinel can't read account data → lockout + alert. Main EA heartbeat stale
> 30 s with positions open → lockout + alert (positions keep their server-side SL). Sentinel itself
missing → main EA refuses new entries (it checks the Sentinel's heartbeat too).

**Known limit**: both EAs run in the same terminal. If the terminal, PC or connection is down,
nothing can act; only server-side SLs protect the account. Documented, not solvable in code.

**Acceptance**: tester integration scenarios where equity crosses each threshold → correct action
within one cycle; heartbeat-loss scenario → lockout; never closes a non-TITAN position (test with a
foreign-magic position); 100% of Sentinel actions logged with inputs.

## R2 — Economic calendar restrictions

**Design**
- Live source: MT5's built-in economic calendar (`CalendarValueHistory`, `CalendarEventById`,
  filtered to USD events, plus other configured currencies). Importance HIGH events, plus a
  configurable "tier-1" list (FOMC rate decision/minutes, NFP, CPI, PCE, GDP advance, Fed Chair
  testimony).
- Policy (config): no new entries from `pre_minutes` before to `post_minutes` after an event
  (defaults 30/30; tier-1 60/60). Optional per-strategy "flatten before tier-1" (off by default).
  Existing positions keep their SL; SLs are never widened for news.
- **The Strategy Tester has no calendar data** (MQL5 calendar functions don't work there).
  So a `TITAN_CalendarExport.mq5` script exports history to `Common\Files\TITAN\calendar\*.csv`
  with a checksum, and the EA in tester mode reads that file. Backtests record which calendar file
  they used.
- FTMO Swing accounts have no news-trading restriction; this is TITAN's own risk policy.

**Safe fallback** (calendar unavailable, empty for the coming week, or last successful sync older
than `max_staleness_hours`, default 12): **no new entries** (fail closed). Optional alternative
fallback for Omar to choose: block fixed daily windows around 08:30 and 14:00 New York time on
weekdays instead of blocking everything.

**Acceptance**: unit tests for window logic incl. DST and overlapping events; exported vs live
calendar comparison for a sample month; stale/missing calendar → NO TRADE proven in tester; each
blocked signal logged with the event that blocked it.

## R3 — Strategy health monitoring and automatic suspension

**Design**
- Per strategy version, after every closed trade: rolling expectancy (R) over last N trades,
  consecutive losses, drawdown in R, profit factor, and position of these values inside that
  strategy's **Monte Carlo band from its approved backtest** (5th–95th percentile).
- Pre-registered suspension rules (proposal, frozen once approved): suspend if drawdown in R
  exceeds the Monte Carlo 95th percentile, **or** consecutive losses exceed the 99th percentile,
  **or** rolling 30-trade expectancy < 0 with p < 0.10 versus the backtest expectancy.
- Suspension is written to MQL5 persistent state (the EA enforces it even if Python is down) and to
  the DB. Python computes; the EA obeys a suspension immediately but **only Omar's recorded
  approval after a passed retest** can lift it (stages 2–5 of the approval pipeline on fresh data).
- Suspension can only be *added* by automation; removal needs a human.

**Acceptance**: synthetic trade sequences that do / don't breach each rule; suspension survives
restart; a suspended strategy's signals are rejected and logged; reactivation without approval
record fails.

## R4 — Performance drift detection

**Design**
- For each strategy version, the same metric set across stages: in-sample backtest, OOS,
  walk-forward, demo, live: win rate, average R, R distribution, trade frequency, holding time,
  slippage, spread at entry, rejection rate.
- Tests: bootstrap confidence intervals for expectancy and win rate; Kolmogorov–Smirnov test on R
  distributions; frequency ratio; slippage vs cost model. Flags: GREEN / AMBER / RED with the
  numbers behind them.
- RED drift → feeds R3 as a suspension trigger (only stricter), plus a report.
- Minimum sample sizes enforced; below them the result is "insufficient data", never "OK".

**Acceptance**: known-answer tests (identical distributions → no drift; shifted → drift detected at
stated power); report shows sample sizes and p-values; drift on live data can only suspend.

## R5 — Execution protection

**Design** (MQL5, in Risk Guardian pre-trade checks and the Execution engine)
- Pre-trade: max spread (absolute and vs rolling median), stop distance ≥ max(broker stops level,
  freeze level, k × ATR) and ≤ max allowed, volume within broker limits, margin check
  (`OrderCalcMargin`), tick age.
- At send: `deviation` from config; latency measured send→result with `GetMicrosecondCount`.
- Post-fill: actual slippage vs requested price; SL verified on the server position; if SL missing or
  wrong and can't be fixed in 2 attempts → close position + lockout (R9).
- Rolling limits: rejections, requotes, slippage and latency above thresholds within a window →
  temporary execution lockout with automatic expiry only after the window clears; repeated → hard
  lockout requiring manual reset.

**Acceptance**: tester scenarios with forced high spread, stops-level violations and simulated
rejections → no order sent / correct lockout; every protection decision logged; demo measurement of
real slippage and latency calibrates the defaults.

## R6 — Recovery and reconciliation

**Design** (MQL5 primary, Python secondary)
- EA persists its intended state (open intents, positions by strategy, pending orders, lockouts)
  atomically to `Common\Files\TITAN\state\` after every change.
- On start, reconnect or account change: **no new orders until reconciliation completes clean.**
  Compare broker positions/orders (TITAN magic range only) + deal history since last state save
  with the saved state:
  - matched → resume;
  - broker position unknown to state → adopt only if magic maps to a strategy and SL is present;
    otherwise ensure SL, lock out, alert;
  - state position closed at broker → fetch closing deal, record outcome;
  - duplicate (two positions for one intent) → close the newer one, lock out, alert;
  - pending order without intent → cancel.
- Python reconciles DB records with broker deal history (via `MetaTrader5` package) and with the
  EA's journal; discrepancies → R10 report.

**Acceptance**: tester/demo crash tests (kill terminal mid-trade, restart) for each case above;
no duplicate order after reconnect; state file corruption → lockout (not silent reset).

## R7 — Version control and rollback

**Design**
- Code: Git (every phase via PR). EA embeds its git commit and build in `TITAN_VERSION`.
- Runtime registry in the DB: `config_versions` (exists), `strategy_versions`
  (parameters, code hash, approval stage), `model_versions` (Claude model id, prompt hash, schema
  version), `datasets` (source, range, file hashes), `backtest_runs` (all of the above + results +
  report file hash). Failed runs are kept, never deleted.
- Rollback = activating a previous *approved* config/strategy version: recorded with who, when and
  why; the EA loads only versions marked approved, verified by hash.

**Acceptance**: every backtest row reproducible from its recorded versions (re-run gives the same
hash of results); rollback test restores exact previous parameters; unapproved version refused by
the EA.

## R8 — MQL5 verification in the real Strategy Tester

**Design**
- `mql5/Tests/`: test EAs that run inside the MT5 Strategy Tester and exercise the real include
  files: Risk Guardian, Sentinel, execution, recovery, calendar windows. Each writes a JSON
  results file to `Common\Files\TITAN\tests\` and calls `TesterStop()`.
- Python harness `titan/mt5test/` generates tester `.ini` files and runs
  `terminal64.exe /config:<ini>` (MT5's command-line tester), waits for completion, parses results
  and the tester report, and fails the run on any failed assertion or missing results file.
- Recommended: a separate *portable* MT5 install for automated tests, so test runs never interfere
  with the terminal running TITAN.
- From Phase 2 onward, no phase is accepted on Python tests alone: each phase lists its tester
  integration tests and they must pass on Omar's PC.

**Dependency/blocker**: Windows + MT5 + MetaEditor on Omar's PC (Claude can't run MT5 here). Claude
writes the tests and harness; Omar (or a remote session on his PC) runs them and shares outputs.

**Acceptance**: harness detects a deliberately failing test; all phase tests green on Omar's PC,
outputs committed to `docs/test-runs/`.

## R9 — Emergency kill switch and persistent lockouts

**Design** (MQL5)
- Manual kill: EA input, terminal global variable `TITAN.KILL`, or a signed request file from the
  dashboard. Modes: `HALT` (no new entries, cancel pending) and `HALT_FLATTEN` (also close TITAN
  positions).
- Automatic lockouts (persisted in global variables + state file, survive restart): guardian
  stop levels, Sentinel hard breach, SL verification failure, repeated rejections, reconciliation
  mismatch, state/DB corruption, calendar fallback (temporary), strategy suspension (per strategy).
- Reset: manual only (input + reason), logged with time and reason; temporary execution lockouts
  expire as defined in R5.
- Both EAs check the kill state on every cycle; Sentinel enforces it even if the main EA doesn't.

**Acceptance**: each trigger → lockout in tester; lockout persists across EA and terminal restart;
no new order possible while locked (tested by attempting); reset requires the manual path.

## R10 — Independent expected-vs-actual reporting

**Design**
- At decision time the EA journals the *expected* trade: strategy, intended entry, SL, TP, volume,
  planned risk (money and %), expected costs, exit plan.
- The reporter (Python) reads *actual* behaviour from broker deal history via the `MetaTrader5`
  package, not from the EA's own summary, and matches by position id/magic.
- Discrepancies with thresholds: entry slippage, volume difference, actual loss vs planned risk
  (e.g. loss > 110% of planned), SL/TP modified unexpectedly, exit reason mismatch, trades without
  a matching decision, decisions without a trade.
- Daily and weekly reports (Markdown/HTML) saved and stored in the DB; any critical discrepancy also
  raises an alert and may trigger a lockout.

**Acceptance**: fixtures with known mismatches are all reported; a trade with no decision record is
flagged as critical; report generation works when the EA is offline.

---

## Dependencies

```
Phase 1 foundation (health, bridge, DB, logging)  ── done, awaiting compile on Omar's PC
   │
   ├─► R9 kill switch + lockout state  ─┐
   ├─► R5 pre-trade protections         ├─► Phase 2 Risk Guardian
   ├─► R8 tester harness (first tests)  ─┘        │
   │                                              ├─► R1 Sentinel (reuses guardian limit library, R9)
   │                                              │
   ├─► R2 calendar (+ export for tester) ─► Phase 3 market intelligence
   │
   ├─► R7 registry (config/strategy/model/dataset/backtest) ─► Phase 5 backtesting
   │                                                            │
   │                       Phase 4 strategies ─► Phase 5 ─► R3 strategy health (needs MC bands)
   │                                                            │
   │                                                            └─► R4 drift (needs backtest+OOS baselines)
   │
   └─► Phase 8 execution ─► R5 post-fill checks, R6 recovery, expected-trade journal ─► R10 reporting
                                                                                       └─► R4 (demo/live side)
```

**External dependencies**
1. **Omar's Windows PC with MT5 + MetaEditor**: needed for every compile and every tester run (R8 makes
   this a hard gate from Phase 2). This is the main blocker right now.
2. MT5 economic calendar available on the FTMO terminal (live), plus exported history for backtests (R2).
3. `MetaTrader5` Python package on the PC for broker deal history (R6, R10).
4. An alert channel for R1/R5/R9: MT5 push notifications (`SendNotification`, needs MetaQuotes ID in
   terminal settings), email (`SendMail`, needs SMTP settings) or both — Omar to choose.

## Updated phase plan

| Phase | Original scope | + requirements |
|---|---|---|
| 1 | Foundation | (done) |
| 2 | Risk Guardian | **R9** kill switch & lockouts, **R5** pre-trade checks, **R8** tester harness + first tester tests, persistent state groundwork for R6 |
| 2b | — | **R1** Risk Sentinel EA + Python sentinel |
| 3 | Market intelligence | **R2** calendar restrictions + calendar export for tester |
| 4 | Strategy modules | tester tests per strategy (R8) |
| 5 | Backtesting | **R7** version/experiment registry and rollback; Monte Carlo bands stored for R3 |
| 6 | Strategy competition | **R3** strategy health & suspension |
| 7 | AI agents | model versions recorded (R7) |
| 8 | Execution | **R5** post-fill checks, **R6** recovery & reconciliation, expected-trade journal |
| 9 | Dashboard & monitoring | **R10** reporting, **R4** drift detection; dashboard shows R1–R10 states and sends kill/disable requests |
| 10 | Integration | full R8 tester suite + crash/recovery drills on demo |

## Decisions needed from Omar

1. Kill switch default mode: `HALT` (stop new trades, cancel pending, keep positions with their SLs) or
   `HALT_FLATTEN` (also close everything)? Recommendation: `HALT` for manual use; Sentinel uses
   flatten only on hard breaches.
2. Calendar fallback: fail closed (no new entries until data is back, recommended) or fixed New York
   time windows?
3. News windows: 30/30 minutes for high-impact, 60/60 for tier-1. OK?
4. Alert channel: MT5 push notifications, email, or both?
5. Strategy suspension rules in R3: approve as pre-registered criteria?

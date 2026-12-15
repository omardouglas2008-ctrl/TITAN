# TITAN — Expansion requirements R1–R10: design, dependencies, acceptance criteria

Requested by Omar on 2026-12-14. Omar's decisions on the open items are recorded in
`docs/DECISIONS.md` (2026-12-14) and applied below. No code for R1–R10 is written yet. Live trading
stays disabled throughout.

**Ownership rule (all components):** TITAN-owned = XAUUSD symbol **and** TITAN magic range **and**
ticket recorded in TITAN's state/journal. Magic alone isn't enough. If ownership can't be verified,
nothing is closed or modified; alert + entry lockout instead. Manual trades and other EAs are never touched.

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
- Actions, in order of severity: log + alert → set the persistent lockout (R9) → cancel TITAN-owned
  pending orders → close TITAN-owned positions (only on a hard breach: internal total/daily *stop*
  level, or a TITAN-owned position without SL that can't be fixed). It acts **only on positively
  identified TITAN-owned positions/orders**; unverified ones are left untouched and reported.
- Python sentinel (`titan/sentinel/`) watches from outside: status-file age, DB writes, EA and
  Sentinel heartbeats; sends alerts. It cannot trade.

**Failure handling**: Sentinel can't read account data → lockout + alert. Main EA heartbeat stale
> 30 s with positions open → lockout + alert (positions keep their server-side SL). Sentinel itself
missing → main EA refuses new entries (it checks the Sentinel's heartbeat too).

**Known limit**: both EAs run in the same terminal. If the terminal, PC or connection is down,
nothing can act; only server-side SLs protect the account. Documented, not solvable in code.

**Acceptance tests**
- A1.1 Equity crosses each threshold (restrict, stop, daily, total) → correct action within one cycle.
- A1.2 Main-EA heartbeat lost with positions open → entry lockout + alert; positions untouched unless a hard breach.
- A1.3 Foreign-magic position, manual trade (magic 0) and a **TITAN-magic position not in TITAN's journal** → none closed or modified, critical alert, entry lockout.
- A1.4 Hard breach while one close fails (simulated rejection) → retries, alert per failure, lockout stays.
- A1.5 Sentinel can't read account data / terminal disconnected → lockout + alert, no trading actions.
- A1.6 Every Sentinel action logged with its inputs; alerts de-duplicated (see Notifications).

## R2 — Economic calendar restrictions

**Design**
- Live source: MT5's built-in economic calendar (`CalendarValueHistory`, `CalendarEventById`,
  filtered to USD events, plus other configured currencies). Importance HIGH events, plus a
  configurable "tier-1" list (FOMC rate decision/minutes, NFP, CPI, PCE, GDP advance, Fed Chair
  testimony).
- Policy (approved): no new entries **30 min before to 30 min after** high-impact events, **60/60 for
  FOMC, NFP and CPI**. Existing positions are **not** closed for news; normal risk and SL rules
  continue. SLs are never widened for news.
- **The Strategy Tester has no calendar data** (MQL5 calendar functions don't work there).
  So a `TITAN_CalendarExport.mq5` script exports history to `Common\Files\TITAN\calendar\*.csv`
  with a checksum, and the EA in tester mode reads that file. Backtests record which calendar file
  they used.
- FTMO Swing accounts have no news-trading restriction; this is TITAN's own risk policy.

**Safe fallback (approved): fail closed.** No new entries if the calendar is unavailable, stale
(last successful sync older than `max_staleness_hours`, default 12), incomplete (no USD events found
for the next 5 trading days, or a scheduled tier-1 event missing its time), or can't be verified
(export file checksum mismatch in tester).

**Acceptance tests**
- A2.1 Window logic: 30/30 ordinary, 60/60 FOMC/NFP/CPI, overlapping events, DST changes in New York and server time.
- A2.2 Unavailable, stale, incomplete and checksum-mismatched calendar → NO TRADE (tester).
- A2.3 Open position during a news window → not closed by the calendar module; SL unchanged.
- A2.4 Exported vs live calendar match for a sample month.
- A2.5 Each blocked signal logged with the event (or the fallback reason) that blocked it.

## R3 — Strategy health monitoring and automatic suspension

**Design**
- Per strategy version, after every closed trade: rolling expectancy (R) over last N trades,
  consecutive losses, drawdown in R, profit factor, and position of these values inside that
  strategy's **Monte Carlo band from its approved backtest** (5th–95th percentile).
- Suspension is written to MQL5 persistent state (the EA enforces it even if Python is down) and to
  the DB. Suspension can only be *added* by automation.
- **Reactivation (approved):** only after a successful retest (stages 2–5 of the approval pipeline
  on data not used before) **and** Omar's explicit approval record. Python can never reactivate a
  strategy; the EA refuses reactivation without Omar's approval record.

**Exact thresholds (documented for approval; config `strategy_health.active = false` until Omar
approves them).** Evaluated after each closed trade, per strategy version, once it has at least
**20 live/demo trades** (before that only rule S4 applies):

| Rule | Condition → suspend | Reference values |
|---|---|---|
| S1 Drawdown | Current drawdown in R (peak-to-trough of cumulative R) > the **95th percentile** of max drawdown from the strategy's approved Monte Carlo run (scaled to the same number of trades) | MC run stored with the approved version (R7) |
| S2 Losing streak | Current consecutive losses > the **99th percentile** of max losing streak in that Monte Carlo run | same |
| S3 Expectancy decay | Over the last **30** trades: mean R < 0 **and** one-sided Welch t-test against the backtest OOS expectancy gives **p < 0.10** | OOS expectancy and SD from approved backtest |
| S4 Hard loss cap | Strategy's cumulative loss since activation > **3.0 R** before it has 20 trades, or > **8.0 R** at any time | fixed |
| S5 Execution | Strategy's average slippage over the last 20 trades > **2×** the cost model's assumption | cost model of the approved version |
| S6 Drift | R4 drift status **RED** for the strategy | R4 |

Any single rule triggers suspension. Thresholds are frozen once approved and can only be changed by
Omar, recorded in DECISIONS.md.

**Acceptance tests**
- A3.1 One test per condition, each with a breaching sequence, a non-breaching sequence and the exact boundary value:
  - A3.S1 drawdown in R vs MC 95th percentile (scaled to trade count);
  - A3.S2 consecutive losses vs MC 99th percentile;
  - A3.S3 30-trade mean R < 0 with Welch p < 0.10 (and mean < 0 but p ≥ 0.10 → no suspension);
  - A3.S4 3.0 R loss before 20 trades, and 8.0 R total loss at any time;
  - A3.S5 average slippage over last 20 trades > 2× cost model;
  - A3.S6 R4 drift status RED (AMBER → no suspension);
  - A3.S0 fewer than 20 trades → only S4 evaluated.
- A3.2 Suspension survives EA and terminal restart; signals of a suspended strategy are rejected and logged.
- A3.3 Python may suspend; any reactivation attempt from Python, or without Omar's approval record, or without a passed retest → refused. Reactivation with both → accepted and logged.
- A3.4 With `active: false`, rules are evaluated and logged ("would suspend") but don't suspend.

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
  - broker position not in TITAN's state/journal → **ownership unverified: not closed, not modified,
    not adopted**; critical alert + entry lockout until Omar resolves it;
  - state position closed at broker → fetch closing deal, record outcome;
  - duplicate (two journaled positions for one intent) → close the newer one, lock out, alert;
  - TITAN-owned pending order without an active intent → cancel; unverified pending order → leave, alert, lock out.
- Python reconciles DB records with broker deal history (via `MetaTrader5` package) and with the
  EA's journal; discrepancies → R10 report.

**Acceptance tests**
- A6.1 Crash tests (terminal killed mid-trade, then restart) for each case above, in tester where possible and on demo.
- A6.2 Disconnection during order send → after reconnect, no duplicate order; outcome determined from deal history.
- A6.3 Unverified position present at startup → untouched, alert, entry lockout.
- A6.4 State file corrupted or missing → lockout (never a silent reset).
- A6.5 Partial failure: one of two closes fails during recovery → retried, alert, lockout remains.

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

**Design** (MQL5), modes approved by Omar:

| Mode | Effect |
|---|---|
| `KILL` (**default** emergency mode) | Block all new entries, cancel TITAN-owned pending orders, **close all TITAN-owned positions** |
| `ENTRY_BLOCK` (emergency entry block) | Block new entries only; existing TITAN positions keep their normal management |

- Triggers: EA input, terminal global variable `TITAN.KILL` / `TITAN.ENTRY_BLOCK`, or a request
  file from the dashboard (validated by the EA).
- Automatic lockouts use `ENTRY_BLOCK` semantics (plus Sentinel closes only on hard breaches):
  guardian stop levels, SL verification failure, repeated rejections, reconciliation mismatch,
  unverified ownership, state/DB corruption, calendar fallback (temporary), strategy suspension
  (per strategy).
- Persistence: global variables **and** state file, so the kill and lockouts survive EA, terminal
  and PC restarts. If either says "killed", TITAN treats itself as killed.
- `KILL` close failures or MT5 disconnected: persistent lockout stays on, alert sent, safe retries
  with backoff (only when connected and the symbol is tradable); the kill state stays on until every
  TITAN-owned position is confirmed closed from the broker's records.
- **Unresolved-position report**: while anything is unresolved, the EA writes and alerts an accurate
  list from broker data (not from intent): ticket, strategy, direction, volume, open price, current
  SL/TP, floating P/L, attempts, last retcode/error, last attempt time. Positions are reported
  "closed" only when the broker's deal history confirms it.
- Reset: manual only, with a logged reason. Temporary execution lockouts expire as defined in R5.
- Only positively identified TITAN-owned positions/orders are closed or cancelled.

**Acceptance tests**
- A9.1 `KILL` with TITAN positions, a manual trade, a foreign-EA position and an unverified TITAN-magic position → only journaled TITAN positions closed and TITAN pending orders cancelled; others untouched.
- A9.2 `ENTRY_BLOCK` → no new order possible (tested by attempting); open positions still managed (SL/TP/trailing).
- A9.3 Kill/lockout persists across EA reload, terminal restart, and with one of the two persistence stores deleted.
- A9.4 Close fails (simulated rejection / disconnect) → retry, alert, kill stays active; succeeds after reconnect.
- A9.5 Reset only through the manual path, with reason logged.
- A9.6 Disconnect during `KILL` → lockout persists, alert sent, no close attempts while disconnected, retries after reconnect.
- A9.7 Partial failure (2 of 3 closes succeed) → unresolved report lists exactly the remaining position with broker-sourced values; it is reported closed only after deal-history confirmation.
- A9.8 `KILL` is the default mode when the kill switch is triggered without a mode.

## Notifications (R1, R3, R5, R6, R9)

- Channels (approved): **MT5 push notifications (`SendNotification`) and email (`SendMail`)**. Both
  need settings in the terminal (MetaQuotes ID; SMTP) on Omar's PC. Neither works in the Strategy
  Tester, so tests use a recording stub plus one manual live check on demo.
- Alert types: emergency shutdown, risk violation, execution failure, strategy suspension,
  disconnection, recovery failure (plus ownership-unverified, which counts as a recovery failure).
- Duplicate protection: alert key = type + subject (e.g. strategy id, ticket); same key suppressed for a
  cooldown (default 15 min); suppressed count included in the next send; severity increases always
  send. The MT5 terminal also rate-limits notifications; de-duplication keeps TITAN under that limit.
- A failed send (e.g. no internet) is logged and retried; Python sentinel sends a second copy by
  email if the EA can't.

**Acceptance tests**
- AN.1 Each alert type produced by its trigger (stub records it).
- AN.2 Same alert repeated within cooldown → one send + suppressed count; severity increase → sent.
- AN.3 Send failure → logged and retried, trading safety unaffected.
- AN.4 Manual demo check: one push and one email actually received by Omar.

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

## R11 — Multi-AI advisory architecture (PROPOSED 2026-12-15, awaiting Omar's approval)

Requested by Omar on 2026-12-15. **Design only; nothing is implemented until Omar approves.** Live
trading stays disabled.

**Three independent perspectives**

| Perspective | Role | Where it runs | Authority |
|---|---|---|---|
| TITAN (MQL5 + Python Brain) | Analyses XAUUSD, evaluates the 7 strategies, proposes trades, records reasoning and market state, keeps the trade history | EA + Python | Proposes; the MQL5 Risk Guardian decides what may execute |
| Claude (Anthropic API) | The existing 4-agent panel: reviews proposals, analyses conditions, challenges assumptions, finds risks, recommends improvements | Python, Anthropic API | Advisory; can only block (NO TRADE), never place, resize up or approve past the Guardian |
| ChatGPT (OpenAI API) | Independent reviewer of the same evidence; challenges Claude's conclusions; finds overlooked risks; evaluates strategy performance; recommends research | Python, OpenAI API | Advisory; same limits as Claude |

"ChatGPT" here means **OpenAI's API**, called by TITAN's Python service. A ChatGPT chat session or
ChatGPT subscription isn't connected to TITAN and isn't used; API usage is billed separately from
any ChatGPT plan.

**Flow per proposed trade**
```
EA proposal file ─► Python builds ONE advisory packet (frozen, hashed)
                      ├─► Claude panel (Researcher → Skeptic → Execution Reviewer → Judge) ─► verdict C
                      └─► OpenAI reviewer (independent, sees the packet only)                 ─► verdict O
                    round 2 (optional, config): OpenAI critiques verdict C; Claude Skeptic critiques verdict O
                    ─► deterministic combiner (rules below) ─► verdict file ─► EA
EA: Risk Guardian re-check with fresh prices ─► execute or reject. Guardian never reads AI confidence.
```
Round 1 runs in parallel inside the existing 90-second proposal TTL. Neither AI sees the other's
round-1 answer, so they can't anchor on each other. Round 2 is recorded as critique; it never changes
a round-1 verdict and nobody is asked to agree.

**Advisory packet (one schema, both advisers)** — every field is `{value, source, as_of_utc, age_s, stale}`:
- XAUUSD bid, ask, spread (points and vs rolling median), last tick time (S1 FTMO MT5);
- recent bars D1/H4/H1/M15 (S1) and volatility (ATR, realised vol percentile);
- regime label, confidence and features (TITAN regime detector);
- the proposal: strategy id + version, direction, entry, SL, TP, R:R, risk %, lot size, reasoning text;
- open positions and combined open risk (TITAN state, broker-verified);
- calendar events in the next/last 24 h with impact (S9 MT5 calendar);
- strategy performance: Brain evidence for this strategy and regime (n, mean R, lower bound, drift status);
- the 10 most comparable past trades (same strategy, regime, session) with outcomes;
- `missing_or_stale`: list of fields that are absent or older than their limit.
Never included: TradingView data (policy), account login, server name, passwords, API keys.
Balance and equity are sent as % of initial, not account identifiers.

**Verdict schema (both advisers, strict JSON, validated)**
`recommendation: BUY | SELL | NO_TRADE` · `confidence: 0-1` · `evidence: [{claim, packet_fields[]}]`
(every claim must cite packet fields that exist) · `risks[]` · `improvements[]` ·
`invalidation_conditions[]` · `missing_or_stale_data[]` · `model_id`, `prompt_version`, `latency_ms`,
`cost_usd`. Invalid, late or uncited output = **UNAVAILABLE**, never a pass.

**Decision rules (deterministic, Python combiner, then MQL5)**
1. The Risk Guardian checks first and last. No AI output, vote or combination can override it, raise
   risk, change limits or enable a strategy.
2. AI can only make TITAN stricter: a verdict can block a trade, never create one, flip its direction
   or enlarge it. A BUY/SELL recommendation opposite to the proposal counts as NO_TRADE plus a recorded
   disagreement.
3. No majority vote. Combination is "all required advisers must allow".
4. Every disagreement (direction, NO_TRADE vs allow, confidence gap > 0.3, conflicting risk claims) is
   written to `advisory_disagreements` with both verdicts and the packet hash.
5. Missing or stale packet data is listed in the packet and in each verdict; if a required field is
   stale the combiner returns NO TRADE before calling any AI (saves cost, fails closed).
6. AI failure never touches account protection: the Guardian, Sentinel, kill switch and SL management
   run in MQL5 without Python (unchanged from R1/R9).
7. Research-mode outputs from either AI (improvements, new ideas) become proposals only (R7 registry,
   8-stage validation, Omar's approval).

**Gating mode (decision for Omar)** — `advisory.openai.mode`:
- `SHADOW` (proposed start): OpenAI reviews every proposal and everything is recorded, but its verdict
  doesn't gate entries. After ≥ 100 reviewed proposals, a report compares vetoed-vs-taken outcomes and
  calibration (Brier score) for both advisers, and Omar decides.
- `REQUIRED`: OpenAI must allow too; if it's unavailable, NO TRADE (consistent with D4 fail-closed, but
  every OpenAI outage then stops new entries).
The Claude panel stays REQUIRED as already approved (D4).

**OpenAI integration (checked 2026-12-15)**
| Item | Finding / design |
|---|---|
| Access | OpenAI API key from a dedicated OpenAI project, stored in environment/OS keyring like the Anthropic key; never in repo, config or logs |
| Endpoint | Responses API with JSON-schema structured output; model ID is a config value checked at integration |
| Data use | API data isn't used for training by default; abuse-monitoring logs kept up to 30 days; zero data retention needs OpenAI's approval and excludes Batches/Files ([your data](https://developers.openai.com/api/docs/guides/your-data)) |
| Rate limits | RPM/TPM/RPD/TPD per model; tiers by credit purchased: Build ($5 bought, $500/month cap), Launch ($100, $5,000/month); HTTP 429 `rate_limit_exceeded` → retry once within TTL, else UNAVAILABLE; billing 429s aren't retried ([rate limits](https://developers.openai.com/api/docs/guides/rate-limits)) |
| Availability | Timeout per call inside the 90 s TTL; circuit breaker after 3 consecutive failures (15 min); status shown on dashboard; alert on breaker open |
| Security | Packet content is data, not instructions (prompt-injection guard in system prompt and schema); outbound calls only to the two API hosts; spend cap set in the OpenAI project and enforced again in TITAN config (`advisory.monthly_budget_usd`) |
| FTMO data | Packets contain FTMO-derived prices sent to two AI providers. FTMO's terms on sharing market data with third-party services are to be checked before Phase 7 (same open item as S1 export) |

**Estimated costs** (per proposal, packet ~15k input tokens, ~1.5k output per adviser call)
| Item | Estimate |
|---|---|
| Claude panel, 4 calls on Claude Opus 5.5 ($4 / $20 per M tokens) | ~$0.40 |
| OpenAI round 1 + round 2 on a flagship model (third-party listing: $8 / $40 per M; [benchlm](https://benchlm.ai/openai/api-pricing), verify at purchase) | ~$0.36; ~$0.09 on a $2 / $10 mid-tier model |
| At ~2 proposals per trading day (~44/month) | Claude ~$18 + OpenAI ~$4-16 ≈ **$22-34/month** |
| Research mode (weekly reviews, batch API at 50% off) | ~$5-10/month per provider |

**Acceptance tests (before R11 can be called working)**
- A11.1 Packet: every field carries source and timestamps; a stale or missing required field → NO TRADE before any AI call; TradingView-sourced or identifier fields rejected by schema.
- A11.2 Independence: round-1 prompts for each adviser contain no output of the other (checked by hash).
- A11.3 Verdict validation: invalid JSON, missing fields, uncited claims, claims citing absent fields, late reply → UNAVAILABLE.
- A11.4 Stricter-only: for every combination of verdicts (BUY/SELL/NO_TRADE/UNAVAILABLE × 2 advisers × 2 modes) the combiner never allows a trade the Guardian or a required adviser blocks, never changes direction or size; table-driven test.
- A11.5 Disagreement log: every disagreement type is recorded with both verdicts and the packet hash.
- A11.6 Failure isolation: OpenAI down, Anthropic down, both down, Python killed → Guardian, Sentinel, kill switch and SL management keep working (tester + demo drill); entries follow the mode rules.
- A11.7 No authority: the advisory package can't import order, risk-limit or strategy-activation code; the EA ignores any AI field except the final combined verdict.
- A11.8 Budget and rate limits: monthly cap reached → advisers UNAVAILABLE (alert), 429 handling, circuit breaker.
- A11.9 Secrets: API keys never appear in logs, packets, DB or the repo (scan test).
- A11.10 Shadow report: calibration and vetoed-vs-taken outcome report reproducible from the DB.

---

## Dependencies

```
Phase 1 foundation (health, bridge, DB, logging)  ── done, awaiting compile on Omar's PC
   │
   ├─► Alerts (push + email, de-dup) ──┐
   ├─► R9 kill switch + lockout state  ─┤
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

R11 multi-AI advisory (proposed):
   Phase 2 Guardian + R9 (protection must not depend on AI) ─┐
   Phase 3 regime + R2 calendar (packet fields)              ├─► Phase 7 AI layer: packet, Claude panel,
   Brain evidence (PR #4) + Phase 9 DB (comparable trades)   │    OpenAI reviewer, combiner ─► R10 shadow report
   R7 registry (model + prompt versions)                     ─┘
```

**External dependencies**
1. **Omar's Windows PC with MT5 + MetaEditor**: needed for every compile and every tester run (R8 makes
   this a hard gate from Phase 2). This is the main blocker right now.
2. MT5 economic calendar available on the FTMO terminal (live), plus exported history for backtests (R2).
3. `MetaTrader5` Python package on the PC for broker deal history (R6, R10).
4. An alert channel for R1/R5/R9: MT5 push notifications (`SendNotification`, needs MetaQuotes ID in
   terminal settings), email (`SendMail`, needs SMTP settings) or both — Omar to choose.
5. (R11) OpenAI API account with a dedicated project key, spend cap and credit; Anthropic API key (already planned).

## Updated phase plan

| Phase | Original scope | + requirements |
|---|---|---|
| 1 | Foundation | (done) |
| 2 | Risk Guardian | **Alerts** (push + email, de-duplication; used by R1, R3, R5, R6, R9), **R9** kill switch & lockouts, **R5** pre-trade checks, **R8** tester harness + first tester tests, persistent state groundwork for R6 |
| 2b | — | **R1** Risk Sentinel EA + Python sentinel |
| 3 | Market intelligence | **R2** calendar restrictions + calendar export for tester |
| 4 | Strategy modules | tester tests per strategy (R8) |
| 5 | Backtesting | **R7** version/experiment registry and rollback; Monte Carlo bands stored for R3 |
| 6 | Strategy competition | **R3** strategy health & suspension |
| 7 | AI agents | model versions recorded (R7); **R11** advisory packet, OpenAI reviewer (SHADOW), combiner, disagreement log (if approved) |
| 8 | Execution | **R5** post-fill checks, **R6** recovery & reconciliation, expected-trade journal |
| 9 | Dashboard & monitoring | **R10** reporting incl. R11 shadow/calibration report, **R4** drift detection; dashboard shows R1–R10 states and sends kill/disable requests |
| 10 | Integration | full R8 tester suite + crash/recovery drills on demo |

## Decisions (resolved 2026-12-14)

See `docs/DECISIONS.md`. **Plan approved by Omar on 2026-12-14**, including the R3 thresholds.
`strategy_health.active` is switched on only after the R3 code passes its acceptance tests.

# PROJECT TITAN — Architecture (Stage 1)

Status: **design only** (updated for directive 2, Phase 0). No trading code exists yet. Nothing in this document has been
compiled, backtested or run against a broker.

Instrument: XAUUSD only. Target account: FTMO $100,000, 2-Step, Swing account type.
NasdaqDay is not used, copied or modified. TITAN shares no files, magic numbers or
global variables with it.

---

## 1. Guiding decisions

| # | Decision | Why |
|---|----------|-----|
| D1 | **The MQL5 EA is the sole authority over orders and risk.** Python and Claude can only *propose* or *veto*; they can never place, modify or close an order themselves. | Risk protection must keep working when Python, the Claude API or the network fail. A process that can't send orders can't bypass the Risk Guardian. |
| D2 | **Regime detection and the seven strategies are implemented in MQL5**, inside the EA. Python holds a *reference* implementation used for research, with parity tests against EA signal logs. | (a) The live EA must be able to evaluate setups without Python. (b) MT5's Strategy Tester with real ticks is the most realistic backtester available for this broker's XAUUSD feed, spreads and contract specs. (c) One live source of truth avoids "the backtest traded different logic than production". Cost: logic is written twice; parity tests (Stage 10) control the drift. |
| D3 | **AI review is a gate that can only make things stricter.** The Chief Judge may approve, reject or defer a proposal that already passed deterministic checks. It cannot raise risk, widen stops, add trades or change parameters. | Spec §5/§14: Claude never bypasses the Risk Guardian, never authorizes trades on its own. |
| D4 | **Fail closed when the AI layer is required and unavailable**: missing, late, malformed or contradictory agent output = NO TRADE. Open positions keep being managed by the EA. There is no "trade without AI" mode. | Directive 2 §5/§14 requires fail-closed. |
| D5 | **File-based bridge** between EA and Python via the MT5 `Common\Files\TITAN\` folder, JSON messages with schema version, sequence number, timestamps and TTL. No DLLs, no sockets in the EA. | `FileOpen(..., FILE_COMMON)` is standard MQL5, works in the tester and live, needs no "Allow DLL imports", and survives restarts. Latency (≈1 s polling) is acceptable for M15+ entries. |
| D6 | **Hard limits live in two places**: FTMO's official limits (verified, configurable) and TITAN's *internal* limits, which are stricter. The guardian always enforces the stricter one. | Gives a buffer for slippage, gaps and swap/commission drift before an FTMO breach. |
| D7 | **Strategies start DISABLED.** A strategy is eligible for live/demo trading only after it passes the validation gate (§9) and Omar approves it. | "A strategy must earn the right to participate." |
| D8 | **Hedging-first, netting-aware.** On a hedging account each strategy owns its positions via a unique magic number (base 7_700_000 + strategy no.). On a netting account TITAN runs in single-owner compatibility mode: one strategy may hold the net position at a time, others are blocked. If position ownership cannot be proven, multi-strategy execution is blocked. | Directive 2 §2. |
| D9 | **All XAUUSD positions are treated as one correlated exposure.** Multiple positions are allowed only within a portfolio cap: total open worst-case risk ≤ `max_open_risk_pct` (default 1.0%), max simultaneous positions (default 2), no opposite-direction positions (they pay spread twice for zero net exposure), and a new position must come from a different strategy than any open one. | Every TITAN position is the same instrument, so two strategies long gold at once is one larger bet, not diversification. |
| D10 | **Backtesting = MT5 Strategy Tester (authoritative) + Python research framework.** The tester runs the real EA on real ticks with the broker's specs; Python orchestrates tester runs (command-line `/config:` ini), validates data, and does walk-forward, Monte Carlo, stress, FTMO simulation and reporting on the exported trades. Python reference strategies exist for fast research only and **never count as approval evidence**. | Omar's requirement (2026-12-13): backtests must validate the actual MQL5 strategy and execution code. |

## 2. Component map

```
                       ┌──────────────────────── MetaTrader 5 terminal (Windows) ───────────────────────┐
                       │  TITAN.mq5 (Expert Advisor)                                                     │
 broker feed ─ticks──► │  Core: config, logger, state store, symbol/account validation, heartbeat       │
                       │  Market: indicator cache, MTF (D1/H4/H1/M15/M5) features, RegimeDetector        │
                       │  Strategies: S1..S7 (each: Evaluate → Signal{dir, entry, SL, TP, score})        │
                       │  Selection: StrategyManager (eligibility, conflicts, ranking, no-trade)         │
                       │  Risk: RiskGuardian (FTMO + internal limits, sizing, kill switch) ◄── authority │
                       │  Execution: OrderExecutor, PositionManager (BE, trailing, partials), Reconciler │
                       │  Bridge: writes proposals/state, reads verdicts (JSON in Common\Files\TITAN)    │
                       └───────────────▲───────────────────────────────────────┬──────────────────────┘
                                       │ verdicts (approve/reject/defer)       │ proposals, state, trades
                       ┌───────────────┴───────────────────────────────────────▼──────────────────────┐
                       │  Python service (titan/)                                                       │
                       │  bridge: file watcher, schema validation (pydantic), heartbeat                 │
                       │  agents: Researcher, Skeptic, Execution Reviewer, Chief Judge (Claude API,     │
                       │          structured JSON output, strict validation, timeouts → DEFER)          │
                       │  storage: SQLite (WAL) + nightly backups → trades, signals, decisions, configs │
                       │  research/backtest: data loader, reference strategies, walk-forward, Monte Carlo│
                       │  dashboard: local web UI (read-only + kill switch request)                     │
                       └────────────────────────────────────────────────────────────────────────────────┘
```

## 3. Decision pipeline (one evaluation cycle, on new M15 bar)

1. **Pre-checks** (EA): terminal connected, trading allowed, symbol XAUUSD tradable, account
   data fresh, no kill switch, guardian state = NORMAL. Any failure → no evaluation, log reason.
2. **RegimeDetector** computes features on D1/H4/H1/M15 and returns
   `{regime, direction_bias, confidence 0..1, features}`. Confidence below threshold → abstain.
3. **StrategyManager** asks only strategies that are (a) enabled, (b) validated and
   (c) mapped to the current regime to `Evaluate()`. Each returns `NoSignal` or a `Signal`.
4. Manager drops signals with invalid SL, R:R below minimum, spread/volatility filter failures,
   or conflicting direction with an open position; ranks remaining by
   `score = setup_quality × regime_fit × validated_edge_weight`; picks at most one per cycle, and only if portfolio rules (D9) allow another position.
5. **RiskGuardian.PreTradeCheck** computes risk % (0.10–0.50, §6), lot size from broker
   `SYMBOL_TRADE_TICK_VALUE / TICK_SIZE / VOLUME_MIN / VOLUME_STEP / VOLUME_MAX`, worst-case loss
   including commission estimate, and checks it against daily and total headroom. Reject → log.
6. **AI review** (required for every entry): EA writes a proposal file; Python runs the 4 agents and
   writes a verdict within the TTL (default 90 s). Missing/late/invalid/contradictory verdict → NO TRADE (fail closed).
7. **RiskGuardian re-check** with fresh prices (the world moved during review).
8. **OrderExecutor** sends the order **with SL attached**, checks the retcode, then verifies the
   position's SL on the server. If the SL is missing or wrong and can't be fixed immediately → close
   the position and raise an alert.
9. Everything (signal, scores, risk calc, verdict, order result) is logged by the EA and mirrored
   to the database by Python.

Steps 1–5 and 7–8 never depend on Python. Step 6 does, which is why a Python or API outage means no new entries.

## 4. Regime detector (Stage 4 — design)

Quantitative features, not labels picked by eye:

- Trend: slope of EMA(50) on D1/H4 normalised by ATR; ADX(14) on H4/H1; higher-high/higher-low structure count.
- Volatility: ATR(14) percentile vs trailing 1-year distribution (per timeframe); realized vol ratio short/long.
- Range/consolidation: Bollinger bandwidth percentile; efficiency ratio (Kaufman); range-bound share of last N bars.
- Uncertainty: disagreement between timeframes; regime flip frequency.

Output classes: `TREND_UP, TREND_DOWN, RANGE, CONSOLIDATION, VOL_EXPANSION, ABNORMAL_VOL, UNCERTAIN`,
plus a confidence. Thresholds are set in-sample and **frozen before out-of-sample testing**.
Validation: label stability, forward-return separation between classes, and whether strategies
actually perform differently by class (if they don't, the detector adds nothing).

## 5. Strategy modules (Stage 5 — interface)

Every strategy implements the same MQL5 interface (`CStrategyBase`):

```
string  Id();                       // e.g. "S2_TREND_PULLBACK"
string  Version();                  // bumped on any parameter or logic change
bool    IsEligible(const RegimeState &r);           // activation/deactivation conditions
bool    Evaluate(const MarketSnapshot &m, Signal &out); // entry logic + SL method + quality score
void    ManagePosition(const PositionInfo &p, ManageAction &out); // its own exit logic
```

| Strategy | Intended regime | Entry idea (to be tested, not assumed) | SL method |
|---|---|---|---|
| S1 Trend following | TREND_* with high confidence | H4/H1 trend aligned, M15 break of structure in trend direction | Beyond last H1 swing, min k×ATR |
| S2 Trend pullback | TREND_* | Pullback into H1 EMA/value zone, M15 rejection | Beyond pullback extreme |
| S3 Liquidity sweep reversal | RANGE, end of TREND | Sweep of prior day/session high/low then close back inside | Beyond sweep wick + buffer |
| S4 Breakout & retest | CONSOLIDATION → VOL_EXPANSION | H1 range break, M15 retest holds | Inside range, beyond retest low/high |
| S5 Range trading | RANGE | Rejection at measured range boundary | Outside boundary + ATR buffer |
| S6 Momentum continuation | VOL_EXPANSION with trend | Strong impulse bar(s), shallow pause, continuation | Below pause low |
| S7 Mean reversion | RANGE / extended moves | Z-score of price vs mean beyond threshold, reversal confirmation | Beyond extension extreme |

Each strategy keeps its own performance record keyed by `(strategy_id, version)`.

## 6. Adaptive risk (Stage 3)

```
risk% = clamp( base 0.10%
             + 0.40% × w_regime(confidence) × w_strategy(validated edge, recent reliability)
                     × w_setup(quality score),
             0.10%, 0.50% )
        × drawdown_scaler   (1.0 → 0.0 as daily/total headroom shrinks)
        × volatility_scaler (reduce in ABNORMAL_VOL)
```

- Weights are 0..1 and can only be earned through out-of-sample evidence; an unvalidated
  strategy has `w_strategy = 0` → 0.10% at most (and in practice it is disabled).
- No input increases risk after wins or after losses. Recent reliability can only *reduce* risk.
- Lot size: `lots = risk_money / (SL_distance / tick_size × tick_value_loss)`, rounded **down** to
  `VOLUME_STEP`; if below `VOLUME_MIN` → reject (never round up into more risk).
- Worst-case loss for the guardian = SL loss + round-trip commission + spread allowance + slippage allowance.

## 7. Risk Guardian (Stage 3 — deterministic, MQL5)

States: `NORMAL → RESTRICTED (reduced risk) → HALTED_DAY (no new entries until next FTMO day) → HALTED_TOTAL (no new entries, manual reset only) → KILLED (flatten + disable)`.

Checks before every new order and on every tick/timer:

- **Daily floor** = balance at 00:00 CE(S)T − 5% × initial capital (FTMO). Internal stop at a stricter %. Equity includes floating P/L, swaps and commissions.
- **Total floor** = initial capital × 90% (static). Internal stop stricter.
- **Headroom test**: `equity − Σ open worst-case loss − new trade worst-case loss ≥ floor + buffer`, for both floors.
- Max open positions, max total open risk %, max trades per day, min minutes between entries, no opposite-direction positions, duplicate detection by `(strategy, bar time, direction)` key.
- Spread and data freshness checks; missing account info → fail closed (no new entries).
- **Kill switch**: input parameter, a global variable, or a file flag from the dashboard → close all TITAN positions, delete pending orders, refuse new entries until manually re-armed.
- Every decision is logged with its inputs.
- **Shared accounts** (other EAs or manual trades on the same account, e.g. NasdaqDay on the FTMO trial): all levels are measured on the whole account and foreign exposure enters the headroom test. Proposed in `SHARED_ACCOUNT_POLICY.md` (2026-12-16), awaiting Omar's approval.

Time handling: FTMO's day resets at 00:00 CE(S)T (Europe/Prague). Broker server time is read from
`TimeTradeServer()`; the EA computes the Prague offset with explicit EU DST rules (last Sunday of
March/October, 01:00 UTC) and unit-tests the transitions. It does not assume broker time = Prague time.

**Known operational limits (must be accepted, cannot be coded away):** if the PC, MT5 terminal or
the broker connection is down, the EA cannot act. Price gaps (weekend, news) can jump past a stop
and past the internal buffer. Mitigations: run on a VPS, server-side SL on every position, keep
total open risk well below daily headroom, internal limits stricter than FTMO's.

## 8. Four-agent AI layer (Stage 7 — Python)

- Agents run in sequence: Researcher → Skeptic → Execution Reviewer → Chief Judge, each with a
  narrow prompt, the same structured trade context, and a **JSON schema** for its output
  (validated with pydantic; invalid output = DEFER).
- Trade-review mode (latency-bound, per proposal) and research mode (offline, daily/weekly:
  performance review, experiment proposals). Research-mode output is a *proposal* stored in the DB;
  it never changes live parameters. A change goes: proposal → backtest + walk-forward → Omar's approval → new strategy version.
- API key from environment variable / OS keyring, never in code, config files or logs.
- Model choice, timeouts, retry policy and cost caps are config values; current model IDs are
  checked at integration time (Stage 7).

## 9. Validation gate (Stages 5 and 10)

A strategy version may be enabled for demo only if, after realistic costs:

- In-sample / out-of-sample split decided **before** looking at results; OOS ≥ 30% of history.
- Walk-forward: positive expectancy in a clear majority of OOS windows, not one lucky window.
- Minimum trade count (provisional: ≥ 100 OOS trades; lower counts reported as "insufficient evidence").
- Profit factor, expectancy (R), max DD, recovery factor reported per regime and vs. a simple baseline
  (e.g. random-entry with same SL/TP and frequency, and buy-and-hold).
- Monte Carlo (trade resampling + cost shocks) shows the FTMO daily and total limits are not breached
  at the chosen risk in the 95th percentile path.
- Cost stress: still positive with spread ×1.5 and extra slippage.
- Skeptic report reviewed; Omar approves.

No numbers will be reported that weren't produced by an actual run, and each report states data
source, period, costs and software used.

## 10. Storage

SQLite (WAL mode) in Python, file `data/titan.db`, nightly copy to `backups/` with rotation.
Core tables: `config_versions, strategy_versions, regime_snapshots, signals, proposals,
agent_reports, verdicts, risk_decisions, orders, trades, equity_snapshots, events`.
The EA also writes its own CSV journal so the record survives a Python outage.

## 11. Repository layout

```
titan/
  README.md
  config/                 FTMO + internal limits, strategy params (versioned JSON)
  docs/                   architecture, FTMO rules, stage reports, runbooks
  schemas/                JSON schemas for bridge messages and agent outputs
  mql5/Experts/TITAN/     TITAN.mq5 (entry point)
  mql5/Include/TITAN/     Core, Risk, Market, Strategies, Selection, Execution, Bridge
  python/titan/           common, bridge, data, regime, research, backtest, agents, storage, dashboard
  python/tests/           pytest suite
```

## 12. Open questions for Omar

1. ~~AI-outage policy~~ resolved by directive 2: fail closed.
2. Where does MT5 run: home PC or VPS? (affects the operational-limit risk above)
3. Broker server for the FTMO account (affects contract specs, commission, server time).
4. Historical data: MT5 broker history only, or an additional tick source for longer backtests?
5. Content of the ChatGPT conversation, to reconcile with this design.

## Implemented decision chain (2026-12-27, dry run)

```
EA (MQL5, sole authority)                             Python (can't trade)
account -> deal history -> size, day start, streak    titan.monitor: reads state/ea_status.json,
guardian state (saved, hash + revision)                 recomputes the loss limits, alerts
news calendar, weekend, other trades                  titan.dashboard: local page, stop requests only
proposal -> GPreTrade -> order plan -> journal          (requests/stop.txt)
                         (no send step)
```

`Risk/Engine.mqh` joins the parts. Loss levels are checked on every tick; the full account refresh
runs every 5 seconds and at the FTMO day change. Strategy Tester runs write to `TITAN_TESTER`, never
to the live `TITAN` folder.

# TITAN — Backtesting and validation plan

Updated 2026-12-14. Supersedes nothing approved earlier. It consolidates `PHASE0_AUDIT.md` §8–9,
`EXPANSION_PLAN.md` R8, and Omar's data-source policy.

## 1. What counts as evidence

| Method | Counts as validation? |
|---|---|
| **MT5 Strategy Tester running the compiled TITAN EA** on FTMO data | **Yes. The only method that does.** |
| Demo forward test of the same EA build | Yes (stage 6 of strategy approval) |
| Python backtests / research models | No. Supplementary research only. |
| TradingView Pine Script experiments | No. Exploratory idea checks only. Never stored in TITAN. |

## 2. Data

- Primary: FTMO MT5 history (register S1), coverage proven by `TITAN_DataCoverage.mq5` first.
- Tester modelling: "Every tick based on real ticks" where real ticks exist; otherwise the best
  available mode, reported per period.
- Target window 10 years. Splits are fixed **after** the coverage audit and **before** any
  strategy result is seen: development / validation / untouched out-of-sample (chronological).
  The earlier proposal (dev 2015–21, val 2022–23, OOS 2024+) is used if coverage allows.
- Unavailable periods are listed in every report.
- Costs: FTMO commission and swaps from the terminal; spreads from tick data; slippage model
  calibrated from demo fills; stress versions (spread ×1.5, extra slippage).

## 3. Runs (Phase 5 harness, Python orchestrates MT5)

1. Per strategy, per period: tester run → EA journals + MT5 report → metrics.
2. Walk-forward: rolling windows; parameters chosen only on past windows.
3. Monte Carlo on the tester's trade list (sequence, spread, slippage, missed fills).
4. Stress: high spread, gaps, consecutive losses, disconnect simulation, data gaps.
5. FTMO simulation on the tester equity curve: daily loss (Prague midnight), max loss, targets.
6. Portfolio run with all eligible strategies + Risk Guardian + Sentinel.
7. R8 integration tests (guardian, kill switch, recovery, calendar) in the tester.

Every run is registered (R7): EA build/commit, config hash, dataset coverage report, tester
settings, results, report hash. Failed runs are kept.

## 4. Visual testing (for Omar)

- MT5 Strategy Tester **visual mode** shows the real EA candle by candle.
- In visual mode (`MQLInfoInteger(MQL_VISUAL_MODE)`), the EA draws on the chart: regime label,
  each strategy's signal or "no trade" with reason, the selected setup, entry/SL/TP lines,
  position size and risk %, Risk Guardian decisions (approved/rejected with reason), lockouts and
  news windows. Drawing is disabled outside visual mode so it can't affect performance.
- A short guide (`docs/VISUAL_TESTING.md`, Phase 4–5) explains how to run it and what each marker means.

## 5. Acceptance thresholds

Pre-registered thresholds from `PHASE0_AUDIT.md` §8 apply unchanged; they are frozen.

## 6. Acceptance tests (validation framework)

- V1 Harness refuses to mark a strategy stage as passed unless the evidence comes from a tester run of a registered EA build.
- V2 Re-running a registered tester run reproduces the same results hash.
- V3 Reports list data coverage and unavailable periods.
- V4 Visual mode markers appear for: signal, no-trade reason, entry, SL, TP, guardian decision (checked on a short tester run on Omar's PC).
- V5 Python/Pine results are labelled "supplementary" in every report and can't move a strategy's approval stage.

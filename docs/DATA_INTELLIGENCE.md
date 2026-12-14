# TITAN — Data Intelligence architecture

Updated 2026-12-14 for Omar's data-source policy (see `docs/DECISIONS.md`). Sources and their
licence status: `docs/DATA_SOURCE_REGISTER.md`.

This does not change the approved core: seven strategies, four Claude agents with controlled
learning, independent Risk Guardian, MQL5 authority over orders, live trading disabled.

## 1. Layers

```
 S1 FTMO MT5 (authoritative)        S4/S5/S6 public macro sources        S9 MT5 calendar
  ticks, bars, spreads, specs        CPI, PCE, NFP, Fed, yields, COT       event times
        │                                     │                                 │
        ▼                                     ▼                                 ▼
  MT5 Strategy Tester  ◄─ the real EA ─┐   Python ingestion (titan/data/)   EA (live) +
  (backtests, visual mode)             │   - source metadata per dataset     exported file (tester)
        │                              │   - publication timestamps               │
        ▼                              │   - point-in-time ("as known then")      │
  EA decision + trade journals ────────┴──► SQLite research DB ◄─────────────────┘
                                              │
                                              ▼
                              Python analysis: walk-forward, Monte Carlo, drift,
                              regime studies, agent research context
```

TradingView is **outside** this diagram on purpose: nothing from it enters the database, the
Python learning engine or the EA. Pine idea checks happen inside TradingView, and only Omar's
conclusions (e.g. "idea X looks worth building") are written down, as ideas to test.

## 2. Point-in-time rule (no look-ahead)

Every external record has two times:
- `period` / `as_of`: what the number describes (e.g. CPI for November);
- `available_at_utc`: when it was actually published (release time from the agency schedule, or
  the ALFRED vintage start). COT: Friday 15:30 ET, not the Tuesday as-of date.

Strategies, the regime detector and the agents can only see records with
`available_at_utc <= decision_time_utc`. Revised values are used only from their own vintage
date. This is enforced in the data access layer (one function), not left to each caller.

## 3. Dataset metadata (stored for every dataset)

`source_id, endpoint_or_file, retrieved_at_utc, source_timezone, coverage_start, coverage_end,
gaps (list), record_count, file_sha256, licence_status (from register), ingestion_code_version,
quality_checks (results)`.

## 4. Quality checks (before a dataset is usable)

Ticks/bars: duplicates, out-of-order timestamps, gaps vs expected sessions, zero/negative or
inverted spreads, price spikes vs rolling ATR, weekend data, DST transitions and broker server
timezone. Macro: missing releases vs schedule, publication time present, units consistent.
Failures are recorded; data is never silently repaired or filled.

## 5. FTMO historical coverage (10-year target)

The target stays 10 years of XAUUSD history. **Nothing is claimed until audited.**
`mql5/Scripts/TITAN/TITAN_DataCoverage.mq5` reports, from Omar's FTMO terminal:
first available date for M1/H1/D1 on the server and in the terminal, bar counts, and for each year a
sample week of real ticks (tick count, bid/ask present, median spread). The output decides:
- years with real ticks → "Every tick based on real ticks" backtests;
- years with M1 bars only → M1-based modelling, reported as lower fidelity;
- years with nothing → reported as unavailable. Not filled from other sources unless a licensed
  source (register status APPROVED) covers them, and then reported as non-FTMO data.

## 6. Acceptance tests (data layer)

- D1 Ingesting from any source whose register status isn't APPROVED fails.
- D2 TradingView: no code path in `python/` or `mql5/` fetches or stores TradingView data (static test).
- D3 Point-in-time: a query at time T never returns a record with `available_at_utc > T` (property test with revisions and COT timing).
- D4 Every dataset row in the DB has complete metadata (section 3); missing fields reject the dataset.
- D5 Quality checks detect injected duplicates, gaps, inverted spreads, spikes and DST errors.
- D6 Coverage report from the FTMO terminal is committed to `docs/test-runs/` before any claim about history length.
- D7 Gaps appear in reports; no synthetic bars are created.

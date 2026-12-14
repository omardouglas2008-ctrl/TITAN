# Instructions for Claude Code sessions working on PROJECT TITAN

Read this first. These rules come from Omar's approved decisions (`docs/DECISIONS.md`) and override
convenience. If a request conflicts with them, stop and ask Omar.

## Never
1. Modify, copy from, merge with or depend on NasdaqDay.
2. Enable live trading (`live_trading_enabled` stays `false`) or deploy untested changes.
3. Let AI (Claude agents, Python) place, modify or close orders, bypass the Risk Guardian, raise
   risk, or reactivate a suspended strategy.
4. Trade without a verified stop loss. Use martingale, grid, averaging down or recovery sizing.
5. Touch positions/orders whose TITAN ownership isn't verified (magic range **and** journal record).
6. Fabricate data, backtest results or test outcomes, or claim MQL5 compiles/works without the
   compiler/tester output. MetaEditor and MT5 aren't available in Claude's container; say so.
7. Silently change risk limits, acceptance thresholds, architecture decisions or data-source status.
8. Let the payout target or challenge reserve influence trading or risk.
9. **TradingView:** no bulk collection, scraping, downloading, extraction or transfer of TradingView
   data into TITAN's database, Python engine, files or any storage; no automated TradingView data
   pipeline. Only Pine Script idea checks that keep data inside TradingView, within its terms and
   Omar's quota (10 calls/day). Pine results are exploratory, never validation.
10. Ingest any data source whose status in `docs/DATA_SOURCE_REGISTER.md` isn't APPROVED
    (Dukascopy is blocked pending written permission).
11. Commit secrets (API keys, passwords, account credentials).

## Always
- MT5/FTMO data is authoritative for prices, spreads, execution and backtests.
- Validation = the compiled MQL5 EA in the MT5 Strategy Tester (plus demo). Python and Pine are supplementary.
- Store source, timestamps (incl. publication time), timezone and quality metadata for every dataset; prevent look-ahead.
- Report unavailable data periods; never fill gaps with invented data.
- Fail closed on missing/stale data, calendar, specs, AI responses or unverifiable risk.
- Work one phase at a time: implement, run tests, report (completed / incomplete / defects /
  tests actually run / risks / next), then wait for Omar's approval.
- Record every decision Omar makes in `docs/DECISIONS.md` the same day.
- Keep the approved core: 7 strategies, 4 Claude agents with controlled learning, independent Risk
  Guardian, Sentinel, R1–R10.

## Where things are
- Decisions: `docs/DECISIONS.md` · Architecture: `docs/ARCHITECTURE.md`
- Data: `docs/DATA_INTELLIGENCE.md`, `docs/DATA_SOURCE_REGISTER.md`
- Validation: `docs/BACKTESTING_VALIDATION_PLAN.md` · R1–R10: `docs/EXPANSION_PLAN.md`
- Config (validated, rejects unsafe values): `config/ftmo_2step_swing_100k.json`
- Tests: `cd python && python -m pytest` · MQL5 tests: `mql5/Scripts/TITAN/TITAN_UnitTests.mq5` (run on Omar's PC)

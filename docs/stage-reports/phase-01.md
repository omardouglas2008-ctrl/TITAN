# Phase 1 report — Foundation (2026-12-13)

Live trading: **disabled**. The Phase 1 EA contains no order code at all.

## Completed
**Python (`python/titan/`)**
- `common/models.py`: typed models (account, symbol spec, tick, margin/execution modes, health).
- `common/logging_setup.py`: JSON-lines logging with API-key/password redaction.
- `storage/db.py`: SQLite with WAL, versioned migrations (`PRAGMA user_version`), event log, online backups with rotation.
- `bridge/messages.py`: EA⇄Python message envelope (schema v1, seq, TTL), atomic writes, fail-closed reader (malformed, stale, future-dated, replayed → ignored).
- `data/mt5_connector.py`: read-only MT5 access (account, server, margin mode, XAUUSD spec, ticks). Finds suffixed gold symbols, refuses ambiguous ones. No order functions.
- `common/health.py`: fail-closed health evaluation, incl. account-mode → execution mode (hedging → multi-strategy, netting → single owner, other → blocked) and "server not confirmed by Omar" block.
- `detect.py`: `python -m titan.detect` account-setup report, stored in the DB.
- `research/payout.py` + DB table `reward_periods`: payout planning (gross, share, estimate, actual kept separate). Config rejects any setting that lets the payout target influence trading; a test checks trading code never imports it.
- `research/reserve.py` + DB `reserve_ledger`: replacement-challenge reserve (50% of actual payouts until fee × 1.25, then 25%); DB refuses contributions from unpaid periods and withdrawals without approval.

**MQL5 (`mql5/`)**
- `Experts/TITAN/TITAN.mq5`: XAUUSD-only EA, account/server/margin-mode detection, contract-spec read-out and validation, health checks on a timer, chart status, file log, status file for Python. No trading.
- `Include/TITAN/Core/*`: Version (magic range 7700000–7700099), Logger, PragueTime (FTMO day, EU DST), AccountDetect, SymbolSpec, Health.
- `Include/TITAN/Bridge/StatusWriter.mqh`: UTF-8 atomic status envelope (same schema as Python).
- `Scripts/TITAN/TITAN_UnitTests.mq5`: 27 MQL5 checks mirroring the Python test vectors.

**Docs:** `docs/INSTALL_WINDOWS.md`, this report.

## Tests actually run
- Python 3.13 on Linux (Claude's container): `python -m pytest` → **77 passed** (config 22, FTMO time 6, Phase 1 foundation 30, payout 9, reserve 10). MT5 is simulated with a fake module whose fields match the real `MetaTrader5` API.
- `python -m titan.detect` run on Linux without MT5: printed BLOCKED with the expected reasons (fail-closed path only).

## Not tested (needs Omar's PC)
- **MQL5 has not been compiled.** MetaEditor isn't available in this environment. Compile errors are possible.
- MQL5 unit-test script not run.
- EA not attached to a real chart; real account detection, real spec values, session check, status file and logs unverified.
- `MetaTrader5` Python package not exercised against a real terminal.

## Known limitations / defects
- In the Strategy Tester, `TimeGMT()` follows simulated server time, so the server→UTC offset must be set via `InpTesterServerUtcOffsetMin`. FTMO server time zone (and whether it follows US or EU DST) is unknown until observed. This must be solved before Phase 2's daily-loss logic is backtested.
- Expected server/login are EA inputs for now; Phase 2 will load the confirmed values from config.
- Health reports BLOCKED when the market is closed (by design: no entries then).
- Magic-number range 7700000–7700099 is assumed not to clash with other EAs on the terminal; NasdaqDay's magic wasn't inspected (by decision it's not needed). TITAN will only ever touch positions inside its own range.

## Risks
- First compile may surface MQL5 errors; I'll fix them from the compiler output.
- No trading risk in this phase: no order code exists.

## Next: Phase 2 — Risk Guardian
Needs from Omar first: compile output, unit-test script output, the EA's account/spec log lines,
and confirmation of the detected server and login.

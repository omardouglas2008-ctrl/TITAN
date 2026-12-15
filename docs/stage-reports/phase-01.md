# Phase 1 report — Foundation (2026-12-13, corrected 2026-12-15)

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

## Correction 2026-12-15 (independent review)
The original "78 passed" below was **not reproducible from the repository**: `.gitignore` had
`data/`, which also ignored `python/titan/data/`, so `mt5_connector.py` was never committed.
On a clean checkout of `phase-1-foundation`, `test_phase1_foundation.py` fails at import
(`ModuleNotFoundError: No module named 'titan.data'`) and `python -m titan.detect` can't start.
Corrective PR fixes this and the defects below.

### Defects fixed
| # | Defect | Fix |
|---|---|---|
| D1 | `.gitignore` `data/` hid `python/titan/data/`; connector missing from git | Root-anchored `/data/`, `/logs/`, `/backups/`; CI step fails if any `.py` file is ignored |
| D2 | `python/titan/data/mt5_connector.py` missing | Rewritten: read-only allow-list wrapper (trading functions raise `PermissionError`), no login/password parameters, every failure → `MT5Unavailable` |
| D3 | Gold symbol detection only by name | Suffixes (`.r`, `m`, `-ECN`, `+`, …) and `GOLD` aliases, checked against base XAU / profit USD; several candidates → `AmbiguousSymbol` unless an explicit valid choice is given |
| D4 | Spec validation accepted NaN/inf and inconsistent specs | `SymbolSpec.problems()` now checks finiteness, point vs digits, tick size ≥ point, volume_min multiple of step, volume_step ≤ max, non-negative stops/freeze, XAU/USD currencies, and tick value = contract size × tick size when profit currency = account currency |
| D5 | Tick freshness compared MT5 tick time (server clock) with real UTC — would read as hours old/future on a real terminal | Health takes `server_utc_offset_s`; unknown offset = BLOCKED; `titan.detect` estimates the offset and prints both clocks for Omar to confirm |
| D6 | DB migrations not atomic (`executescript` commits first, so `with conn:` didn't wrap it): a failed migration could leave half a schema | Each migration runs inside `BEGIN IMMEDIATE … COMMIT` with the version bump; rollback on error; refuses a DB newer than the code; checks SQLite ≥ 3.35 (needed by `DROP COLUMN`) |
| D7 | Bridge accepted `"seq":"5"`, `5.7`, `true`, `NaN`/`Infinity` TTL (NaN TTL = never stale), empty/None kind; invalid UTF-8 raised instead of "no message"; fixed temp name shared by concurrent writers | Strict types, finite TTL ≤ 3600 s, kind pattern, size limit, `UnicodeDecodeError` → no message, unique temp file, Windows replace retry, temp cleanup |
| D8 | `zoneinfo("Europe/Prague")` fails on Windows without `tzdata` | `tzdata` dependency on Windows; pyproject has a build system so `pip install -e .[dev]` works |
| D9 | No CI | `.github/workflows/python-tests.yml`: pytest on Ubuntu + Windows, Python 3.11 + 3.13, on every push and PR |

## Tests actually run (2026-12-15)
- **Python**, Claude's container (Linux, Python 3.13.18), clean venv, `pip install -e .[dev]`, `python -m pytest` → **173 passed, 0 failed, 0 skipped** (config 22, FTMO time 6, Phase 1 foundation 30, payout 9, reserve 11, MT5 connector 69, storage/bridge review 26). MT5 is simulated with `tests/fake_mt5.py`.
- `python -m titan.detect` on Linux (no MetaTrader5 package): prints the error and BLOCKED, exit code 2 (fail-closed path).
- **MQL5**, Omar's PC, MetaEditor from `C:\Program Files\MetaTrader 5` (MetaQuotes build 6296):
  - `Experts\TITAN\TITAN.mq5`: `Result: 0 errors, 1 warnings` → `TITAN.ex5` (38,400 bytes)
  - `Scripts\TITAN\TITAN_UnitTests.mq5`: `Result: 0 errors, 1 warnings` → `TITAN_UnitTests.ex5` (16,130 bytes)
  - Each `.mqh` checked alone: `result 0 errors, 0 warnings` (7 files)
  - Warning (both files): `warning 68: version '0.10' is incompatible with MQL5 Market, must be xxx.yyy` (cosmetic)
  - Unit-test script on XAUUSD H1 (MetaQuotes-Demo account, 0 positions/orders): **`TITAN unit tests: 27 passed, 0 failed`**
  - Verbatim result lines: `docs/stage-reports/phase-01-mql5-results.md`.
- **Python on Omar's PC** (2026-12-15, Windows, Python 3.13.17 installed with Omar's OK, venv with
  MetaTrader5 5.0.6231, tzdata 2026.6): `python -m pytest` → **173 passed in 1.03s**.
- **`python -m titan.detect`** against the generic MetaTrader 5 terminal (MetaQuotes-Demo, not FTMO),
  market open: exit 0; server `MetaQuotes-Demo`, company MetaQuotes Ltd., HEDGING → MULTI_STRATEGY,
  USD, 1:100; gold symbol `XAUUSD` picked (server also lists `GOLD`, `XAUG`, XAU crosses; the
  XAUUSD name wins over the `GOLD` alias by design); spec digits 2, point/tick 0.01, tick value 1.0,
  contract 100, volume 0.01–100 step 0.01, passes validation. Last tick (server clock) 21:03:54.645
  vs PC UTC 19:03:54.902 → **confirms tick times are in server clock** (D5); estimated offset +2.00 h.
  Health BLOCKED only because server/login aren't confirmed (expected).

### Added 2026-12-15 (after the FTMO-trial check)
| # | Defect / decision | Fix |
|---|---|---|
| D10 | `titan.detect` exited 0 when only the account was read (symbol missing) | exit 2 unless account, spec and tick were all read |
| D11 | Calculation mode and margin currency weren't validated | `SymbolSpec.problems` requires a supported calc mode and margin currency XAU/USD; missing = rejected |
| E1 | `XAUUSD.sim` (USD/USD) on OANDA-Demo-1 | Omar's decision: explicit-name-only exception with gold identity + 100 oz checks (see DECISIONS.md) |

Python suite after these changes: **198 passed** (Linux container) and **198 passed** on Omar's PC (Windows).

**FTMO trial check (OANDA MT5, OANDA-Demo-1, read-only, NasdaqDay untouched):**
`titan.detect --symbol XAUUSD.sim` → `Symbol verdict: ACCEPTED` (basis: explicit name, USD-base
exception, no reasons), exit 2, Health BLOCKED (server/login not confirmed; server offset unknown
because no tick yet: the symbol had just been added to Market Watch, first quote arrived ~6 s later).
Raw spec: calc mode 4 (CFD), base/profit/margin USD, description "Simulated Trading - Rolling Gold",
contract 100, digits 3, point/tick 0.001, tick value 0.1 (= 100 × 0.001), volume 0.01/0.01/10,
trade mode 4. Server clock UTC+2 (earlier run).

## Not tested / unresolved
- **No FTMO MetaTrader 5 is installed on Omar's PC** (found: generic MetaQuotes, OANDA, STARTRADER). Compile and unit tests ran in the generic terminal on a MetaQuotes demo; FTMO server/login/spec detection hasn't happened.
- Python connector verified only against a MetaQuotes demo; FTMO server/login, FTMO's XAUUSD spec and FTMO's server UTC offset (and its DST rule) still need `titan.detect` on the FTMO terminal.
- GitHub Actions: all 4 jobs (Ubuntu/Windows × Python 3.11/3.13) passed on the corrective PR.
- `titan.detect` doesn't wait for the first quote after adding a symbol to Market Watch (fails closed; re-run works).
- FTMO trial server name to be confirmed by Omar (terminal shows OANDA-Demo-1).
- EA not yet attached to a chart; status file, file logs and on-chart health unverified.
- Server UTC offset and the exact gold symbol name are not in config yet (Phase 2 loads confirmed values).

## Known limitations / defects
- In the Strategy Tester, `TimeGMT()` follows simulated server time, so the server→UTC offset must be set via `InpTesterServerUtcOffsetMin`. FTMO server time zone (and whether it follows US or EU DST) is unknown until observed. This must be solved before Phase 2's daily-loss logic is backtested.
- Expected server/login are EA inputs for now; Phase 2 will load the confirmed values from config.
- Health reports BLOCKED when the market is closed (by design: no entries then).
- Magic-number range 7700000–7700099 is assumed not to clash with other EAs on the terminal; NasdaqDay's magic wasn't inspected (by decision it's not needed). TITAN will only ever touch positions inside its own range.

## Risks
- First compile may surface MQL5 errors; I'll fix them from the compiler output.
- No trading risk in this phase: no order code exists.

## Next: Phase 2 — Risk Guardian (not started; waits for Omar's review)
Needs from Omar first: FTMO MT5 installed and logged in (demo/trial), `python -m titan.detect`
run against the FTMO terminal, the EA's account/spec log lines,
and confirmation of the detected server, login, gold symbol and server UTC offset.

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

## Final validation (2026-12-15, after Omar's PR #5 review request)
### Defects found and fixed
| # | Defect | Fix |
|---|---|---|
| D12 | `--symbol XAUUSD.sim` on the command line was enough to accept a USD-base symbol; identity rested on name + description | Needs config `instrument.symbol` + `allow_usd_base_currency` + a pinned `expected_spec` (14 broker fields) that must match exactly on every run; `--inspect-symbol` shows the block for Omar to verify; shipped config: off |
| D13 | Health freshness used the offset *estimated from the same tick* (circular: a stale tick could vouch for itself) | Health uses only `account.server_utc_offset_s` that Omar confirmed; unconfirmed = BLOCKED; detect shows estimate vs confirmed (MATCH/MISMATCH) |
| D14 | "Confirmed" account = any server+login in config; a $10k account could run under the $100k profile; account currency unchecked | Needs `identity_verified_by` + `identity_source`; config refuses half-filled identity; health blocks balance outside 90k–150k for the 100k profile and non-USD accounts |
| D15 | Replay protection only within one process (`last_seq` argument); lost on restart | `BridgeReader` persists state per channel (migration v4 `bridge_state`); sequence reset accepted only with a newer timestamp |
| D16 | Corrupt DB opened silently; no restore path | `quick_check` on open → `DatabaseCorrupt`, file untouched; `restore_latest_backup` (skips corrupt/newer backups, keeps the broken file) |
| D17 | A just-selected symbol has no quote for a few seconds → false failure | `last_tick(wait_s=…)`, detect waits up to 10 s, then fails closed |
| D18 | detect crashed with a traceback on a bad config/DB; exit codes didn't separate BLOCKED from failure | 0 OK / 1 BLOCKED / 2 MT5 / 3 config / 4 DB |
| D19 | Config accepted `live_trading_enabled: true` | Rejected until Phase 11 approval |
| D20 | EA accepted any `XAUUSD*` name; no currency/calc-mode/digits/step/tick-value checks | `TitanSpecProblems` mirrors Python (standard XAU/USD only; EA rejects XAUUSD.sim) |
| D21 | `.gitignore` didn't cover local DBs, MT5 `.ini` (can hold `Password=`), keys | Added; `test_repo_hygiene` scans tracked files for secrets/order code and checks ignore rules (runs in CI) |

### Results
- Python, Claude's container: **244 passed**. GitHub Actions (Ubuntu + Windows × Python 3.11 + 3.13): **8/8 jobs green, 0 skipped**.
- Python, Omar's PC (Windows, Python 3.13.17, plain file copy): **239 passed, 4 skipped** — the 4 are `test_repo_hygiene` (need a git checkout; they run in CI).
- MQL5, Omar's PC: both programs `0 errors, 1 warnings` (warning 68, version format), 7 headers `0 errors, 0 warnings`, **unit tests 34 passed, 0 failed** (`phase-01-mql5-results.md`).
- `titan.detect` on the OANDA terminal: exit 2 (XAUUSD.sim not configured → rejected), identity UNVERIFIED, BLOCKED for 6 reasons incl. account size. `--inspect-symbol XAUUSD.sim`: exit 0, REJECTED (`base currency USD is not XAU`), spec printed for verification. NasdaqDay and both terminals untouched.

### Phase 1 readiness verdict
**Code: ready for Omar's review.** All Phase 1 components are implemented, read-only, tested in
CI, on Windows and in MetaEditor, and fail closed on every unverifiable input.
**Phase 2: NOT ready to start** until Omar (1) confirms with FTMO which account/server is his
(docs/ACCOUNT_VERIFICATION.md), (2) decides which account profile TITAN targets (the shipped
profile is the $100k 2-Step; the trial is $10k), (3) re-verifies the rules for the FTMO entity
that sold the account (FTMO US via OANDA vs ftmo.com), and (4) verifies and pins XAUUSD.sim if
that account uses it.

## Addendum 2026-12-16 — $10k FTMO US Free Trial (Omar's answers of 2026-12-15)
Omar confirmed: `OANDA-Demo-1` (login ending 056) is his FTMO trial; target profile $10k
("the 100k is passed"); sold by FTMO US (ftmo.oanda.com).

| # | Change | Why |
|---|---|---|
| D22 | New profile `config/ftmo_us_free_trial_2step_swing_10k.json` ($10k; FTMO 5%/10% static; internal limits identical to the approved ones) | The $100k profile blocks a $10k balance by design |
| D23 | Rules re-verified on ftmo.oanda.com: Free Trial page, Trading Objectives, XAUUSD.sim card | FTMO US could differ from ftmo.com; it doesn't for 2-Step limits, but the trial halves the target (5%), needs 2 min days, lasts 14 days |
| D24 | Account identity file `config/local/<profile>.account.json`, git-ignored; may hold only identity fields; refused if it names another profile or duplicates identity | Confirm the account without committing the login |
| D25 | XAUUSD.sim pinned in the trial profile (all 14 fields) | Option A's explicit configuration; values from the terminal, contract 100 and 10-lot max cross-checked with FTMO's card |
| D26 | `titan.detect` defaults to the trial profile, auto-loads the identity file, prints which file it used | Omar's target profile |

Results:
- Python, Claude's container: **276 passed**. GitHub Actions on 77bfd03: green (push + pull_request).
- Python, Omar's PC (plain copy): **270 passed, 6 skipped** (the 6 repo-hygiene tests need git; they run in CI).
- `titan.detect` on the OANDA terminal, read-only, 2026-12-16 00:38 UTC (02:38 server):
  - without the identity file: **exit 1, BLOCKED** (identity unconfirmed, offset unconfirmed → tick freshness unverifiable);
  - with the identity file: **exit 0, Health OK** — server/login match, XAUUSD.sim ACCEPTED under the pinned exception, offset +2 h confirmed = estimate (MATCH), balance $9,578.04 inside $9,000–$15,000, live trading false.
  - The identity file was written by a script that first checked the terminal showed `OANDA-Demo-1` and a login ending 056. NasdaqDay and the terminal untouched.

**2026-12-16, Omar confirmed a $10,000 2-Step Free Trial.** Profile marked
`challenge_status: CONFIRMED`; 2-Step objectives re-verified on ftmo.oanda.com (all match, nothing
changed); $100k profile kept separate and untouched. Shared-account policy for NasdaqDay written
as a proposal: `docs/SHARED_ACCOUNT_POLICY.md`.

Phase 1 verdict update: items (1)–(4) of the readiness list are done. **Phase 2 still waits for
Omar** to (a) review PR 5, including the XAUUSD.sim pin and the shared-account policy, and
(b) approve Phase 1. Before any trading is enabled he also chooses how TITAN and NasdaqDay share
(or don't share) the trial (policy §10).

## Addendum 2026-12-16 (b) — Real FTMO Evaluation Mode, Packages 1-3 (approved by Omar)
Omar approved Packages 1, 2 and 3 of the plan and two new entry rules; Packages 4-5 stay
unapproved. Decisions: `docs/DECISIONS.md`; how to run: `docs/REAL_EVALUATION_MODE.md`.

| # | Change | Why |
|---|---|---|
| D27 | `python -m titan.codegen` compiles the profile's 14-field XAUUSD.sim pin (+ SHA-256) into `Generated/InstrumentPin.mqh`; EA `TitanSpecProblems(spec, acct, pin)` returns Python's codes in Python's order; 46 shared spec cases + 23 name cases | Omar: "The MQL5 validation must use the same verified specification and reject any mismatch" |
| D28 | EA health blocks a chart symbol other than the configured one and logs profile, pin hash and ACCEPTED/REJECTED with reasons; `titan.detect` prints the same hash | Prove both sides check the same pin |
| D29 | Connector may read positions, pending orders and deal history (allow-list, still no trading call); strict UTC records with the confirmed offset; ownership = magic AND journal | Exclusivity audit and reports need them |
| D30 | `python -m titan.audit` + `TITAN_AccountAudit.mq5`: EXCLUSIVE only when nothing foreign is open, nothing foreign traded since the removal time and no other EA is on a chart; else NOT_EXCLUSIVE/UNVERIFIED; stored in the DB | "Do not claim the account is exclusive until verified" |
| D31 | `evaluation` block (ACTUAL_FREE_TRIAL, FULL_CHALLENGE_SHADOW), `influences_trading: false` enforced; values pinned to the verified FTMO numbers | 10% can't land on the trial, nor 5% on the shadow |
| D32 | `python -m titan.evaluate`: two separate daily reports (.md/.json), DB migration v5 | Omar: separate reports for actual and shadow |
| D33 | Entry rules (loss streak, no adding to a loser) as fixed functions in Python and MQL5 with 27 shared cases; not wired to orders | Omar's two new rules; wiring is Package 4 |

Results (Claude's container): **482 Python tests pass** on 3.11 and 3.13. GitHub Actions green on
95c4333, 836840c and 0a0db36 (Ubuntu + Windows × 3.11 + 3.13).

Results on Omar's PC (0a0db36, 2026-12-16 ~09:20 UTC, nothing traded, no terminal setting,
chart, EA or position touched, NasdaqDay untouched):
- MQL5, generic MT5 (MetaEditor64 CLI): TITAN.mq5, TITAN_UnitTests.mq5 and TITAN_AccountAudit.mq5
  each **0 errors, 1 warning** (the known cosmetic warning 68, version format).
- MQL5 unit tests (script via a temporary startup .ini, terminal closed itself):
  **"TITAN unit tests: 43 passed, 0 failed"**. Includes: 46 spec-parity cases and 23 gold-name
  cases match Python; compiled pin enabled and complete; XAUUSD.sim matching the pin accepted,
  without or differing from the pin rejected; 16 loss-streak and 11 add-to-loser cases match Python.
- Python, plain copy: **475 passed, 1 failed, 6 skipped**; `titan.codegen --check` exit 0. The
  failure (`test_shared_account_policy_is_recorded_and_not_yet_approved`) was a copy gap:
  `docs/SHARED_ACCOUNT_POLICY.md` hadn't been copied to the PC. The docs folder was synced
  afterwards; the same test passes in CI on Windows. The 6 skips are the git-only hygiene tests.
- Read-only dry run on the OANDA (FTMO US trial) terminal:
  - `titan.detect`: exit 0, Health OK; pin XAUUSD.sim sha256 `fc47a318…428105` (same hash the EA
    compiles in), symbol ACCEPTED under the pinned exception, offset +2 h MATCH, HEDGING.
  - `titan.audit` (no `--since`, no chart report yet): exit 5, **UNVERIFIED** as designed
    (removal_time_missing, chart_report_missing); 0 open positions, 0 pending orders.
  - `titan.evaluate`: exit 0. ACTUAL_FREE_TRIAL and FULL_CHALLENGE_SHADOW both IN_PROGRESS;
    balance = equity $9,578.04, all -$421.96 from 3 NasdaqDay trades (last 2026-12-14 18:00 UTC);
    $500.00 to FTMO's daily floor, $578.04 to the max-loss floor, $78.04 above TITAN's total
    restrict level. Trial start (first deposit) 2026-12-03 05:18 UTC → about 0.8 of 14 days left.
    Exclusivity NOT_EXCLUSIVE because no verified audit exists yet.
  - Reports stay on the PC under `reports/` (git-ignored; they hold the unmasked login).

## Addendum 2026-12-16 (c) — $100k account prepared for verification (Omar)
Omar reviewed Packages 1-3, confirmed the entry-rule readings, and chose a fresh $100,000 FTMO
2-Step Swing account as TITAN's next account (the $10k trial is left to expire). Packages 4-5 are
not authorized. Details: `docs/DECISIONS.md` (2026-12-16 evening), procedure:
`docs/ACCOUNT_VERIFICATION.md` (New $100k account).

| # | Change | Why |
|---|---|---|
| D34 | `$100k` profile: `verification` block (6 items, all PENDING), `expected_leverage` 30, `product` AWAITING_ACCOUNT, no identity, no pin; objectives re-read | Fresh verification of everything on the new terminal; nothing carried over from the trial |
| D35 | Health check `account_verified` (blocks until VERIFIED) and `leverage_matches`; loader refuses VERIFIED with pending items or without pin/leverage | Fail closed until Omar signs off |
| D36 | Codegen refuses an unverified profile | No EA from an unverified account |
| D37 | Read-only `order_calc_margin` (calculation only) + `titan.detect --inspect-symbol` margin, implied gold leverage, stop-out levels; detect lists gold-named symbols | Omar: verify margin requirements from the terminal |

Results: **524 Python tests pass** on 3.11 and 3.13 (42 new in `test_100k_profile.py`).
No MQL5 file changed (generated files unchanged, `codegen --check` exit 0), so no new PC compile
was needed.

## Not tested / unresolved
- **No FTMO MetaTrader 5 is installed on Omar's PC** (found: generic MetaQuotes, OANDA, STARTRADER). Compile and unit tests ran in the generic terminal on a MetaQuotes demo; FTMO server/login/spec detection hasn't happened.
- Python connector verified only against a MetaQuotes demo; FTMO server/login, FTMO's XAUUSD spec and FTMO's server UTC offset (and its DST rule) still need `titan.detect` on the FTMO terminal.
- GitHub Actions: all 4 jobs (Ubuntu/Windows × Python 3.11/3.13) passed on the corrective PR.
- `titan.detect` doesn't wait for the first quote after adding a symbol to Market Watch (fails closed; re-run works).
- ~~FTMO trial server/rules/product~~ resolved 2026-12-16 (see addendum): 2-Step confirmed by Omar.
- ~~The EA has no XAUUSD.sim exception~~ resolved 2026-12-16 (D27): same pinned check as Python.
- `titan.detect` prints the full login and stores it in the local DB (local only, gitignored).
- Server DST rule (GMT+2 +DST per FTMO US) not modelled: the confirmed offset must be updated at DST changes; a stale offset blocks (fails closed).
- EA not yet attached to a chart; status file, file logs and on-chart health unverified.
- Server UTC offset and gold symbol: set for the $10k trial (identity file + profile pin); the EA still takes server/login as inputs.
- NasdaqDay trades the same trial account: its P/L counts toward the same FTMO daily and max loss TITAN guards (balance $9,578.04 on 2026-12-16 = $578 above FTMO's floor, $278 above TITAN's internal stop). Proposed handling: `docs/SHARED_ACCOUNT_POLICY.md` (needs Omar's approval, implemented in Phase 2).
- A Free Trial lasts 14 days and a new trial likely has a new login: health blocks until Omar re-confirms. By its first deposit (2026-12-03 05:18 UTC) the current trial ends about 2026-12-17 05:18 UTC.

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

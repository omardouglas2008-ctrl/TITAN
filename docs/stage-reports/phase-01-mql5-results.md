# Phase 1 — MQL5 compile and unit-test evidence (2026-12-15)

Run on Omar's PC by Claude (Remote Control), MetaEditor64 from `C:\Program Files\MetaTrader 5`
(MetaQuotes build 6296), data folder `%APPDATA%\MetaQuotes\Terminal\D0E8…F075`.
Files compiled = commit of `phase-1-foundation` (MQL5 unchanged by the corrective PR).
MetaEditor's process exit code was 1 for every file; the `Result` lines are authoritative.
Account number, IP address and full paths are left out on purpose.

## Compiler `Result` lines (verbatim)
```
TITAN.mq5(11,11) : warning 68: version '0.10' is incompatible with MQL5 Market, must be xxx.yyy
Result: 0 errors, 1 warnings, 975 ms elapsed, cpu='X64 Regular'          (Experts\TITAN\TITAN.mq5)
TITAN_UnitTests.mq5(8,11) : warning 68: version '0.10' is incompatible with MQL5 Market, must be xxx.yyy
Result: 0 errors, 1 warnings, 652 ms elapsed, cpu='X64 Regular'          (Scripts\TITAN\TITAN_UnitTests.mq5)
 : information: result 0 errors, 0 warnings, 12 ms elapsed   (Include\TITAN\Bridge\StatusWriter.mqh)
 : information: result 0 errors, 0 warnings, 12 ms elapsed   (Include\TITAN\Core\AccountDetect.mqh)
 : information: result 0 errors, 0 warnings, 15 ms elapsed   (Include\TITAN\Core\Health.mqh)
 : information: result 0 errors, 0 warnings, 13 ms elapsed   (Include\TITAN\Core\Logger.mqh)
 : information: result 0 errors, 0 warnings, 12 ms elapsed   (Include\TITAN\Core\PragueTime.mqh)
 : information: result 0 errors, 0 warnings, 12 ms elapsed   (Include\TITAN\Core\SymbolSpec.mqh)
 : information: result 0 errors, 0 warnings, 11 ms elapsed   (Include\TITAN\Core\Version.mqh)
```
Outputs: `TITAN.ex5` 38,400 bytes, `TITAN_UnitTests.ex5` 16,130 bytes (2026-12-15 02:45 local).

## Unit-test script (Experts log, XAUUSD H1, MetaQuotes-Demo, 0 positions / 0 orders)
```
PASS  winter day start
PASS  winter day end
PASS  summer day start
PASS  late UTC evening belongs to next Prague day (winter)
PASS  late UTC evening belongs to next Prague day (summer)
PASS  DST start instant 2026
PASS  DST end instant 2026
PASS  spring-forward day start
PASS  spring-forward day end
PASS  spring-forward day is 23h
PASS  fall-back day is 25h
PASS  offset winter = 3600
PASS  offset summer = 7200
PASS  hedging -> MULTI_STRATEGY
PASS  netting -> SINGLE_OWNER
PASS  exchange -> BLOCKED
PASS  XAUUSD is gold
PASS  XAUUSD.r is gold
PASS  EURUSD is not gold
PASS  US100.cash is not gold
PASS  valid spec has no problems
PASS  zero tick_value_loss is rejected
PASS  disabled symbol is rejected
PASS  own magic
PASS  foreign magic
PASS  json escape
PASS  iso utc
TITAN unit tests: 27 passed, 0 failed
```
The terminal was started once with a startup config that ran only this script and shut down.
OANDA and STARTRADER terminals that were running were not touched. No FTMO terminal is installed.


---

# Re-run after the final-validation changes (2026-12-15, 13:42 local)

MQL5 changed (EA spec checks: base/margin currency, calc mode, digits/point, volume step, tick
value; version string `0.100`; 7 new unit checks). Old TITAN folders on the PC were renamed
`TITAN.bak-20261215-134153` before copying.

```
TITAN.mq5(11,11) : warning 68: version '0.100' is incompatible with MQL5 Market, must be xxx.yyy
Result: 0 errors, 1 warnings, 1110 ms elapsed, cpu='X64 Regular'          (TITAN.ex5 41,864 bytes)
TITAN_UnitTests.mq5(8,11) : warning 68: version '0.100' is incompatible with MQL5 Market, must be xxx.yyy
Result: 0 errors, 1 warnings, 717 ms elapsed, cpu='X64 Regular'           (TITAN_UnitTests.ex5 18,826 bytes)
7 x .mqh: information: result 0 errors, 0 warnings
TITAN unit tests: 34 passed, 0 failed
```
The warning persists with "0.100": MQL5 Market wants a different version format; it has no
effect on compilation or behaviour (TITAN isn't published on the Market). New checks that
passed: USD-base gold (XAUUSD.sim) rejected by the EA, futures calc mode rejected, EUR margin
currency rejected, tick value != contract x tick size rejected, point/digits mismatch rejected,
volume_min not a step multiple rejected, restored spec valid again.

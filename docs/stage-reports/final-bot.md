# Final bot, section 5: what was tested, and where

| Test | Where | Result |
|---|---|---|
| Python suite, including the two rows below | Linux | 690 passed (Windows PC: 682 passed, 8 skipped without git or g++) |
| MQL5 unit-test script | simulated terminal (MQL5 translated to C++) | all passed |
| EA scenarios: starts, stops, restarts, damaged files, news, clock, sizing | simulated terminal | all passed |
| Dashboard page: light, dark, phone width, stop button | Chromium, made-up data | works |
| Compile of the EA and both scripts | MetaTrader 5, Omar's PC, 2026-12-27 | 0 errors, 1 warning each (version format) |
| MQL5 unit-test script | MetaTrader 5, Omar's PC | 65 passed, 0 failed |
| Strategy Tester, 7-18 Dec, $10,000, made-up proposals | MetaTrader 5, Omar's PC | 0 trades sent, no runtime errors; 220 proposals: 30 would have been sent, 190 refused; at most 3 a day; largest worst case $5.63 against a $10 limit |
| Strategy Tester with the FTMO symbol lock left on | MetaTrader 5, Omar's PC | all 110 proposals refused: wrong symbol |
| Dashboard starts, reachable from this PC only | Omar's PC | works |

The simulated terminal checks the EA's logic. It can't show how MetaEditor or a real terminal behaves.

The first MetaTrader runs used commit 10bf297. They showed two problems: old-price messages were logged
at every check, and a second Strategy Tester run blocked itself on the first run's saved state. Both
fixes (commit 769332b) were rechecked in MetaTrader the same day: 0 errors, 65 unit tests passed, and
two tester runs in a row gave the same 44 decisions. The tester clean-up deletes saved state, so it
refuses to run outside the tester; the live-restart scenarios on the simulated terminal cover that.

Not tested in MetaTrader: a live chart, an FTMO account, the real news calendar, and loss stops, KILL
and restart recovery inside the running EA. Those ran on the simulated terminal only. Strategy
Tester runs append to the same decision journal, so clear `TITAN_TESTER\journal` between runs.

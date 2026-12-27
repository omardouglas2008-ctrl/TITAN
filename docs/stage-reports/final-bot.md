# Final bot, section 5: what was tested, and where

| Test | Where | Result |
|---|---|---|
| Python suite, including the two rows below | Linux | 690 passed |
| MQL5 unit-test script | simulated terminal (MQL5 translated to C++) | all passed |
| EA scenarios: starts, stops, restarts, damaged files, news, clock, sizing | simulated terminal | all passed |
| Dashboard page: light, dark, phone width, stop button | Chromium, made-up data | works |
| Compile, unit tests and Strategy Tester in MetaTrader 5 | Omar's PC | pending |

The simulated terminal checks the EA's logic. It can't show how MetaEditor or a real terminal behaves.

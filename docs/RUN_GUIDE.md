# Running TITAN (dry run) and its dashboard

This version can't place trades. Running it shows whether it reads the account correctly.

## 1. The EA
1. Use a MetaTrader 5 terminal that has **no other EA attached**.
2. Compile `mql5/Experts/TITAN/TITAN.mq5` in MetaEditor and attach it to the gold chart.
3. Inputs to fill in only once each fact is verified (docs/ACCOUNT_VERIFICATION.md): server, login,
   server time minus UTC in minutes, commission per lot and side. Until then it stays blocked.
   When the broker's clock changes for summer or winter time the EA blocks until this is updated.
4. Run one copy per PC. A second copy refuses to start.

## 2. The dashboard
In the `python` folder:

```
python -m titan.dashboard
```

It opens a page that only this computer can reach. Closing it does not affect the EA.

## 3. Alerts
| Alert | Reaches you by | Set up |
|---|---|---|
| Loss levels, stops, faults seen by the EA | phone, email | MetaTrader > Tools > Options > Notifications / Email, then the EA inputs |
| EA silent, limits that don't add up | dashboard, email | environment variables `TITAN_SMTP_HOST`, `TITAN_SMTP_PORT` (465), `TITAN_SMTP_USER`, `TITAN_SMTP_PASSWORD`, `TITAN_ALERT_TO` |

Nothing outside the PC notices when the PC itself is off.

## 4. Stopping and resetting
- Stop: the dashboard buttons, the EA inputs, or the terminal variable `TITAN.KILL`.
- A stop survives restarts. To clear it, write a **new** reason of 10 or more characters in the EA
  input "To clear a stop". The daily stop and the two-loss block can't be cleared by hand.
- KILL does not close open trades in this version: TITAN has none, and closing is not built.

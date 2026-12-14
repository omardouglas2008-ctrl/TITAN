"""Phase 1 account-setup check: `python -m titan.detect`.

Run on the PC where MT5 is installed and logged in. It reads (never trades):
server, login, margin mode, XAUUSD contract specification and the latest tick,
evaluates health, stores everything in the database, and prints a report so
Omar can confirm the detected server/login before anything else happens.
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict
from pathlib import Path

from titan.common.config import load_risk_config
from titan.common.health import evaluate_health
from titan.common.logging_setup import setup_logging
from titan.data.mt5_connector import MT5Connector, MT5Unavailable
from titan.storage import db as dbmod

REPO = Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=str(REPO / "config" / "ftmo_2step_swing_100k.json"))
    ap.add_argument("--db", default=str(REPO / "data" / "titan.db"))
    ap.add_argument("--terminal-path", default=None, help="path to terminal64.exe (optional)")
    args = ap.parse_args(argv)

    log = setup_logging(REPO / "logs")
    cfg = load_risk_config(args.config)
    conn = dbmod.connect(args.db)
    mt5 = MT5Connector()
    account = spec = tick = None
    connected = False
    try:
        mt5.connect(args.terminal_path)
        connected = mt5.terminal_connected()
        account = mt5.account()
        symbol = mt5.find_gold_symbol()
        spec = mt5.symbol_spec(symbol)
        tick = mt5.last_tick(symbol)
    except MT5Unavailable as exc:
        log.error("mt5 detection failed", extra={"data": {"error": str(exc)}})
    finally:
        mt5.shutdown()

    report = evaluate_health(cfg=cfg, terminal_connected=connected, account=account, spec=spec,
                             tick=tick, now_ms=int(time.time() * 1000), db_ok=True)
    now = dbmod._now()
    with conn:
        if account is not None:
            conn.execute(
                "INSERT INTO account_snapshots(ts_utc, login, server, company, currency, margin_mode,"
                " leverage, balance, equity) VALUES (?,?,?,?,?,?,?,?,?)",
                (now, account.login, account.server, account.company, account.currency,
                 account.margin_mode.value, account.leverage, account.balance, account.equity))
        if spec is not None and account is not None:
            conn.execute("INSERT INTO symbol_specs(ts_utc, server, symbol, spec_json) VALUES (?,?,?,?)",
                         (now, account.server, spec.name, json.dumps(asdict(spec))))
        conn.execute("INSERT INTO health_checks(ts_utc, state, execution_mode, reasons_json, checks_json)"
                     " VALUES (?,?,?,?,?)", (now, report.state.value, report.execution_mode.value,
                                            json.dumps(report.reasons), json.dumps(report.checks)))

    print("=== TITAN account detection (read-only) ===")
    if account is not None:
        print(f"Server: {account.server}\nLogin: {account.login}\nCompany: {account.company}")
        print(f"Margin mode: {account.margin_mode.value} -> {report.execution_mode.value}")
        print(f"Currency: {account.currency}  Leverage: 1:{account.leverage}")
        print(f"Balance: {account.balance:.2f}  Equity: {account.equity:.2f}")
    if spec is not None:
        print("XAUUSD spec:", json.dumps(asdict(spec), indent=2))
    print(f"Health: {report.state.value}")
    for r in report.reasons:
        print(f"  - {r}")
    print(f"Live trading enabled in config: {cfg.live_trading_enabled}")
    return 0 if account is not None else 2


if __name__ == "__main__":
    raise SystemExit(main())

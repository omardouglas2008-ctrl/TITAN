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
from datetime import datetime, timezone
from pathlib import Path

from titan.common.config import load_risk_config
from titan.common.health import evaluate_health
from titan.common.logging_setup import setup_logging
from titan.data.mt5_connector import MT5Connector, MT5Unavailable, estimate_server_utc_offset_s
from titan.storage import db as dbmod

REPO = Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=str(REPO / "config" / "ftmo_2step_swing_100k.json"))
    ap.add_argument("--db", default=str(REPO / "data" / "titan.db"))
    ap.add_argument("--terminal-path", default=None, help="path to terminal64.exe (optional)")
    ap.add_argument("--symbol", default=None,
                    help="exact gold symbol name if the terminal offers several (e.g. XAUUSD.r)")
    args = ap.parse_args(argv)

    log = setup_logging(REPO / "logs")
    cfg = load_risk_config(args.config)
    conn = dbmod.connect(args.db)
    mt5 = MT5Connector()
    account = spec = tick = offset_s = None
    connected = False
    errors: list[str] = []
    now_ms = int(time.time() * 1000)
    try:
        mt5.connect(args.terminal_path)
        connected = mt5.terminal_connected()
        account = mt5.account()
        symbol = mt5.find_gold_symbol(args.symbol)
        spec = mt5.symbol_spec(symbol)
        mt5.assess_symbol(spec, account.currency)   # logs exact spec + ACCEPTED/REJECTED reasons
        tick = mt5.last_tick(symbol)
        now_ms = int(time.time() * 1000)
        offset_s = estimate_server_utc_offset_s(tick.time_msc, now_ms)
    except MT5Unavailable as exc:
        errors.append(str(exc))
        log.error("mt5 detection failed", extra={"data": {"error": str(exc)}})
    finally:
        mt5.shutdown()

    # The offset is only an estimate from the latest tick; with the market closed it is
    # unreliable, and either way health stays BLOCKED until Omar confirms server/login.
    report = evaluate_health(cfg=cfg, terminal_connected=connected, account=account, spec=spec,
                             tick=tick, now_ms=now_ms, db_ok=True, server_utc_offset_s=offset_s)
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
    for e in errors:
        print(f"ERROR: {e}")
    if account is not None:
        print(f"Server: {account.server}\nLogin: {account.login}\nCompany: {account.company}")
        print(f"Margin mode: {account.margin_mode.value} -> {report.execution_mode.value}")
        print(f"Currency: {account.currency}  Leverage: 1:{account.leverage}")
        print(f"Balance: {account.balance:.2f}  Equity: {account.equity:.2f}")
    if spec is not None:
        print("XAUUSD spec:", json.dumps(asdict(spec), indent=2))
        spec_problems = spec.problems(account.currency if account else None)
        print(f"Symbol verdict: {'REJECTED' if spec_problems else 'ACCEPTED'}"
              + (f" ({'; '.join(spec_problems)})" if spec_problems else ""))
        if spec.usd_base_explicit:
            print(f"NOTE: {spec.name} reports base currency USD instead of XAU; accepted only "
                  "because it was named with --symbol (decision 2026-12-15).")
    if tick is not None:
        print(f"Last tick (server clock): {datetime.fromtimestamp(tick.time_msc / 1000, timezone.utc):%Y-%m-%d %H:%M:%S.%f}")
        print(f"PC clock (UTC):           {datetime.fromtimestamp(now_ms / 1000, timezone.utc):%Y-%m-%d %H:%M:%S.%f}")
        print(f"Bid/Ask: {tick.bid} / {tick.ask}")
    if offset_s is not None:
        print(f"Estimated server UTC offset: {offset_s / 3600:+.2f} h (ESTIMATE - confirm; wrong if market closed)")
    print(f"Health: {report.state.value}")
    for r in report.reasons:
        print(f"  - {r}")
    print(f"Live trading enabled in config: {cfg.live_trading_enabled}")
    return 0 if (account is not None and spec is not None and tick is not None and not errors) else 2


if __name__ == "__main__":
    raise SystemExit(main())

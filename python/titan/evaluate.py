"""Daily evaluation reports: `python -m titan.evaluate`. Read-only (Package 3, approved 2026-12-16).

Reads the FTMO trial from MT5 (account, positions, pending orders, the whole deal history),
records an equity snapshot, and writes two separate reports:

  reports/actual-<Prague date>.md / .json   ACTUAL_FREE_TRIAL (5% target, 2 days, 14-day trial)
  reports/shadow-<Prague date>.md / .json   FULL_CHALLENGE_SHADOW (10% target, 4 days)

Both are also stored in the database. The reports never feed risk, entries, strategy selection
or position sizing. The EA doesn't need to be running: everything comes from broker history.

Exit codes
  0  both reports written      2  MT5 data could not be read
  3  configuration invalid     4  database unavailable
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path

from titan.audit import last_audit, parse_utc
from titan.common.config import ConfigError, default_account_file, load_risk_config
from titan.common.logging_setup import setup_logging
from titan.common.records import EquityPoint
from titan.data.mt5_connector import MT5Connector, MT5Unavailable
from titan.evaluation.objectives import load_objectives
from titan.evaluation.report import build_reports, render_markdown
from titan.storage import db as dbmod

REPO = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO / "config" / "ftmo_us_free_trial_2step_swing_10k.json"
EXIT_OK, EXIT_MT5, EXIT_CONFIG, EXIT_DB = 0, 2, 3, 4
HISTORY_DAYS = 120     # far more than a 14-day trial; the first deposit marks its start


def _jsonable(v):
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def load_snapshots(conn: sqlite3.Connection, server: str, login: int, since: datetime) -> list[EquityPoint]:
    rows = conn.execute("SELECT ts_utc, balance, equity FROM account_snapshots WHERE server=? AND login=?"
                        " AND ts_utc >= ? ORDER BY ts_utc", (server, login, since.isoformat())).fetchall()
    return [EquityPoint(parse_utc(r["ts_utc"]), float(r["balance"]), float(r["equity"])) for r in rows]


def main(argv: list[str] | None = None, now_utc: datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--account-file", default=None, metavar="PATH")
    ap.add_argument("--terminal-path", default=None, help="terminal64.exe of the FTMO account")
    ap.add_argument("--db", default=str(REPO / "data" / "titan.db"))
    ap.add_argument("--out", default=str(REPO / "reports"), help="report folder (git-ignored)")
    ap.add_argument("--start", default=None,
                    help="trial start with UTC offset, if the deal history has no deposit")
    args = ap.parse_args(argv)

    setup_logging(REPO / "logs")
    account_file = args.account_file
    if account_file is None and default_account_file(args.config).is_file():
        account_file = str(default_account_file(args.config))
    try:
        cfg = load_risk_config(args.config, account_file)
        raw = json.loads(Path(args.config).read_text(encoding="utf-8"))
        actual, shadow = load_objectives(raw)
        start = parse_utc(args.start) if args.start else None
    except (ConfigError, OSError, ValueError, KeyError) as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    if cfg.server_utc_offset_s is None:
        print("CONFIG ERROR: the server UTC offset Omar confirmed is needed to place deals on FTMO "
              "days (config/local/<profile>.account.json)", file=sys.stderr)
        return EXIT_CONFIG
    offset = cfg.server_utc_offset_s
    try:
        conn = dbmod.connect(args.db)
    except (dbmod.MigrationError, sqlite3.Error, OSError) as exc:
        print(f"DATABASE ERROR: {exc}", file=sys.stderr)
        return EXIT_DB

    mt5 = MT5Connector()
    contract: dict[str, tuple[float, float]] = {}
    try:
        mt5.connect(args.terminal_path)
        account = mt5.account()
        now = now_utc or datetime.now(timezone.utc)
        positions = mt5.open_positions(offset)
        orders = mt5.pending_orders(offset)
        deals = mt5.deals_between(now - timedelta(days=HISTORY_DAYS), now + timedelta(minutes=1), offset)
        for sym in sorted({p.symbol for p in positions} | {o.symbol for o in orders}):
            cv = mt5.contract_values(sym)
            if cv is not None:
                contract[sym] = cv
    except MT5Unavailable as exc:
        print(f"MT5 ERROR: {exc}", file=sys.stderr)
        return EXIT_MT5
    finally:
        mt5.shutdown()

    identity_ok = (cfg.account_confirmed and account.server == cfg.expected_server
                   and account.login == cfg.expected_login)
    ts = now.isoformat(timespec="milliseconds")
    with conn:
        conn.execute(
            "INSERT INTO account_snapshots(ts_utc, login, server, company, currency, margin_mode,"
            " leverage, balance, equity) VALUES (?,?,?,?,?,?,?,?,?)",
            (ts, account.login, account.server, account.company, account.currency,
             account.margin_mode.value, account.leverage, account.balance, account.equity))
    snaps = load_snapshots(conn, account.server, account.login, now - timedelta(days=HISTORY_DAYS))
    reports = build_reports(cfg=cfg, actual=actual, shadow=shadow, profile=cfg.profile, deals=deals,
                            positions=positions, orders=orders, snapshots=snaps, contract=contract,
                            now_utc=now, identity_verified=identity_ok,
                            last_audit=last_audit(conn, account.server, account.login),
                            start_utc=start)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with conn:
        for key, rep in reports.items():
            data = _jsonable(rep)
            stem = f"{key}-{rep['date_prague']}"
            (out / f"{stem}.md").write_text(render_markdown(rep), encoding="utf-8")
            (out / f"{stem}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
            conn.execute("INSERT INTO evaluation_reports(ts_utc, date_prague, report, server, login,"
                         " status, report_json) VALUES (?,?,?,?,?,?,?)",
                         (ts, rep["date_prague"], rep["report"], account.server, account.login,
                          rep["objectives"]["status"], json.dumps(data)))
            print(f"{rep['report']}: {rep['objectives']['status']} ({rep['objectives']['reason']})"
                  f" -> {out / (stem + '.md')}")
    conn.close()
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

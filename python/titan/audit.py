"""Account exclusivity audit: `python -m titan.audit --since <NasdaqDay removal time>`.

Read-only (Package 2, approved 2026-12-16). Run on the PC after Omar removes NasdaqDay:
  1. In the MT5 terminal of the FTMO trial, run the script TITAN_AccountAudit on any chart.
     It lists every chart and the EA attached to it into
     Common\\Files\\TITAN\\audit\\account_audit.json (charts are invisible to Python).
  2. python -m titan.audit --terminal-path "C:\\Program Files\\OANDA MetaTrader 5\\terminal64.exe"
         --since 2026-12-16T15:00-06:00
     reads positions, pending orders and deals since the removal time, combines them with the
     chart report and writes reports/exclusivity-<UTC time>.md and .json.

It never sends, modifies, closes or cancels anything; foreign positions are only reported.

Exit codes
  0  EXCLUSIVE      1  NOT_EXCLUSIVE      5  UNVERIFIED (treated as not exclusive)
  2  MT5 data could not be read           3  configuration invalid or account identity missing
  4  database unavailable (the verdict is stored there; the daily reports read it back)
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from titan.common.config import ConfigError, default_account_file, load_risk_config
from titan.common.logging_setup import setup_logging
from titan.data.mt5_connector import MT5Connector, MT5Unavailable
from titan.storage import db as dbmod
from titan.exclusivity import (ChartReportError, Finding, Verdict, assess_exclusivity,
                               load_chart_report, render_markdown)

REPO = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO / "config" / "ftmo_us_free_trial_2step_swing_10k.json"
EXIT = {Verdict.EXCLUSIVE: 0, Verdict.NOT_EXCLUSIVE: 1, Verdict.UNVERIFIED: 5}
EXIT_MT5, EXIT_CONFIG, EXIT_DB = 2, 3, 4
INFO_LOOKBACK = timedelta(days=14)     # deals listed for information when no removal time is given


def default_chart_report() -> Path | None:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return Path(appdata) / "MetaQuotes" / "Terminal" / "Common" / "Files" / "TITAN" / "audit" / "account_audit.json"


def parse_utc(text: str) -> datetime:
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError(f"time {text!r} needs a UTC offset, e.g. 2026-12-16T15:00-06:00")
    return t.astimezone(timezone.utc)


def main(argv: list[str] | None = None, now_utc: datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--account-file", default=None, metavar="PATH")
    ap.add_argument("--terminal-path", default=None, help="terminal64.exe of the FTMO account")
    ap.add_argument("--since", default=None,
                    help="when Omar removed NasdaqDay, with UTC offset (e.g. 2026-12-16T15:00-06:00)")
    ap.add_argument("--chart-report", default=None, help="TITAN_AccountAudit output (default: Common Files)")
    ap.add_argument("--out", default=str(REPO / "reports"), help="report folder (git-ignored)")
    ap.add_argument("--db", default=str(REPO / "data" / "titan.db"))
    args = ap.parse_args(argv)

    setup_logging(REPO / "logs")
    account_file = args.account_file
    if account_file is None and default_account_file(args.config).is_file():
        account_file = str(default_account_file(args.config))
    try:
        cfg = load_risk_config(args.config, account_file)
        since = parse_utc(args.since) if args.since else None
    except (ConfigError, OSError, ValueError) as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    if not cfg.account_confirmed or cfg.server_utc_offset_s is None:
        print("CONFIG ERROR: the audit needs Omar's confirmed account identity and server UTC offset "
              "(config/local/<profile>.account.json)", file=sys.stderr)
        return EXIT_CONFIG
    offset = cfg.server_utc_offset_s

    chart_path = Path(args.chart_report) if args.chart_report else default_chart_report()
    chart_report, chart_error = None, None
    try:
        if chart_path is None:
            raise ChartReportError("no chart report path (pass --chart-report)")
        chart_report = load_chart_report(chart_path)
    except ChartReportError as exc:
        chart_error = str(exc)

    mt5 = MT5Connector()
    try:
        mt5.connect(args.terminal_path)
        account = mt5.account()
        now = now_utc or datetime.now(timezone.utc)
        positions = mt5.open_positions(offset)
        orders = mt5.pending_orders(offset)
        deals = mt5.deals_between(since or now - INFO_LOOKBACK, now + timedelta(minutes=1), offset)
    except MT5Unavailable as exc:
        print(f"MT5 ERROR: {exc}", file=sys.stderr)
        return EXIT_MT5
    finally:
        mt5.shutdown()

    res = assess_exclusivity(server=account.server, login=account.login, positions=positions,
                             orders=orders, deals=deals, since_utc=since, chart_report=chart_report,
                             chart_report_error=chart_error, now_utc=now)
    if account.server != cfg.expected_server or account.login != cfg.expected_login:
        res.findings.insert(0, Finding("BLOCK", "account_not_confirmed",
                                       "connected account is not the one Omar confirmed"))
        res.verdict = Verdict.UNVERIFIED
    res.findings.append(Finding(
        "INFO", "other_terminals_invisible",
        "An EA in another terminal or on a VPS logged in to this account can't be seen here; "
        "its trades would show up as foreign deals on the next audit."))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"exclusivity-{now:%Y%m%dT%H%M%SZ}"
    md = render_markdown(res)
    (out / f"{stem}.md").write_text(md, encoding="utf-8")
    (out / f"{stem}.json").write_text(json.dumps(res.to_json(), indent=2), encoding="utf-8")
    print(md)
    print(f"Report: {out / (stem + '.md')}")
    try:
        conn = dbmod.connect(args.db)
        with conn:
            store_audit(conn, res)
        conn.close()
    except (dbmod.MigrationError, dbmod.DatabaseCorrupt, sqlite3.Error, OSError) as exc:
        print(f"DATABASE ERROR: verdict not stored: {exc}", file=sys.stderr)
        return EXIT_DB
    return EXIT[res.verdict]


def store_audit(conn: sqlite3.Connection, res) -> None:
    data = res.to_json()
    conn.execute("INSERT INTO exclusivity_audits(ts_utc, server, login, verdict, since_utc, findings_json)"
                 " VALUES (?,?,?,?,?,?)",
                 (data["checked_utc"], res.server, res.login, res.verdict.value, data["since_utc"],
                  json.dumps(data["findings"])))


def last_audit(conn: sqlite3.Connection, server: str, login: int) -> dict | None:
    """The newest stored verdict for this account: {"ts_utc": datetime, "verdict": str}."""
    row = conn.execute("SELECT ts_utc, verdict FROM exclusivity_audits WHERE server=? AND login=?"
                       " ORDER BY ts_utc DESC, id DESC LIMIT 1", (server, login)).fetchone()
    if row is None:
        return None
    return {"ts_utc": parse_utc(row["ts_utc"]), "verdict": row["verdict"]}


if __name__ == "__main__":
    sys.exit(main())

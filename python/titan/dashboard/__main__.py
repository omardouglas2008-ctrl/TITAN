"""`python -m titan.dashboard`: the monitor plus a local web page that shows what it sees.

  python -m titan.dashboard                 # watches Common\\Files\\TITAN, opens the page
  python -m titan.dashboard --no-browser    # prints the address instead

The page is served to this computer only (127.0.0.1) and its address holds a random key made at
each start. It can ask the EA to stop. It can't start, resume, reset or place anything.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
import webbrowser
from pathlib import Path

from titan.common.logging_setup import setup_logging
from titan.dashboard.server import start_server
from titan.monitor import Monitor, email_sender
from titan.storage import db as dbmod

REPO = Path(__file__).resolve().parents[3]


def default_titan_dir() -> Path | None:
    appdata = os.environ.get("APPDATA")
    return Path(appdata) / "MetaQuotes" / "Terminal" / "Common" / "Files" / "TITAN" if appdata else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="titan.dashboard", description="TITAN monitor and local dashboard")
    ap.add_argument("--titan-dir", type=Path, default=default_titan_dir(), help="folder the EA writes to")
    ap.add_argument("--db", type=Path, default=REPO / "data" / "titan.db")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--interval", type=float, default=2.0, help="seconds between checks")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    if a.titan_dir is None:
        ap.error("--titan-dir is needed: APPDATA is not set on this computer")
    log = setup_logging(REPO / "logs")
    try:
        conn = dbmod.connect(a.db)
    except (dbmod.MigrationError, sqlite3.Error, OSError) as exc:
        print(f"Database unavailable: {exc}", file=sys.stderr)
        return 4
    monitor = Monitor(conn, a.titan_dir, email_sender())
    monitor.poll()
    try:
        server, url = start_server(monitor, a.port)
    except OSError as exc:
        print(f"Port {a.port} is not available ({exc}). Is the dashboard already open?", file=sys.stderr)
        return 2
    print(f"TITAN dashboard: {url}\nThis computer only. Ctrl+C closes it; the EA keeps running.", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    try:
        while True:
            time.sleep(a.interval)
            try:
                monitor.poll()
            except sqlite3.Error as exc:        # keep watching; the page shows its age if this lasts
                log.error("monitor database error: %s", exc)
    except KeyboardInterrupt:
        return 0
    finally:
        server.shutdown()
        conn.close()


if __name__ == "__main__":
    sys.exit(main())

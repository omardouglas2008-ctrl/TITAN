"""SQLite storage for TITAN (WAL mode, versioned migrations, online backups).

Tables cover the Phase 1 needs (events, account/symbol snapshots, health) and
reserve the core research tables so later phases add columns via migrations
instead of ad-hoc schema changes.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

MIGRATIONS: list[str] = [
    # v1 — foundation
    """
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts_utc TEXT NOT NULL,
        source TEXT NOT NULL,          -- 'ea' | 'python'
        level TEXT NOT NULL,
        kind TEXT NOT NULL,
        message TEXT NOT NULL,
        data_json TEXT
    );
    CREATE INDEX ix_events_ts ON events(ts_utc);
    CREATE TABLE account_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts_utc TEXT NOT NULL,
        login INTEGER NOT NULL,
        server TEXT NOT NULL,
        company TEXT NOT NULL,
        currency TEXT NOT NULL,
        margin_mode TEXT NOT NULL,
        leverage INTEGER NOT NULL,
        balance REAL NOT NULL,
        equity REAL NOT NULL
    );
    CREATE TABLE symbol_specs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts_utc TEXT NOT NULL,
        server TEXT NOT NULL,
        symbol TEXT NOT NULL,
        spec_json TEXT NOT NULL
    );
    CREATE TABLE health_checks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts_utc TEXT NOT NULL,
        state TEXT NOT NULL,
        execution_mode TEXT NOT NULL,
        reasons_json TEXT NOT NULL,
        checks_json TEXT NOT NULL
    );
    CREATE TABLE config_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts_utc TEXT NOT NULL,
        sha256 TEXT NOT NULL UNIQUE,
        content_json TEXT NOT NULL,
        approved_by TEXT
    );
    """,
    # v2 — reward/payout tracking (Omar 2026-12-14): gross, share, estimate and actual kept apart
    """
    CREATE TABLE reward_periods (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        account_login INTEGER NOT NULL,
        period_start_utc TEXT NOT NULL,
        period_end_utc TEXT,
        gross_profit_usd REAL,           -- simulated account profit for the period (can be <= 0)
        reward_ratio REAL,               -- 0.80 default, 0.90 if qualified
        estimated_payout_usd REAL,       -- max(gross, 0) * ratio, computed, not received
        actual_payout_usd REAL,          -- what FTMO actually paid (NULL until received)
        fee_reserve_usd REAL,            -- amount set aside from the payout for fees/costs
        status TEXT NOT NULL DEFAULT 'OPEN',  -- OPEN | CLAIMED | PAID | NO_PAYOUT
        notes TEXT
    );
    """,
    # v3 — replacement-challenge reserve ledger (Omar 2026-12-14). Separate from trading capital.
    """
    ALTER TABLE reward_periods DROP COLUMN fee_reserve_usd;
    CREATE TABLE reserve_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts_utc TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('CONTRIBUTION', 'WITHDRAWAL')),
        amount_usd REAL NOT NULL CHECK (amount_usd > 0),
        reward_period_id INTEGER REFERENCES reward_periods(id),
        approved_by TEXT,
        notes TEXT,
        -- contributions must come from a PAID period; withdrawals need an approver
        CHECK ((kind = 'CONTRIBUTION' AND reward_period_id IS NOT NULL)
            OR (kind = 'WITHDRAWAL' AND approved_by IS NOT NULL))
    );
    CREATE TRIGGER reserve_contribution_needs_actual_payout
    BEFORE INSERT ON reserve_ledger
    WHEN NEW.kind = 'CONTRIBUTION' AND NOT EXISTS (
        SELECT 1 FROM reward_periods
        WHERE id = NEW.reward_period_id AND status = 'PAID' AND actual_payout_usd > 0)
    BEGIN
        SELECT RAISE(ABORT, 'reserve contributions require an actually paid payout');
    END;
    """,
    # v4 — bridge replay protection state survives restarts (Phase 1 review 2026-12-15)
    """
    CREATE TABLE bridge_state (
        channel TEXT PRIMARY KEY,
        last_seq INTEGER NOT NULL CHECK (last_seq >= 0),
        last_created_utc TEXT NOT NULL,
        updated_utc TEXT NOT NULL
    );
    """,
    # v5 — Real FTMO Evaluation Mode (Packages 2-3, approved 2026-12-16): exclusivity audits and
    # the two daily reports. Read-only records; nothing here is read by risk or execution code.
    """
    CREATE TABLE exclusivity_audits (
        id INTEGER PRIMARY KEY,
        ts_utc TEXT NOT NULL,
        server TEXT NOT NULL,
        login INTEGER NOT NULL,
        verdict TEXT NOT NULL CHECK (verdict IN ('EXCLUSIVE','NOT_EXCLUSIVE','UNVERIFIED')),
        since_utc TEXT,
        findings_json TEXT NOT NULL
    );
    CREATE INDEX ix_exclusivity_account ON exclusivity_audits(server, login, ts_utc);
    CREATE TABLE evaluation_reports (
        id INTEGER PRIMARY KEY,
        ts_utc TEXT NOT NULL,
        date_prague TEXT NOT NULL,
        report TEXT NOT NULL CHECK (report IN ('ACTUAL_FREE_TRIAL','FULL_CHALLENGE_SHADOW')),
        server TEXT NOT NULL,
        login INTEGER NOT NULL,
        status TEXT NOT NULL,
        report_json TEXT NOT NULL
    );
    CREATE INDEX ix_evaluation_reports ON evaluation_reports(server, login, report, ts_utc);
    """,
    # v6 — monitoring (2026-12-27): alerts seen by the monitor or copied from the EA
    """
    CREATE TABLE alerts (
        id INTEGER PRIMARY KEY,
        opened_utc TEXT NOT NULL,
        closed_utc TEXT,                 -- NULL while the problem is still there
        source TEXT NOT NULL CHECK (source IN ('monitor','ea')),
        key TEXT NOT NULL,
        severity INTEGER NOT NULL,       -- 1 info, 2 warning, 3 serious, 4 critical
        text TEXT NOT NULL
    );
    CREATE UNIQUE INDEX ux_alerts_ea ON alerts(opened_utc, key, severity) WHERE source='ea';
    CREATE UNIQUE INDEX ux_alerts_open ON alerts(key) WHERE source='monitor' AND closed_utc IS NULL;
    CREATE INDEX ix_snapshots_account ON account_snapshots(login, server, ts_utc);
    """,
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect(path: str | Path) -> sqlite3.Connection:
    """Open the database, enable WAL + foreign keys, and apply pending migrations."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10)
    conn.row_factory = sqlite3.Row
    if not integrity_ok(conn):
        conn.close()
        raise DatabaseCorrupt(f"{path} failed the integrity check; restore a backup "
                              "(titan.storage.db.restore_latest_backup) - nothing was changed")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    migrate(conn)
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


MIN_SQLITE = (3, 35, 0)  # ALTER TABLE ... DROP COLUMN (migration v3)


class MigrationError(RuntimeError):
    pass


class DatabaseCorrupt(MigrationError):
    """The file failed SQLite's integrity check. Restore a backup (restore_latest_backup)."""


def integrity_ok(conn: sqlite3.Connection) -> bool:
    try:
        rows = conn.execute("PRAGMA quick_check").fetchall()
    except sqlite3.DatabaseError:
        return False
    return len(rows) == 1 and rows[0][0] == "ok"


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations, each atomically (schema change + version bump together).

    `executescript` commits any open transaction and then runs the script as-is, so a
    surrounding `with conn:` does NOT make it atomic. The explicit BEGIN/COMMIT inside the
    script does; on any error the migration is rolled back and the version is unchanged.
    """
    if sqlite3.sqlite_version_info < MIN_SQLITE:
        raise MigrationError(f"SQLite {sqlite3.sqlite_version} too old; need >= "
                             + ".".join(map(str, MIN_SQLITE)))
    current = schema_version(conn)
    if current > len(MIGRATIONS):
        raise MigrationError(f"database schema v{current} is newer than this code "
                             f"(v{len(MIGRATIONS)}); refusing to use it")
    for version, sql in enumerate(MIGRATIONS[current:], start=current + 1):
        try:
            conn.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;")
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.rollback()
            raise MigrationError(f"migration v{version} failed and was rolled back: {exc}") from exc
    return schema_version(conn)


def log_event(conn: sqlite3.Connection, source: str, level: str, kind: str, message: str,
              data: dict | None = None) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO events(ts_utc, source, level, kind, message, data_json) VALUES (?,?,?,?,?,?)",
            (_now(), source, level, kind, message, json.dumps(data) if data is not None else None),
        )
    return int(cur.lastrowid)


def backup(conn: sqlite3.Connection, backup_dir: str | Path, keep: int = 14) -> Path:
    """Consistent online backup via SQLite's backup API; keeps the newest `keep` files."""
    d = Path(backup_dir)
    d.mkdir(parents=True, exist_ok=True)
    target = d / f"titan-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}.db"
    dst = sqlite3.connect(str(target))
    try:
        conn.backup(dst)
    finally:
        dst.close()
    for old in sorted(d.glob("titan-*.db"))[:-keep]:
        old.unlink()
    return target


def restore_latest_backup(backup_dir: str | Path, target: str | Path) -> Path:
    """Restore the newest backup that passes the integrity check and isn't newer than the code.

    The current target file (if any) is kept, renamed `<name>.broken-<timestamp>`, never deleted.
    Returns the backup that was restored; raises MigrationError if none is usable.
    """
    t = Path(target)
    for cand in sorted(Path(backup_dir).glob("titan-*.db"), reverse=True):
        src = sqlite3.connect(f"file:{cand}?mode=ro", uri=True)
        try:
            if not integrity_ok(src) or schema_version(src) > len(MIGRATIONS):
                continue
            if t.exists():
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
                for suffix in ("", "-wal", "-shm"):
                    f = Path(str(t) + suffix)
                    if f.exists():
                        f.rename(Path(f"{t}.broken-{stamp}{suffix}"))
            t.parent.mkdir(parents=True, exist_ok=True)
            dst = sqlite3.connect(str(t))
            try:
                src.backup(dst)
            finally:
                dst.close()
            return cand
        except sqlite3.DatabaseError:
            continue
        finally:
            src.close()
    raise MigrationError(f"no usable backup in {backup_dir}")

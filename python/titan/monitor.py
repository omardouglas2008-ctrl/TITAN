"""Watches the EA from outside and raises alerts: `python -m titan.dashboard` runs it.

The EA protects the account by itself; this module can't trade and nothing here is needed for the
EA's stops to work. It exists for what the EA can't report: that the EA itself has gone silent, or
that the numbers it reports don't add up. It recomputes the loss limits on its own from the
reported balances instead of trusting the EA's copy.
"""
from __future__ import annotations

import logging
import math
import os
import smtplib
import ssl
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from titan.bridge.messages import BridgeReader, Envelope, atomic_write
from titan.common.account_rules import rule_set

STATUS_FILE = Path("state") / "ea_status.json"
STOP_FILE = Path("requests") / "stop.txt"
SILENT_AFTER_S = 60.0           # the EA writes every 5 seconds
SNAPSHOT_EVERY_S = 60.0
EMAIL_FROM_SEVERITY = 3
STOP_MODES = ("ENTRY_BLOCK", "KILL")

# Plain words for every reason the EA can give (test_monitor.py checks none is missing).
BLOCK_TEXT = {
    "SENDING_NOT_BUILT": "This version has no code that can send an order.",
    "NO_QUALIFIED_STRATEGY": "No strategy has passed testing yet.",
    "HEALTH_BLOCKED": "A health check failed (details below).",
    "CLOCK_NOT_CONFIRMED": "The broker's clock offset has not been confirmed.",
    "ACCOUNT_NOT_RECOGNISED": "The account's size or history doesn't match the profile.",
    "STATE_MISSING": "TITAN's saved risk record is missing.",
    "STATE_CORRUPT": "TITAN's saved risk record is damaged.",
    "STATE_OUTDATED": "TITAN's saved risk record is an older copy.",
    "STATE_UNPROVEN": "TITAN can't prove its saved risk record is the newest.",
    "STATE_NOT_SAVED": "TITAN can't save its risk record to disk.",
    "HALTED_DAY": "Daily loss stop reached. Ends at the next FTMO day.",
    "HALTED_TOTAL": "Total loss stop reached. Only a manual reset ends it.",
    "KILLED": "Emergency stop is on. Only a manual reset ends it.",
    "ENTRY_BLOCK_MANUAL": "New trades were stopped by hand or after a fault.",
    "LOSS_STREAK_LATCH": "Two losing trades in a row. Ends at the next FTMO day.",
    "FOREIGN_EXPOSURE": "Another trade is open on this account.",
    "FOREIGN_ORDERS": "Another pending order is on this account.",
    "CALENDAR_UNAVAILABLE": "The news calendar is missing or incomplete.",
    "CALENDAR_BLOCK": "Too close to a major US news event.",
    "WEEKEND_CLOSED": "The gold market is closed.",
    "WEEKEND_PRE_CLOSE": "Too close to the weekend close.",
    "WEEKEND_POST_REOPEN": "Too soon after the weekend open.",
}


@dataclass(frozen=True)
class Alert:
    key: str
    severity: int               # 1 info, 2 warning, 3 serious, 4 critical
    text: str


@dataclass(frozen=True)
class Floors:
    """Equity levels in account currency, computed here rather than read from the EA."""
    daily_restrict: float
    daily_stop: float
    ftmo_daily: float
    total_restrict: float
    total_stop: float
    ftmo_total: float


def _number(d: Mapping, key: str) -> float:
    v = d.get(key)
    if type(v) not in (int, float) or not math.isfinite(v):
        raise ValueError(f"{key} is not a number")
    return float(v)


def floors(size: float, day_start_balance: float, rule_set_name: str) -> Floors:
    rs = rule_set(rule_set_name)
    pct = size / 100
    return Floors(day_start_balance - rs.daily_restrict_pct * pct,
                  day_start_balance - rs.daily_stop_pct * pct,
                  day_start_balance - rs.daily_loss_pct * pct,
                  size - 5.0 * pct, size - 7.0 * pct, size - rs.max_loss_pct * pct)


def conditions(payload: Mapping) -> list[Alert]:
    """Everything wrong in one status message. An unreadable message is itself an alert."""
    try:
        return _conditions(payload)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        return [Alert("STATUS_UNREADABLE", 3, f"The EA's status message can't be used: {exc}")]


def _conditions(p: Mapping) -> list[Alert]:
    out: list[Alert] = []
    e = p["engine"]
    state, blocks = e["state"], set(filter(None, e["blocks"].split(";")))
    equity = _number(p, "equity")
    if p["trading_enabled"] is not False or p["sending_built"] is not False or e["qualified_strategies"]:
        out.append(Alert("UNEXPECTED_BUILD", 4, "The EA says it can trade. No such version is approved."))
    if p["state"] != "OK":
        out.append(Alert("HEALTH", 2, f"Health check failed: {p['reasons']}"))
    if state in ("HALTED_DAY", "HALTED_TOTAL", "KILLED"):
        out.append(Alert(state, 3 if state == "HALTED_DAY" else 4, BLOCK_TEXT[state]))
    elif state == "RESTRICTED":
        out.append(Alert(state, 2, "Losses reached the first warning level. Only minimum risk is allowed."))
    if e["account"]["problems"]:
        out.append(Alert("ACCOUNT", 3, f"Account not recognised: {e['account']['problems']}"))
    if not e["account"]["rule_set_confirmed"]:
        out.append(Alert("RULE_SET", 2, "FTMO rule set not confirmed. The strictest one is used."))
    out += [Alert(b, 3, BLOCK_TEXT[b]) for b in sorted(blocks) if b.startswith("STATE_")]
    if e["foreign_positions"] or e["foreign_orders"]:
        out.append(Alert("FOREIGN", 3, "Trades or orders that are not TITAN's are on this account."))
    if "CALENDAR_UNAVAILABLE" in blocks:
        out.append(Alert("CALENDAR", 2, BLOCK_TEXT["CALENDAR_UNAVAILABLE"]))

    lim = e["limits"]
    if lim["known"]:
        mine = floors(_number(e["account"], "size"), _number(lim, "day_start_balance"), e["account"]["rule_set"])
        wrong = [k for k, v in vars(mine).items() if abs(_number(lim, k) - v) > 0.02]
        if wrong:
            out.append(Alert("LIMITS_DISAGREE", 4, f"The EA's loss limits don't match my own calculation: {', '.join(wrong)}"))
        if equity <= max(mine.daily_stop, mine.total_stop) and state not in ("HALTED_DAY", "HALTED_TOTAL", "KILLED"):
            out.append(Alert("STOP_NOT_APPLIED", 4, f"Equity {equity:,.2f} is past a loss stop, but the EA has not stopped."))
    return out


def email_sender(env: Mapping[str, str] = os.environ) -> Callable[[Alert], None] | None:
    """SMTP over TLS from TITAN_SMTP_HOST / _PORT / _USER / _PASSWORD and TITAN_ALERT_TO.

    None when not set up. Credentials come only from the environment and are never logged or stored.
    """
    host, to = env.get("TITAN_SMTP_HOST"), env.get("TITAN_ALERT_TO")
    if not host or not to:
        return None
    user, password = env.get("TITAN_SMTP_USER", ""), env.get("TITAN_SMTP_PASSWORD", "")
    port = int(env.get("TITAN_SMTP_PORT", "465"))

    def send(alert: Alert) -> None:
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = f"TITAN alert: {alert.key}", user or to, to
        msg.set_content(alert.text)
        with smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context()) as s:
            if user:
                s.login(user, password)
            s.send_message(msg)
    return send


def request_stop(titan_dir: Path, mode: str, now: datetime) -> None:
    """Asks the EA to stop. There is no request that starts or resets anything."""
    if mode not in STOP_MODES:
        raise ValueError(f"unknown stop mode {mode!r}")
    path = titan_dir / STOP_FILE
    if mode == "ENTRY_BLOCK" and path.exists() and pending_stop(titan_dir) != "ENTRY_BLOCK":
        return                                  # never weaken a KILL the EA hasn't picked up yet
    atomic_write(path, f"TITAN1|{mode}|{now:%Y-%m-%dT%H:%M:%SZ}|dashboard")


def pending_stop(titan_dir: Path) -> str | None:
    """A request the EA has not picked up yet (read the way the EA reads it)."""
    try:
        text = (titan_dir / STOP_FILE).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    except OSError:
        return "KILL"
    return "ENTRY_BLOCK" if text.startswith("TITAN1|ENTRY_BLOCK") else "KILL"


@dataclass
class Monitor:
    conn: object                                # titan.storage.db connection, used by one thread only
    titan_dir: Path
    notify: Callable[[Alert], None] | None = None
    started: datetime | None = None
    last: Envelope | None = None
    snapshot: dict = field(default_factory=dict)    # what the dashboard shows; replaced, never edited
    _last_point: datetime | None = None
    notify_failed: bool = False

    def __post_init__(self) -> None:
        self.log = logging.getLogger("titan.monitor")
        self.reader = BridgeReader(self.conn, "ea_status")

    def poll(self, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        self.started = self.started or now
        env = self.reader.read(self.titan_dir / STATUS_FILE, now)
        if env is not None and env.kind == "ea_status" and env.source == "ea":
            self.last = env
            self._mirror_ea_alerts(env.payload)
            self._equity_point(env.payload, now)
        heard = self.last.created_utc if self.last else self.started
        silent = (now - heard).total_seconds() > SILENT_AFTER_S
        found = conditions(self.last.payload) if self.last else []
        if silent:
            # Old facts stay open but can't be re-judged; the silence is the news.
            found.append(Alert("EA_SILENT", 4, "No news from the EA. MetaTrader may be closed or frozen."))
        self._update_alerts(found, now)
        self._publish(now, silent)

    # --- alerts: one row from the moment a problem appears until it is gone
    def _update_alerts(self, found: list[Alert], now: datetime) -> None:
        open_rows = {r["key"]: r for r in self.conn.execute(
            "SELECT id, key, severity FROM alerts WHERE source='monitor' AND closed_utc IS NULL")}
        ts = now.isoformat(timespec="seconds")
        for a in found:
            row = open_rows.pop(a.key, None)
            if row is not None and a.severity <= row["severity"]:
                continue
            with self.conn:
                if row is not None:
                    self.conn.execute("UPDATE alerts SET closed_utc=? WHERE id=?", (ts, row["id"]))
                self.conn.execute("INSERT INTO alerts(opened_utc, source, key, severity, text) "
                                  "VALUES (?, 'monitor', ?, ?, ?)", (ts, a.key, a.severity, a.text))
            self.log.warning("alert %s severity %d: %s", a.key, a.severity, a.text)
            self._send(a)
        with self.conn:
            for row in open_rows.values():
                self.conn.execute("UPDATE alerts SET closed_utc=? WHERE id=?", (ts, row["id"]))

    def _send(self, a: Alert) -> None:
        if self.notify is None or a.severity < EMAIL_FROM_SEVERITY:
            return
        try:
            self.notify(a)
            self.notify_failed = False
        except Exception as exc:                # a broken mail server must not stop the monitor
            self.notify_failed = True
            self.log.error("alert email failed: %s", type(exc).__name__)

    def _mirror_ea_alerts(self, payload: Mapping) -> None:
        engine = payload.get("engine")
        items = engine.get("alerts") if isinstance(engine, dict) else None
        for a in items if isinstance(items, list) else []:
            try:
                row = (str(a["time_utc"]), str(a["time_utc"]), str(a["key"])[:80], int(a["severity"]),
                       str(a["text"])[:500])
            except (KeyError, TypeError, ValueError):
                continue
            with self.conn:                     # the EA repeats its last 20; the index drops repeats
                self.conn.execute("INSERT OR IGNORE INTO alerts(opened_utc, closed_utc, source, key, "
                                  "severity, text) VALUES (?, ?, 'ea', ?, ?, ?)", row)

    def _equity_point(self, p: Mapping, now: datetime) -> None:
        if self._last_point and (now - self._last_point).total_seconds() < SNAPSHOT_EVERY_S:
            return
        try:
            row = (now.isoformat(timespec="seconds"), int(p["login"]), str(p["server"]), str(p["company"]),
                   "USD", str(p["margin_mode"]), int(p["leverage"]), _number(p, "balance"), _number(p, "equity"))
        except (KeyError, TypeError, ValueError):
            return
        with self.conn:
            self.conn.execute("INSERT INTO account_snapshots(ts_utc, login, server, company, currency, "
                              "margin_mode, leverage, balance, equity) VALUES (?,?,?,?,?,?,?,?,?)", row)
        self._last_point = now

    def _publish(self, now: datetime, silent: bool) -> None:
        p = self.last.payload if self.last else None
        points: list = []
        if p is not None:
            since = (now - timedelta(hours=24)).isoformat(timespec="seconds")
            points = [[r["ts_utc"], r["equity"]] for r in self.conn.execute(
                "SELECT ts_utc, equity FROM account_snapshots WHERE login=? AND server=? AND ts_utc>=? "
                "ORDER BY id", (p.get("login"), p.get("server"), since))]
        alerts = [dict(r) for r in self.conn.execute(
            "SELECT opened_utc, closed_utc, source, key, severity, text FROM alerts "
            "ORDER BY (closed_utc IS NULL) DESC, opened_utc DESC, id DESC LIMIT 50")]
        blocks = []
        if p is not None and isinstance(p.get("engine"), dict):
            codes = filter(None, str(p["engine"].get("blocks", "")).split(";"))
            blocks = [{"code": c, "text": BLOCK_TEXT.get(c, c)} for c in codes]
        self.snapshot = {
            "now": now.isoformat(timespec="seconds"),
            "silent": silent,
            "heard": self.last.created_utc.isoformat(timespec="seconds") if self.last else None,
            "status": p, "blocks": blocks, "alerts": alerts, "equity_24h": points,
            "email": "off" if self.notify is None else "failing" if self.notify_failed else "on",
            "pending_stop": pending_stop(self.titan_dir),
        }

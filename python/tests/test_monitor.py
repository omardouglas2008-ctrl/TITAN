"""Monitor: alert rules, alert life cycle, silence, stop requests."""
import copy
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from titan.monitor import BLOCK_TEXT, STATUS_FILE, Monitor, conditions, email_sender, pending_stop, request_stop
from titan.storage import db as dbmod

MQL5 = Path(__file__).resolve().parents[2] / "mql5" / "Include"
NOW = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
PAYLOAD = {
    "version": "0.2.0-dryrun", "state": "OK", "reasons": "", "trading_enabled": False, "sending_built": False,
    "server": "Demo", "login": 1, "company": "X", "margin_mode": "HEDGING", "leverage": 30,
    "account_trade_mode": "DEMO", "balance": 100_000.0, "equity": 100_000.0,
    "engine": {
        "state": "NORMAL", "blocks": "SENDING_NOT_BUILT;NO_QUALIFIED_STRATEGY;",
        "account": {"size": 100_000.0, "profile_size": 100_000.0, "problems": "", "rule_set": "SWING_3PCT",
                    "rule_set_confirmed": True},
        "limits": {"known": True, "day_start_balance": 100_000.0, "daily_restrict": 98_800.0,
                   "daily_stop": 98_200.0, "ftmo_daily": 97_000.0, "total_restrict": 95_000.0,
                   "total_stop": 93_000.0, "ftmo_total": 90_000.0},
        "foreign_positions": 0, "foreign_orders": 0, "qualified_strategies": 0, "alerts": []}}


def changed(**paths):
    p = copy.deepcopy(PAYLOAD)
    for path, v in paths.items():
        *parents, leaf = path.split("__")
        d = p
        for k in parents:
            d = d[k]
        d[leaf] = v
    return p


def keys(p):
    return {a.key for a in conditions(p)}


def test_a_healthy_dry_run_raises_nothing():
    assert conditions(PAYLOAD) == []


@pytest.mark.parametrize("change, key", [
    ({"trading_enabled": True}, "UNEXPECTED_BUILD"),
    ({"sending_built": True}, "UNEXPECTED_BUILD"),
    ({"engine__qualified_strategies": 1}, "UNEXPECTED_BUILD"),
    ({"state": "BLOCKED", "reasons": "x;"}, "HEALTH"),
    ({"engine__state": "RESTRICTED"}, "RESTRICTED"),
    ({"engine__state": "KILLED"}, "KILLED"),
    ({"engine__account__problems": "NO_HISTORY;"}, "ACCOUNT"),
    ({"engine__account__rule_set_confirmed": False}, "RULE_SET"),
    ({"engine__blocks": "STATE_MISSING;"}, "STATE_MISSING"),
    ({"engine__blocks": "CALENDAR_UNAVAILABLE;"}, "CALENDAR"),
    ({"engine__foreign_orders": 1}, "FOREIGN"),
    ({"engine__limits__daily_stop": 97_000.0}, "LIMITS_DISAGREE"),       # the EA using a looser stop
    ({"equity": 98_200.0}, "STOP_NOT_APPLIED"),
    ({"equity": "98200"}, "STATUS_UNREADABLE"),
    ({"equity": float("nan")}, "STATUS_UNREADABLE"),
    ({"engine": None}, "STATUS_UNREADABLE"),
])
def test_each_problem_raises_its_alert(change, key):
    assert key in keys(changed(**change))


def test_stop_applied_by_the_ea_is_not_reported_as_missing():
    assert keys(changed(equity=98_000.0, engine__state="HALTED_DAY")) == {"HALTED_DAY"}


def test_every_block_the_ea_can_report_has_plain_words():
    engine = (MQL5 / "TITAN/Risk/Engine.mqh").read_text("utf-8")
    body = engine[engine.index("string            Blocks("):engine.index("bool              Decide(")]
    codes = set(re.findall(r'"([A-Z_]{4,});"', body))
    codes |= set(re.findall(r'"(STATE_[A-Z]+)"', (MQL5 / "TITAN/Risk/StateStore.mqh").read_text("utf-8")))
    codes |= set(re.findall(r'return "(WEEKEND_[A-Z_]+)"', (MQL5 / "TITAN_Research/TimeRules.mqh").read_text("utf-8")))
    codes |= {"HALTED_DAY", "HALTED_TOTAL", "KILLED"}
    assert len(codes) > 15 and codes - BLOCK_TEXT.keys() == set()


class Rig:
    def __init__(self, tmp_path):
        self.dir, self.sent, self.seq = tmp_path / "TITAN", [], 0
        self.conn = dbmod.connect(tmp_path / "t.db")
        self.m = Monitor(self.conn, self.dir, self.sent.append)

    def poll(self, t, payload=None):
        if payload is not None:
            self.seq += 1
            f = self.dir / STATUS_FILE
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"schema_version": 1, "kind": "ea_status", "source": "ea", "seq": self.seq,
                                     "created_utc": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "ttl_s": 30,
                                     "payload": payload}), "utf-8")
        self.m.poll(t)

    def open(self):
        return [r["key"] for r in self.conn.execute("SELECT key FROM alerts WHERE closed_utc IS NULL")]


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    r.conn.close()


def test_silence_is_reported_once_and_clears(rig):
    rig.poll(NOW, PAYLOAD)
    rig.poll(NOW + timedelta(seconds=59))
    assert rig.open() == []
    for s in (61, 63, 300):
        rig.poll(NOW + timedelta(seconds=s))
    assert rig.open() == ["EA_SILENT"] and [a.key for a in rig.sent] == ["EA_SILENT"]
    assert rig.m.snapshot["silent"]
    rig.poll(NOW + timedelta(seconds=310), PAYLOAD)
    assert rig.open() == [] and not rig.m.snapshot["silent"]


def test_never_heard_is_also_silence(rig):
    rig.poll(NOW)
    assert rig.open() == []
    rig.poll(NOW + timedelta(seconds=61))
    assert rig.open() == ["EA_SILENT"]


def test_an_open_problem_is_sent_once_and_survives_a_monitor_restart(rig):
    bad = changed(engine__state="HALTED_DAY")
    rig.poll(NOW, bad)
    rig.m = Monitor(rig.conn, rig.dir, rig.sent.append)
    rig.poll(NOW + timedelta(seconds=5), bad)
    assert [a.key for a in rig.sent] == ["HALTED_DAY"] and rig.open() == ["HALTED_DAY"]


def test_mail_failure_does_not_stop_the_monitor(rig):
    def broken(alert):
        raise OSError("no network")
    rig.m.notify = broken
    rig.poll(NOW, changed(engine__state="KILLED"))
    assert rig.open() == ["KILLED"] and rig.m.snapshot["email"] == "failing"


def test_warnings_are_listed_but_not_mailed(rig):
    rig.poll(NOW, changed(engine__state="RESTRICTED"))
    assert rig.open() == ["RESTRICTED"] and rig.sent == []


def test_ea_alerts_are_copied_once_and_bad_ones_skipped(rig):
    a = {"time_utc": "2026-12-28T09:59:00Z", "key": "STOP/control", "severity": 4, "text": "KILL by EA input"}
    p = changed(engine__alerts=[a, {"key": "no time"}, "junk"])
    rig.poll(NOW, p)
    rig.poll(NOW + timedelta(seconds=5), p)
    assert [r["text"] for r in rig.conn.execute("SELECT text FROM alerts")] == ["KILL by EA input"]


def test_unreadable_message_does_not_crash(rig):
    for i, p in enumerate(({}, {"engine": 5}, {"engine": {"alerts": 3}})):
        rig.poll(NOW + timedelta(seconds=i), p)
        assert rig.open() == ["STATUS_UNREADABLE"]


def test_stop_requests_only_ever_get_stronger(tmp_path):
    request_stop(tmp_path, "ENTRY_BLOCK", NOW)
    assert pending_stop(tmp_path) == "ENTRY_BLOCK"
    request_stop(tmp_path, "KILL", NOW)
    request_stop(tmp_path, "ENTRY_BLOCK", NOW)
    assert pending_stop(tmp_path) == "KILL"
    for mode in ("RESET", "START", ""):
        with pytest.raises(ValueError):
            request_stop(tmp_path, mode, NOW)


def test_email_needs_a_host_and_an_address():
    assert email_sender({}) is None and email_sender({"TITAN_SMTP_HOST": "x"}) is None
    assert callable(email_sender({"TITAN_SMTP_HOST": "x", "TITAN_ALERT_TO": "a@example.com"}))

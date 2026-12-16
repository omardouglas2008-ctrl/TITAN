import copy
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from titan.bridge.messages import Envelope, atomic_write, parse_envelope, read_message, BridgeError
from titan.common.config import load_risk_config, parse_risk_config
from titan.common.health import evaluate_health
from titan.common.logging_setup import JsonFormatter, redact
from titan.common.models import ExecutionMode, HealthState, MarginMode
from titan.data.mt5_connector import MT5Connector, MT5Unavailable
from titan.storage import db as dbmod
from fake_mt5 import FakeMT5

CFG_PATH = Path(__file__).resolve().parents[2] / "config" / "ftmo_2step_swing_100k.json"
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
NOW_MS = 1_765_620_030_000


def confirmed_cfg(server="FTMO-Demo", login=123456):
    raw = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    raw.pop("verification")  # generic health mechanics; the new-account sign-off gate is tested in test_100k_profile.py
    raw["account"]["expected_server"], raw["account"]["expected_login"] = server, login
    raw["account"]["identity_verified_by"], raw["account"]["identity_source"] = "test", "test fixture"
    return parse_risk_config(raw)


def snapshot(fake):
    c = MT5Connector(fake)
    c.connect()
    sym = c.find_gold_symbol()
    return c, c.account(), c.symbol_spec(sym), c.last_tick(sym)


# ---------- MT5 connector ----------

def test_connector_reads_account_and_spec_without_trading():
    fake = FakeMT5()
    c, acc, spec, tick = snapshot(fake)
    assert acc.margin_mode is MarginMode.HEDGING and acc.server == "FTMO-Demo"
    assert spec.name == "XAUUSD" and spec.problems() == []
    assert tick.ask > tick.bid
    assert fake.order_send_calls == 0


def test_connector_init_failure_raises():
    with pytest.raises(MT5Unavailable):
        MT5Connector(FakeMT5(init_ok=False)).connect()


def test_gold_symbol_with_suffix_is_found_and_ambiguity_refused():
    assert MT5Connector(FakeMT5(symbols=("XAUUSD.r",))).find_gold_symbol() == "XAUUSD.r"
    with pytest.raises(MT5Unavailable):
        MT5Connector(FakeMT5(symbols=("XAUUSD.a", "XAUUSD.b"))).find_gold_symbol()
    with pytest.raises(MT5Unavailable):
        MT5Connector(FakeMT5(symbols=())).find_gold_symbol()


@pytest.mark.parametrize("mode,expected", [
    (2, ExecutionMode.MULTI_STRATEGY), (0, ExecutionMode.SINGLE_OWNER),
    (1, ExecutionMode.BLOCKED), (99, ExecutionMode.BLOCKED)])
def test_account_mode_maps_to_execution_mode(mode, expected):
    _, acc, spec, tick = snapshot(FakeMT5(margin_mode=mode))
    rep = evaluate_health(cfg=confirmed_cfg(), terminal_connected=True, account=acc, spec=spec,
                          tick=tick, now_ms=NOW_MS, db_ok=True, server_utc_offset_s=0)
    assert rep.execution_mode is expected
    assert (rep.state is HealthState.OK) == (expected is not ExecutionMode.BLOCKED)


# ---------- health ----------

def test_health_ok_when_everything_confirmed():
    _, acc, spec, tick = snapshot(FakeMT5())
    rep = evaluate_health(cfg=confirmed_cfg(), terminal_connected=True, account=acc, spec=spec,
                          tick=tick, now_ms=NOW_MS, db_ok=True, server_utc_offset_s=0)
    assert rep.state is HealthState.OK, rep.reasons


def test_health_blocks_until_server_confirmed():
    _, acc, spec, tick = snapshot(FakeMT5())
    rep = evaluate_health(cfg=load_risk_config(CFG_PATH), terminal_connected=True, account=acc,
                          spec=spec, tick=tick, now_ms=NOW_MS, db_ok=True, server_utc_offset_s=0)
    assert rep.state is HealthState.BLOCKED
    assert rep.checks["server_confirmed"] is False


def test_health_blocks_on_wrong_server():
    _, acc, spec, tick = snapshot(FakeMT5(server="OtherBroker-Live"))
    rep = evaluate_health(cfg=confirmed_cfg(), terminal_connected=True, account=acc, spec=spec,
                          tick=tick, now_ms=NOW_MS, db_ok=True, server_utc_offset_s=0)
    assert rep.state is HealthState.BLOCKED and rep.checks["server_matches"] is False


@pytest.mark.parametrize("kwargs,check", [
    ({"terminal_connected": False}, "terminal_connected"),
    ({"account": None}, "account_info"),
    ({"spec": None}, "symbol_spec"),
    ({"tick": None}, "tick_fresh"),
    ({"now_ms": NOW_MS + 120_000}, "tick_fresh"),
    ({"db_ok": False}, "database"),
])
def test_health_fails_closed(kwargs, check):
    _, acc, spec, tick = snapshot(FakeMT5())
    base = dict(cfg=confirmed_cfg(), terminal_connected=True, account=acc, spec=spec, tick=tick,
                now_ms=NOW_MS, db_ok=True, server_utc_offset_s=0)
    base.update(kwargs)
    rep = evaluate_health(**base)
    assert rep.state is HealthState.BLOCKED and rep.checks[check] is False


def test_invalid_symbol_spec_blocks():
    _, acc, spec, tick = snapshot(FakeMT5(trade_mode=0))
    rep = evaluate_health(cfg=confirmed_cfg(), terminal_connected=True, account=acc, spec=spec,
                          tick=tick, now_ms=NOW_MS, db_ok=True, server_utc_offset_s=0)
    assert rep.state is HealthState.BLOCKED and "trading disabled" in " ".join(rep.reasons)


# ---------- database ----------

def test_db_migrates_wal_and_backup(tmp_path):
    conn = dbmod.connect(tmp_path / "t.db")
    assert dbmod.schema_version(conn) == len(dbmod.MIGRATIONS)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    dbmod.log_event(conn, "python", "INFO", "test", "hello", {"a": 1})
    assert dbmod.migrate(conn) == len(dbmod.MIGRATIONS)  # idempotent
    b = dbmod.backup(conn, tmp_path / "bk", keep=2)
    for _ in range(3):
        dbmod.backup(conn, tmp_path / "bk", keep=2)
    assert len(list((tmp_path / "bk").glob("*.db"))) == 2
    row = sqlite3.connect(str(sorted((tmp_path / "bk").glob("*.db"))[-1])).execute(
        "SELECT message FROM events").fetchone()
    assert row[0] == "hello"


# ---------- logging ----------

def test_secrets_are_redacted():
    assert "sk-ant-abc" not in redact("key sk-ant-abcdefghijklmnop end")
    assert "hunter2" not in redact('{"password": "hunter2"}')
    assert "xyz123" not in redact("api_key=xyz123")
    rec = logging.LogRecord("titan", logging.INFO, __file__, 1, "using sk-ant-AAAAAAAAAAAA", None, None)
    line = json.loads(JsonFormatter().format(rec))
    assert "AAAAAAAAAAAA" not in line["msg"]


# ---------- bridge ----------

def make_env(seq=1, created=NOW, ttl=90, **over):
    env = Envelope(1, "heartbeat", "ea", seq, created, ttl, {"ok": True})
    raw = json.loads(env.to_json())
    raw.update(over)
    return json.dumps(raw)


def test_bridge_roundtrip(tmp_path):
    p = tmp_path / "TITAN" / "hb.json"
    atomic_write(p, make_env())
    env = read_message(p, NOW + timedelta(seconds=5))
    assert env is not None and env.seq == 1 and env.payload == {"ok": True}
    assert not list(p.parent.glob("*.tmp"))


@pytest.mark.parametrize("text,now,last_seq", [
    ("not json", NOW, None),
    (make_env(schema_version=2), NOW, None),
    (make_env(source="claude"), NOW, None),
    (make_env(payload=[1]), NOW, None),
    (make_env(ttl_s=0), NOW, None),
    (make_env(), NOW + timedelta(seconds=91), None),         # stale
    (make_env(), NOW - timedelta(seconds=30), None),         # from the future
    (make_env(seq=5), NOW, 5),                               # replay
])
def test_bridge_rejects_bad_messages(text, now, last_seq):
    with pytest.raises(BridgeError):
        parse_envelope(text, now, last_seq)


def test_bridge_missing_file_is_none(tmp_path):
    assert read_message(tmp_path / "nope.json", NOW) is None


def test_bridge_accepts_utf8_bom(tmp_path):
    p = tmp_path / "bom.json"
    p.write_bytes("﻿".encode() + make_env().encode())
    assert read_message(p, NOW) is not None

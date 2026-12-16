"""Review fixes: atomic migrations, schema-version guard, strict bridge validation."""
import json
import sqlite3
from datetime import datetime, timezone

import pytest

from titan.bridge.messages import BridgeError, Envelope, atomic_write, parse_envelope, read_message
from titan.storage import db as dbmod

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def env(**over):
    raw = json.loads(Envelope(1, "ea_status", "ea", 1, NOW, 90, {"ok": True}).to_json())
    raw.update(over)
    return json.dumps(raw)


# ---------- migrations ----------

def test_failed_migration_rolls_back_and_keeps_version(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    dbmod.connect(path).close()
    bad = "CREATE TABLE half_done (id INTEGER); CREATE TABLE events (id INTEGER);"  # 2nd fails
    monkeypatch.setattr(dbmod, "MIGRATIONS", dbmod.MIGRATIONS + [bad])
    with pytest.raises(dbmod.MigrationError):
        dbmod.connect(path)
    c = sqlite3.connect(str(path))
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(dbmod.MIGRATIONS) - 1
    assert c.execute("SELECT name FROM sqlite_master WHERE name='half_done'").fetchone() is None


def test_newer_database_refused(tmp_path):
    path = tmp_path / "t.db"
    c = sqlite3.connect(str(path))
    c.execute(f"PRAGMA user_version = {len(dbmod.MIGRATIONS) + 1}")
    c.close()
    with pytest.raises(dbmod.MigrationError, match="newer"):
        dbmod.connect(path)


def test_fresh_db_has_final_schema(tmp_path):
    c = dbmod.connect(tmp_path / "t.db")
    cols = {r[1] for r in c.execute("PRAGMA table_info(reward_periods)")}
    assert "fee_reserve_usd" not in cols and "actual_payout_usd" in cols
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_v1_database_upgrades_in_place(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    full = list(dbmod.MIGRATIONS)
    monkeypatch.setattr(dbmod, "MIGRATIONS", full[:1])
    dbmod.log_event(dbmod.connect(path), "python", "INFO", "k", "kept")
    monkeypatch.setattr(dbmod, "MIGRATIONS", full)
    c = dbmod.connect(path)
    assert dbmod.schema_version(c) == len(full)
    assert c.execute("SELECT message FROM events").fetchone()[0] == "kept"


# ---------- bridge strictness ----------

@pytest.mark.parametrize("over", [
    {"seq": "5"}, {"seq": 5.7}, {"seq": True}, {"seq": -1},
    {"schema_version": True}, {"schema_version": "1"},
    {"kind": None}, {"kind": ""}, {"kind": "Bad Kind"},
    {"source": 1}, {"ttl_s": "90"}, {"ttl_s": 10_000}, {"ttl_s": True},
    {"created_utc": "2026-12-13 12:00:00"}, {"created_utc": 0},
])
def test_bridge_rejects_wrong_types(over):
    with pytest.raises(BridgeError):
        parse_envelope(env(**over), NOW)


@pytest.mark.parametrize("const", ["NaN", "Infinity", "-Infinity"])
def test_bridge_rejects_non_finite_ttl(const):
    text = env().replace('"ttl_s": 90', f'"ttl_s": {const}')
    assert const in text
    with pytest.raises(BridgeError):
        parse_envelope(text, NOW)


def test_bridge_rejects_missing_field():
    raw = json.loads(env())
    del raw["payload"]
    with pytest.raises(BridgeError, match="missing"):
        parse_envelope(json.dumps(raw), NOW)


def test_bridge_invalid_utf8_is_no_message(tmp_path):
    p = tmp_path / "bad.json"
    p.write_bytes(b"\xff\xfe\x00garbage")
    assert read_message(p, NOW) is None


def test_bridge_oversize_rejected():
    with pytest.raises(BridgeError, match="too large"):
        parse_envelope(env(payload={"x": "a" * 1_000_001}), NOW)


def test_atomic_write_leaves_no_temp_files(tmp_path):
    p = tmp_path / "s" / "m.json"
    for i in range(5):
        atomic_write(p, env(seq=i))
    assert [f.name for f in p.parent.iterdir()] == ["m.json"]
    assert read_message(p, NOW).seq == 4


# ---------- replay protection across restarts (BridgeReader + bridge_state) ----------

from datetime import timedelta  # noqa: E402

from titan.bridge.messages import BridgeReader  # noqa: E402


def _write(p, seq, created):
    atomic_write(p, json.dumps({**json.loads(env()), "seq": seq,
                                "created_utc": created.strftime("%Y-%m-%dT%H:%M:%SZ")}))


def test_reader_accepts_new_rejects_replay_and_survives_restart(tmp_path):
    db = tmp_path / "t.db"
    p = tmp_path / "m.json"
    r = BridgeReader(dbmod.connect(db), "ea_status")
    _write(p, 1, NOW)
    assert r.read(p, NOW).seq == 1
    assert r.read(p, NOW + timedelta(seconds=1)) is None          # same message again
    _write(p, 2, NOW + timedelta(seconds=10))
    assert r.read(p, NOW + timedelta(seconds=11)).seq == 2
    r2 = BridgeReader(dbmod.connect(db), "ea_status")              # Python restarted
    _write(p, 2, NOW + timedelta(seconds=10))
    assert r2.read(p, NOW + timedelta(seconds=12)) is None         # replay after restart
    _write(p, 1, NOW)
    assert r2.read(p, NOW + timedelta(seconds=12)) is None         # older replay


def test_reader_sequence_reset_needs_newer_timestamp(tmp_path, caplog):
    p = tmp_path / "m.json"
    r = BridgeReader(dbmod.connect(tmp_path / "t.db"), "ea_status")
    _write(p, 50, NOW)
    assert r.read(p, NOW) is not None
    _write(p, 1, NOW)                                              # lower seq, same time: replay
    assert r.read(p, NOW + timedelta(seconds=1)) is None
    _write(p, 1, NOW + timedelta(seconds=30))                      # EA counter lost, fresh msg
    with caplog.at_level("WARNING", logger="titan.bridge"):
        assert r.read(p, NOW + timedelta(seconds=31)).seq == 1
    assert any("sequence reset" in rec.getMessage() for rec in caplog.records)


def test_reader_rejects_higher_seq_with_older_timestamp(tmp_path):
    p = tmp_path / "m.json"
    r = BridgeReader(dbmod.connect(tmp_path / "t.db"), "ea_status")
    _write(p, 5, NOW + timedelta(seconds=20))
    assert r.read(p, NOW + timedelta(seconds=20)) is not None
    _write(p, 6, NOW + timedelta(seconds=10))
    assert r.read(p, NOW + timedelta(seconds=21)) is None


def test_channels_are_independent(tmp_path):
    conn = dbmod.connect(tmp_path / "t.db")
    p = tmp_path / "m.json"
    _write(p, 3, NOW)
    assert BridgeReader(conn, "a").read(p, NOW) is not None
    assert BridgeReader(conn, "b").read(p, NOW) is not None


# ---------- integrity check and recovery ----------

def test_corrupt_database_refused_untouched(tmp_path):
    p = tmp_path / "t.db"
    p.write_bytes(b"garbage" * 1000)
    before = p.read_bytes()
    with pytest.raises(dbmod.DatabaseCorrupt):
        dbmod.connect(p)
    assert p.read_bytes() == before


def test_restore_latest_good_backup_keeps_broken_file(tmp_path):
    db, bk = tmp_path / "t.db", tmp_path / "bk"
    c = dbmod.connect(db)
    dbmod.log_event(c, "python", "INFO", "k", "first")
    good = dbmod.backup(c, bk)
    c.close()
    (bk / "titan-99999999T999999999999.db").write_bytes(b"corrupt newest backup" * 50)
    db.write_bytes(b"garbage" * 1000)
    assert dbmod.restore_latest_backup(bk, db) == good              # skips the corrupt newer one
    c2 = dbmod.connect(db)
    assert c2.execute("SELECT message FROM events").fetchone()[0] == "first"
    assert list(tmp_path.glob("t.db.broken-*"))


def test_restore_without_usable_backup_fails(tmp_path):
    (tmp_path / "bk").mkdir()
    with pytest.raises(dbmod.MigrationError, match="no usable backup"):
        dbmod.restore_latest_backup(tmp_path / "bk", tmp_path / "t.db")


def test_all_modules_import():
    import importlib
    import pkgutil
    import titan
    names = [m.name for m in pkgutil.walk_packages(titan.__path__, "titan.")]
    for n in names:
        importlib.import_module(n)
    assert "titan.data.mt5_connector" in names and "titan.detect" in names

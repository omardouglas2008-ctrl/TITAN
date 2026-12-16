"""Package 3 (approved 2026-12-16): ACTUAL_FREE_TRIAL and FULL_CHALLENGE_SHADOW, two reports.

Test IDs follow the approved plan (A = actual trial, S = shadow, I = isolation from trading,
R = reports, X = exclusivity status in the reports).
"""
from __future__ import annotations

import ast
import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from fake_mt5 import FakeMT5, deal, order, position
from test_trial_profile import write_pair
from titan import evaluate as evaluate_cli
from titan.common.config import ConfigError, load_risk_config, parse_risk_config
from titan.common.records import (TITAN_MAGIC_MIN, Deal, EquityPoint, OpenPosition, PendingOrder,
                                  server_ms_to_utc)
from titan.evaluation.evaluator import Status, evaluate
from titan.evaluation.metrics import closed_trades, exclusivity_status, max_drawdown, open_risk, summarize
from titan.evaluation.objectives import load_objectives
from titan.evaluation.report import ACTUAL, SHADOW, build_reports, render_markdown
from titan.storage import db as dbmod

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "config" / "ftmo_us_free_trial_2step_swing_10k.json"
RAW = json.loads(PROFILE.read_text(encoding="utf-8"))
ACT, SHD = load_objectives(RAW)
CFG = load_risk_config(PROFILE)
TM = TITAN_MAGIC_MIN + 1          # a TITAN strategy magic
# Winter: the FTMO (Prague) day starts at 23:00 UTC the evening before.
START = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)      # Monday, Prague date 2026-12-14


def day(n: int, hour: int = 10, minute: int = 0) -> datetime:
    """UTC time on the n-th FTMO day of the trial (n=1 is the start day)."""
    return START.replace(hour=hour, minute=minute) + timedelta(days=n - 1)


_seq = iter(range(1000, 100000))


def D(t, kind="TRADE", entry="IN", pid=None, magic=TM, profit=0.0, commission=0.0, swap=0.0,
      volume=0.1, symbol="XAUUSD.sim") -> Deal:
    n = next(_seq)
    return Deal(ticket=n, order=n, time_utc=t, kind=kind,
                type_code=0 if kind == "TRADE" else 2, entry=entry if kind == "TRADE" else None,
                position_id=pid or n, magic=magic, symbol=symbol, volume=volume, price=2650.0,
                profit=profit, commission=commission, swap=swap, fee=0.0)


def deposit(t=START, amount=10_000.0) -> Deal:
    return D(t, kind="BALANCE", profit=amount)


def trade(t_open, t_close, net, magic=TM, commission=0.0) -> list[Deal]:
    pid = next(_seq)
    return [D(t_open, entry="IN", pid=pid, magic=magic, commission=commission),
            D(t_close, entry="OUT", pid=pid, magic=magic, profit=net - commission)]


def snap(t, balance, equity) -> EquityPoint:
    return EquityPoint(t, balance, equity)


# ---------- A: the actual Free Trial ----------

def test_a1_trial_target_from_config_and_10pct_refused():
    assert (ACT.name, ACT.profit_target_money, ACT.pass_balance) == ("ACTUAL_FREE_TRIAL", 500.0, 10_500.0)
    assert (ACT.min_trading_days, ACT.duration_days, ACT.no_trade_deadline_days) == (2, 14, 7)
    for edit in ({"actual": {"profit_target_pct": 10.0}},
                 {"ftmo_free_trial": 10.0, "actual": {"profit_target_pct": 10.0}}):
        raw = copy.deepcopy(RAW)
        raw["evaluation"]["actual"].update(edit["actual"])
        if "ftmo_free_trial" in edit:
            raw["ftmo"]["profit_target_pct"]["free_trial"] = edit["ftmo_free_trial"]
        with pytest.raises(ConfigError, match="profit_target_pct|Free Trial target"):
            load_objectives(raw)


def test_a2_target_with_one_day_then_pass_on_second_day():
    deals = [deposit(), *trade(day(1, 9), day(1, 11), 600.0)]
    r = evaluate(ACT, deals, [], day(1, 12))
    assert r.status is Status.IN_PROGRESS and r.target_first_met_utc == day(1, 11)
    second = trade(day(2, 9), day(2, 10), 5.0)
    r = evaluate(ACT, deals + second, [], day(2, 12))
    assert r.status is Status.PASSED and r.end_utc == day(2, 10) and r.trading_days == ["2026-12-14", "2026-12-15"]


def test_a2b_second_day_close_below_target_is_not_a_pass():
    deals = [deposit(), *trade(day(1, 9), day(1, 11), 600.0), *trade(day(2, 9), day(2, 10), -150.0)]
    assert evaluate(ACT, deals, [], day(2, 12)).status is Status.IN_PROGRESS


def test_a3_equity_above_target_with_open_position_is_not_a_pass():
    deals = [deposit(), *trade(day(1, 9), day(1, 10), 0.0), D(day(2, 9), entry="IN")]
    r = evaluate(ACT, deals, [snap(day(2, 12), 10_000.0, 10_600.0)], day(2, 13))
    assert r.status is Status.IN_PROGRESS and r.target_first_met_utc is None


def test_a4_daily_floor_day1_initial_then_day2_from_midnight_balance():
    deals = [deposit(), *trade(day(1, 9), day(1, 11), 200.0)]
    assert evaluate(ACT, deals, [], day(1, 12)).daily_floor == 9_500.0
    assert evaluate(ACT, deals, [], day(2, 12)).daily_floor == 9_700.0


def test_a5_equity_below_daily_floor_with_balance_above_fails():
    deals = [deposit(), D(day(1, 9), entry="IN", commission=-1.4)]
    r = evaluate(ACT, deals, [snap(day(1, 12), 9_998.6, 9_499.0)], day(1, 13))
    assert r.status is Status.FAILED and r.violations[0].rule == "MAX_DAILY_LOSS"
    assert r.violations[0].limit == 9_500.0


def test_a6_max_loss_is_inclusive_at_9000():
    deals = [deposit(), *trade(day(1, 9), day(1, 10), -400.0), *trade(day(2, 9), day(2, 10), -200.0),
             D(day(3, 9), entry="IN")]
    ok = evaluate(ACT, deals, [snap(day(3, 11), 9_400.0, 9_000.0)], day(3, 12))
    assert ok.status is Status.IN_PROGRESS and ok.daily_floor == 8_900.0
    bad = evaluate(ACT, deals, [snap(day(3, 11), 9_400.0, 9_000.0), snap(day(3, 11, 5), 9_400.0, 8_999.99)],
                   day(3, 12))
    assert bad.status is Status.FAILED and [v.rule for v in bad.violations] == ["MAX_LOSS"]


def test_a7_2230_and_2330_utc_are_different_ftmo_days_in_winter():
    t1 = datetime(2026, 12, 15, 22, 30, tzinfo=timezone.utc)      # 00:30 server (UTC+2)
    t2 = datetime(2026, 12, 15, 23, 30, tzinfo=timezone.utc)      # 01:30 server
    deals = [deposit(), D(t1, entry="IN"), D(t2, entry="IN")]
    assert evaluate(ACT, deals, [], t2 + timedelta(hours=1)).trading_days == ["2026-12-15", "2026-12-16"]
    # From server-clock records with the confirmed offset:
    assert server_ms_to_utc((int(t1.timestamp()) + 7200) * 1000, 7200) == t1


def test_a8_prague_spring_forward_2027_moves_the_boundary_to_2200_utc():
    start = datetime(2027, 3, 26, 8, 0, tzinfo=timezone.utc)
    a = datetime(2027, 3, 28, 21, 30, tzinfo=timezone.utc)
    b = datetime(2027, 3, 28, 22, 30, tzinfo=timezone.utc)
    deals = [deposit(start), D(a, entry="IN"), D(b, entry="IN")]
    assert evaluate(ACT, deals, [], b + timedelta(hours=1)).trading_days == ["2027-03-28", "2027-03-29"]
    # Server on EU or US DST dates: only the confirmed offset changes; conversion stays exact.
    for offset in (7200, 10800):
        assert server_ms_to_utc((int(a.timestamp()) + offset) * 1000, offset) == a


def test_a9_trading_day_is_the_opening_day_only():
    deals = [deposit(), *trade(day(1, 9), day(2, 9), 10.0)]
    assert evaluate(ACT, deals, [], day(3)).trading_days == ["2026-12-14"]


def test_a10_time_up_and_no_trade_endings():
    deals = [deposit(), *trade(day(1, 9), day(1, 10), 50.0)]
    r = evaluate(ACT, deals, [], START + timedelta(days=15))
    assert r.status is Status.ENDED_TIME_UP and r.end_utc == START + timedelta(days=14)
    r = evaluate(ACT, [deposit()], [], START + timedelta(days=8))
    assert r.status is Status.ENDED_NO_TRADE and r.end_utc == START + timedelta(days=7)


def test_a11_breach_after_pass_is_ignored_breach_before_pass_fails():
    passed = [deposit(), *trade(day(1, 9), day(1, 10), 300.0), *trade(day(2, 9), day(2, 10), 300.0)]
    r = evaluate(ACT, passed, [snap(day(2, 12), 10_600.0, 9_000.0)], day(2, 13))
    assert r.status is Status.PASSED and r.violations == []
    r = evaluate(ACT, passed, [snap(day(2, 9, 30), 10_300.0, 9_700.0)], day(2, 13))
    assert r.status is Status.FAILED and r.violations[0].rule == "MAX_DAILY_LOSS"


def test_a12_no_deposit_is_unknown_and_balance_mismatch_is_a_data_problem():
    r = evaluate(ACT, trade(day(1, 9), day(1, 10), 50.0), [], day(2))
    assert r.status is Status.UNKNOWN and "no deposit" in r.reason
    deals = [deposit(), *trade(day(1, 9), day(1, 10), 50.0)]
    r = evaluate(ACT, deals, [snap(day(1, 12), 9_800.0, 9_800.0)], day(1, 13))
    assert r.status is Status.UNKNOWN and r.inconsistencies
    rep = build_reports(**_report_kw(deals, [snap(day(1, 12), 9_800.0, 9_800.0)], day(1, 13)))
    assert any("deal history gives" in p for p in rep["actual"]["data_problems"])


# ---------- S: the full-Challenge shadow ----------

def test_s1_shadow_values_and_edits_refused():
    assert (SHD.name, SHD.profit_target_money, SHD.max_daily_loss_money, SHD.max_loss_floor,
            SHD.min_trading_days) == ("FULL_CHALLENGE_SHADOW", 1_000.0, 500.0, 9_000.0, 4)
    assert SHD.duration_days is None and SHD.no_trade_deadline_days is None
    for key, value in (("profit_target_pct", 5.0), ("max_daily_loss_pct", 6.0), ("max_loss_pct", 12.0),
                       ("min_trading_days", 2), ("duration_days", 30), ("no_trade_deadline_days", 7)):
        raw = copy.deepcopy(RAW)
        raw["evaluation"]["shadow"][key] = value
        with pytest.raises(ConfigError):
            load_objectives(raw)


def _report_kw(deals, snaps, now, positions=(), orders=(), last_audit=None, contract=None):
    return dict(cfg=CFG, actual=ACT, shadow=SHD, profile=CFG.profile, deals=list(deals),
                positions=list(positions), orders=list(orders), snapshots=list(snaps),
                contract=contract or {"XAUUSD.sim": (0.001, 0.1)}, now_utc=now,
                identity_verified=True, last_audit=last_audit)


def test_s2_trial_passes_shadow_incomplete_with_its_progress():
    deals = [deposit(), *trade(day(1, 9), day(1, 10), 300.0), *trade(day(2, 9), day(2, 10), 250.0)]
    rep = build_reports(**_report_kw(deals, [], day(3)))
    a, s = rep["actual"]["objectives"], rep["shadow"]["objectives"]
    assert a["status"] == "PASSED" and s["status"] == "INCOMPLETE"
    assert "trial ended (PASSED)" in s["reason"]
    assert s["profit_target"]["progress_pct"] == pytest.approx(55.0)
    assert s["trading_days"]["completed"] == 2 and s["trading_days"]["required"] == 4


def test_s3_jump_from_below_5_to_10_pct_after_4_days_passes_both_at_the_same_close():
    deals = [deposit()] + [d for n in (1, 2, 3) for d in trade(day(n, 9), day(n, 10), 10.0)]
    deals += trade(day(4, 9), day(4, 15), 1_000.0)
    rep = build_reports(**_report_kw(deals, [], day(5)))
    a, s = rep["actual"]["objectives"], rep["shadow"]["objectives"]
    assert a["status"] == s["status"] == "PASSED"
    assert a["ended_utc"] == s["ended_utc"] == day(4, 15)


def test_s4_a_breach_fails_both_at_the_same_time_for_the_same_reason():
    deals = [deposit(), D(day(1, 9), entry="IN")]
    rep = build_reports(**_report_kw(deals, [snap(day(1, 12), 10_000.0, 9_450.0)], day(1, 13)))
    a, s = rep["actual"]["objectives"], rep["shadow"]["objectives"]
    assert a["status"] == s["status"] == "FAILED"
    assert a["ended_utc"] == s["ended_utc"] and a["reason"] == s["reason"]


def test_s5_shadow_has_no_time_limit_or_no_trade_ending_of_its_own():
    deals = [deposit(), *trade(day(1, 9), day(1, 10), 50.0)]
    assert evaluate(SHD, deals, [], START + timedelta(days=30)).status is Status.IN_PROGRESS
    assert evaluate(SHD, [deposit()], [], START + timedelta(days=10)).status is Status.IN_PROGRESS
    rep = build_reports(**_report_kw([deposit()], [], START + timedelta(days=10)))
    assert rep["actual"]["objectives"]["status"] == "ENDED_NO_TRADE"
    assert rep["shadow"]["objectives"]["status"] == "INCOMPLETE"    # only because the trial ended


# ---------- I: the evaluation can't influence trading ----------

EVALUATION_ALLOWED = {"titan/evaluate.py"}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            out.add(n.module)
            out |= {f"{n.module}.{a.name}" for a in n.names}
    return out


def test_i1_only_the_report_command_imports_the_evaluation_code():
    pkg = ROOT / "python" / "titan"
    offenders = []
    for p in pkg.rglob("*.py"):
        rel = p.relative_to(ROOT / "python").as_posix()
        if rel.startswith("titan/evaluation/") or rel in EVALUATION_ALLOWED:
            continue
        if any(m == "titan.evaluation" or m.startswith("titan.evaluation.") for m in _imports(p)):
            offenders.append(rel)
    assert offenders == []
    for p in (ROOT / "mql5").rglob("*.mq*"):
        assert "evaluation" not in p.read_text(encoding="utf-8").lower(), p.name


def test_i1b_evaluation_code_reads_nothing_from_mt5_and_places_nothing():
    for p in (ROOT / "python" / "titan" / "evaluation").glob("*.py"):
        mods = _imports(p)
        assert not any(m.startswith("titan.data") for m in mods), p.name
        assert "MetaTrader5" not in mods


def test_i2_influences_trading_must_be_false():
    for bad in (True, None, "false", 0):
        raw = copy.deepcopy(RAW)
        raw["evaluation"]["influences_trading"] = bad
        with pytest.raises(ConfigError, match="influences_trading"):
            parse_risk_config(raw)
        with pytest.raises(ConfigError, match="influences_trading"):
            load_objectives(raw)


def test_i3_changing_evaluation_values_changes_no_risk_value():
    base = parse_risk_config(copy.deepcopy(RAW))
    raw = copy.deepcopy(RAW)
    raw["evaluation"]["actual"]["profit_target_pct"] = 7.0
    raw["evaluation"]["shadow"]["min_trading_days"] = 9
    raw["evaluation"]["note"] = "edited"
    assert parse_risk_config(raw) == base


# ---------- R: the two reports ----------

FIELDS = {"date_prague", "account", "objectives", "trades", "trades_titan_only", "strategies",
          "drawdown", "open_risk", "exclusivity", "rule_violations", "internal", "data_problems",
          "influences_trading", "live_trading_enabled", "observation_note"}
ACCOUNT_FIELDS = {"day_start_balance", "balance", "equity", "daily_pl", "overall_pl", "initial_capital"}
OBJECTIVE_FIELDS = {"status", "profit_target", "trading_days", "max_daily_loss", "max_loss",
                    "days_remaining"}


def _fixture_reports():
    deals = [deposit(), *trade(day(1, 9), day(1, 10), 120.0), *trade(day(1, 11), day(1, 12), -40.0),
             *trade(day(2, 9), day(2, 10), 60.0, magic=12345)]
    pos = [OpenPosition(77, 77, day(2, 11), TM, "XAUUSD.sim", "BUY", 0.10, 2650.0, 2651.0, 2646.0,
                        0.0, 10.0, 0.0)]
    return build_reports(**_report_kw(deals, [snap(day(2, 12), 10_140.0, 10_150.0)], day(2, 13),
                                      positions=pos))


def test_r1_two_separate_reports_with_every_field():
    rep = _fixture_reports()
    assert set(rep) == {"actual", "shadow"} and rep["actual"] is not rep["shadow"]
    for key, kind in (("actual", ACTUAL), ("shadow", SHADOW)):
        r = rep[key]
        assert r["report"] == kind and FIELDS <= set(r) and r["influences_trading"] is False
        assert ACCOUNT_FIELDS <= set(r["account"]) and OBJECTIVE_FIELDS <= set(r["objectives"])
        md = render_markdown(r)
        for label in ("Starting balance today", "Current balance", "Current equity", "Daily P/L",
                      "Overall P/L", "Distance to max daily loss", "Distance to max loss",
                      "Target progress", "Trading days completed", "Open risk", "Trades taken",
                      "Win rate", "Profit factor", "Max drawdown", "Results by strategy",
                      "Rule violations and near-breaches"):
            assert label in md, (key, label)
    assert rep["actual"]["objectives"]["profit_target"]["money"] == 500.0
    assert rep["shadow"]["objectives"]["profit_target"]["money"] == 1_000.0
    assert "Shadow measurement only" in render_markdown(rep["shadow"])
    assert "Shadow measurement only" not in render_markdown(rep["actual"])


def test_r2_statistics_exact_and_na_without_losses():
    rep = _fixture_reports()["actual"]
    tr = rep["trades"]
    assert (tr["trades"], tr["wins"], tr["losses"]) == (3, 2, 1)
    assert tr["win_rate_pct"] == pytest.approx(200 / 3) and tr["profit_factor"] == pytest.approx(180 / 40)
    # TITAN magic alone proves nothing: without journal records the trades are UNVERIFIED.
    assert rep["trades_titan_only"]["trades"] == 0
    assert set(rep["strategies"]) == {f"unverified TITAN magic {TM}", "other source (magic 12345)"}
    deals = [deposit(), *trade(day(1, 9), day(1, 10), 120.0), *trade(day(1, 11), day(1, 12), -40.0)]
    journal = frozenset(t.position_id for t in closed_trades(deals))
    kw = _report_kw(deals, [], day(1, 13))
    with_journal = build_reports(**kw, journal=journal)["actual"]
    assert with_journal["trades_titan_only"]["trades"] == 2
    assert set(with_journal["strategies"]) == {"TITAN strategy 1"}
    dd = max_drawdown([deposit(), *trade(day(1, 9), day(1, 10), 120.0), *trade(day(1, 11), day(1, 12), -40.0)],
                      [], 10_000.0)
    assert dd["max_drawdown"] == 40.0
    wins_only = summarize(closed_trades([deposit(), *trade(day(1, 9), day(1, 10), 5.0)]))
    assert wins_only["profit_factor"] is None
    md = render_markdown(build_reports(**_report_kw([deposit(), *trade(day(1, 9), day(1, 10), 5.0)], [],
                                                    day(1, 12)))["actual"])
    assert "n/a (no losing trades)" in md


def test_r3_open_risk_to_stop_loss():
    pos = [OpenPosition(1, 1, day(1), TM, "XAUUSD.sim", "BUY", 0.10, 2650.0, 2650.0, 2645.0, 0.0, 0.0, 0.0),
           OpenPosition(2, 2, day(1), TM, "XAUUSD.sim", "SELL", 0.10, 2650.0, 2650.0, 0.0, 0.0, 0.0, 0.0)]
    pend = [PendingOrder(3, day(1), 0, "XAUUSD.sim", "SELL_STOP", 0.20, 2640.0, 2642.5, 0.0)]
    risk = open_risk(pos, pend, {"XAUUSD.sim": (0.001, 0.1)})
    rows = {r["ticket"]: r["risk_to_sl"] for r in risk["rows"]}
    assert rows == {1: 50.0, 2: None, 3: 50.0}
    assert risk["totals"]["UNVERIFIED_TITAN_MAGIC"] == {"count": 2, "risk_to_sl": 50.0, "unbounded": 1}
    assert open_risk(pos[:1], [], {})["rows"][0]["risk_to_sl"] is None       # contract unknown


# ---------- X: exclusivity status inside the reports ----------

AUDIT_OK = {"ts_utc": day(1, 7), "verdict": "EXCLUSIVE"}


def test_x2_other_source_magic_inside_titan_range_is_a_clash():
    deals = [deposit(), *trade(day(1, 9), day(1, 10), 10.0, magic=TITAN_MAGIC_MIN + 50)]
    ex = exclusivity_status(AUDIT_OK, deals, [], [])
    assert ex["titan_range_clash"] == [TITAN_MAGIC_MIN + 50] and ex["verdict"] == "NOT_EXCLUSIVE"


def test_x4_exclusive_then_a_foreign_deal_reverts_it():
    deals = [deposit()]
    assert exclusivity_status(AUDIT_OK, deals, [], [])["verdict"] == "EXCLUSIVE"
    later = deals + trade(day(1, 9), day(1, 10), -5.0, magic=0)
    ex = exclusivity_status(AUDIT_OK, later, [], [])
    assert ex["verdict"] == "NOT_EXCLUSIVE" and ex["foreign_deals_since_audit"] == 2
    assert exclusivity_status(None, deals, [], [])["verdict"] == "UNVERIFIED"
    assert exclusivity_status({"ts_utc": day(1), "verdict": "UNVERIFIED"}, deals, [], [])["verdict"] == "NOT_EXCLUSIVE"


# ---------- the command, end to end on a fake terminal (R4: the EA need not run) ----------

OFFSET = 7200


def srv(t: datetime) -> int:
    return int(t.timestamp()) + OFFSET


def _fake_trial(**kw):
    deals = [deal(1, 0, srv(START), type=2, profit=10_000.0, entry=0),
             deal(2, TM, srv(day(1, 9)), symbol="XAUUSD.sim", position_id=50),
             deal(3, TM, srv(day(1, 10)), symbol="XAUUSD.sim", entry=1, profit=42.5, position_id=50)]
    return FakeMT5(server="OANDA-Demo-1", login=123456, symbols=("XAUUSD.sim",), deals=deals,
                   balance=10_042.5, equity=10_042.5, **kw)


def test_r4_command_writes_both_reports_and_stores_them(monkeypatch, tmp_path, capsys):
    cfg, _ = write_pair(tmp_path)
    fake = _fake_trial(positions=[position(60, TM, "XAUUSD.sim", sl=2645.0, price_current=2650.0,
                                           price_open=2650.0, profit=0.0, time=srv(day(2, 9)))])
    from titan.data.mt5_connector import MT5Connector
    monkeypatch.setattr(evaluate_cli, "MT5Connector", lambda: MT5Connector(fake))
    monkeypatch.setattr(evaluate_cli, "REPO", tmp_path)
    out, db = tmp_path / "reports", tmp_path / "t.db"
    code = evaluate_cli.main(["--config", str(cfg), "--out", str(out), "--db", str(db)], now_utc=day(2, 12))
    assert code == 0, capsys.readouterr()
    names = sorted(p.name for p in out.iterdir())
    assert names == ["actual-2026-12-15.json", "actual-2026-12-15.md", "shadow-2026-12-15.json",
                     "shadow-2026-12-15.md"]
    a = json.loads((out / "actual-2026-12-15.json").read_text(encoding="utf-8"))
    s = json.loads((out / "shadow-2026-12-15.json").read_text(encoding="utf-8"))
    assert a["report"] == ACTUAL and s["report"] == SHADOW
    assert a["account"]["balance"] == 10_042.5 and a["objectives"]["trading_days"]["completed"] == 1
    assert a["objectives"]["status"] == "IN_PROGRESS" and a["data_problems"] == []
    assert a["exclusivity"]["verdict"] == "UNVERIFIED"                  # no audit stored yet
    assert a["open_risk"]["totals"]["UNVERIFIED_TITAN_MAGIC"]["risk_to_sl"] == 50.0
    conn = dbmod.connect(db)
    rows = conn.execute("SELECT report, status FROM evaluation_reports ORDER BY report").fetchall()
    assert [tuple(r) for r in rows] == [("ACTUAL_FREE_TRIAL", "IN_PROGRESS"),
                                        ("FULL_CHALLENGE_SHADOW", "IN_PROGRESS")]
    assert conn.execute("SELECT COUNT(*) FROM account_snapshots").fetchone()[0] == 1
    assert fake.trading_calls == []


def test_command_uses_the_stored_audit(monkeypatch, tmp_path):
    from titan.audit import store_audit
    from titan.exclusivity import Verdict, assess_exclusivity
    cfg, _ = write_pair(tmp_path)
    db = tmp_path / "t.db"
    conn = dbmod.connect(db)
    res = assess_exclusivity(server="OANDA-Demo-1", login=123456, positions=[], orders=[], deals=[],
                             since_utc=day(1, 6), chart_report=None, chart_report_error="x",
                             now_utc=day(1, 11))      # after the fake trial's TITAN-magic deals
    res.verdict = Verdict.EXCLUSIVE                     # as if every check had passed
    with conn:
        store_audit(conn, res)
    conn.close()
    from titan.data.mt5_connector import MT5Connector
    fake = _fake_trial()
    monkeypatch.setattr(evaluate_cli, "MT5Connector", lambda: MT5Connector(fake))
    monkeypatch.setattr(evaluate_cli, "REPO", tmp_path)
    out = tmp_path / "r"
    assert evaluate_cli.main(["--config", str(cfg), "--out", str(out), "--db", str(db)], now_utc=day(2, 12)) == 0
    a = json.loads((out / "actual-2026-12-15.json").read_text(encoding="utf-8"))
    assert a["exclusivity"]["verdict"] == "EXCLUSIVE" and a["exclusivity"]["last_audit_utc"] == "2026-12-14T11:00:00Z"


def test_command_unconfirmed_account_is_flagged(monkeypatch, tmp_path):
    from titan.data.mt5_connector import MT5Connector
    cfg, _ = write_pair(tmp_path)
    fake = FakeMT5(server="OANDA-Demo-1", login=999, symbols=("XAUUSD.sim",),
                   deals=[deal(1, 0, srv(START), type=2, profit=10_000.0, entry=0)],
                   balance=10_000.0, equity=10_000.0)
    monkeypatch.setattr(evaluate_cli, "MT5Connector", lambda: MT5Connector(fake))
    monkeypatch.setattr(evaluate_cli, "REPO", tmp_path)
    out = tmp_path / "r"
    assert evaluate_cli.main(["--config", str(cfg), "--out", str(out), "--db", str(tmp_path / "t.db")],
                             now_utc=day(1, 12)) == 0
    a = json.loads((out / "actual-2026-12-14.json").read_text(encoding="utf-8"))
    assert a["identity_verified"] is False and "not attributed" in a["data_problems"][0]


def test_command_without_offset_or_with_mt5_failure(monkeypatch, tmp_path):
    from titan.data.mt5_connector import MT5Connector
    from test_trial_profile import TRIAL
    bare = tmp_path / "bare"
    bare.mkdir()
    cfg = bare / TRIAL.name
    cfg.write_text(TRIAL.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(evaluate_cli, "REPO", tmp_path)
    assert evaluate_cli.main(["--config", str(cfg), "--db", str(tmp_path / "t.db")], now_utc=day(1)) == 3
    cfg2, _ = write_pair(tmp_path)
    fake = _fake_trial(none_for={"history_deals_get"})
    monkeypatch.setattr(evaluate_cli, "MT5Connector", lambda: MT5Connector(fake))
    assert evaluate_cli.main(["--config", str(cfg2), "--db", str(tmp_path / "t.db"),
                              "--out", str(tmp_path / "r")], now_utc=day(1)) == 2

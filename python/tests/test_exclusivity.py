"""Package 2 (approved 2026-12-16): read-only account exclusivity audit.

TITAN must verify, not assume, that NasdaqDay and everything else is gone from the trial:
no foreign positions, no foreign pending orders, no foreign trading since the removal time and
no other EA on any chart. The audit never closes, modifies or cancels anything.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from fake_mt5 import FakeMT5, deal, order, position
from test_trial_profile import write_pair
from titan import audit
from titan.common.records import (TITAN_MAGIC_MAX, TITAN_MAGIC_MIN, Owner, deal_from_mt5,
                                  order_from_mt5, owner, position_from_mt5, server_ms_to_utc)
from titan.data.mt5_connector import READ_ONLY_FUNCTIONS, MT5Connector, MT5Unavailable
from titan.exclusivity import (Chart, ChartReport, ChartReportError, Verdict, assess_exclusivity,
                               load_chart_report, parse_chart_report, render_markdown)

ROOT = Path(__file__).resolve().parents[2]
OFFSET = 7200                                   # OANDA-Demo-1 server clock = UTC+2 (confirmed)
NOW = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
REMOVED = datetime(2026, 12, 17, 14, 0, tzinfo=timezone.utc)     # NasdaqDay removal (example)
NASDAQ_MAGIC = 20241105                         # any non-TITAN magic


def srv(utc: datetime) -> int:
    """UTC instant -> server-clock seconds, as MT5 stores record times."""
    return int(utc.timestamp()) + OFFSET


def charts(*experts, written=NOW - timedelta(minutes=2), login=123456, server="OANDA-Demo-1"):
    return ChartReport(written_utc=written, server=server, login=login, terminal_path="C:/x",
                       charts=tuple(Chart(i + 1, sym, per, ea) for i, (sym, per, ea) in enumerate(experts)))


def run(positions=(), orders=(), deals=(), since=REMOVED, report=None, error=None, **kw):
    pos = [position_from_mt5(_ns(p), OFFSET) for p in positions]
    ords = [order_from_mt5(_ns(o), OFFSET) for o in orders]
    dls = [deal_from_mt5(_ns(d), OFFSET) for d in deals]
    if report is None and error is None:
        report = charts(("XAUUSD.sim", "H1", ""), ("US100.sim", "M15", ""), ("US100.sim", "H1", ""))
    return assess_exclusivity(server="OANDA-Demo-1", login=123456, positions=pos, orders=ords,
                              deals=dls, since_utc=since, chart_report=report,
                              chart_report_error=error, now_utc=NOW, **kw)


def _ns(d):
    from types import SimpleNamespace
    return SimpleNamespace(**d)


def codes(res):
    return [f.code for f in res.findings if f.severity == "BLOCK"]


# ---------- ownership ----------

@pytest.mark.parametrize("magic,journal,want", [
    (0, frozenset(), Owner.FOREIGN),                         # manual trade
    (NASDAQ_MAGIC, frozenset(), Owner.FOREIGN),
    (TITAN_MAGIC_MIN - 1, frozenset({5}), Owner.FOREIGN),
    (TITAN_MAGIC_MIN, frozenset(), Owner.UNVERIFIED),        # magic alone proves nothing
    (TITAN_MAGIC_MAX, frozenset({4}), Owner.UNVERIFIED),     # journal has another position
    (TITAN_MAGIC_MAX, frozenset({5}), Owner.TITAN),
    (TITAN_MAGIC_MAX + 1, frozenset({5}), Owner.FOREIGN),
])
def test_owner_needs_magic_and_journal(magic, journal, want):
    assert owner(magic, 5, journal) is want


def test_magic_range_matches_the_ea():
    text = (ROOT / "mql5" / "Include" / "TITAN" / "Core" / "Version.mqh").read_text(encoding="utf-8")
    base = int(re.search(r"#define TITAN_MAGIC_BASE\s+(\d+)", text).group(1))
    top = int(re.search(r"#define TITAN_MAGIC_MAX\s+(\d+)", text).group(1))
    assert (base, top) == (TITAN_MAGIC_MIN, TITAN_MAGIC_MAX)


def test_server_times_convert_with_the_confirmed_offset():
    assert server_ms_to_utc(srv(NOW) * 1000, OFFSET) == NOW
    d = deal_from_mt5(_ns(deal(1, 0, srv(NOW))), OFFSET)
    assert d.time_utc == NOW and d.kind == "TRADE" and d.entry == "IN" and d.opens


def test_converters_fail_closed_on_missing_fields():
    rec = position(1, 0)
    del rec["sl"]
    with pytest.raises(AttributeError):
        position_from_mt5(_ns(rec), OFFSET)


# ---------- connector: read-only access ----------

def test_read_only_allow_list_is_exactly_this():
    assert READ_ONLY_FUNCTIONS == {
        "initialize", "shutdown", "last_error", "version", "terminal_info", "account_info",
        "symbols_get", "symbol_info", "symbol_select", "symbol_info_tick",
        "positions_get", "orders_get", "history_deals_get",
        "order_calc_margin"}   # calculation only (new-account margin check, 2026-12-16)


def connected(**kw):
    fake = FakeMT5(**kw)
    c = MT5Connector(fake)
    c.connect()
    return c, fake


def test_connector_reads_positions_orders_and_deals_in_utc():
    c, fake = connected(positions=[position(11, NASDAQ_MAGIC, "US100.sim", time=srv(REMOVED))],
                        orders=[order(12, 0, "XAUUSD.sim")],
                        deals=[deal(1, NASDAQ_MAGIC, srv(REMOVED - timedelta(hours=1))),
                               deal(2, 0, srv(REMOVED + timedelta(minutes=5))),
                               deal(3, 0, srv(NOW + timedelta(hours=1)))])
    (p,) = c.open_positions(OFFSET)
    assert p.symbol == "US100.sim" and p.time_utc == REMOVED and p.magic == NASDAQ_MAGIC
    (o,) = c.pending_orders(OFFSET)
    assert o.kind == "BUY_LIMIT" and o.symbol == "XAUUSD.sim"
    ds = c.deals_between(REMOVED, NOW, OFFSET)
    assert [d.ticket for d in ds] == [2]                 # filtered in UTC, not server time
    lo, hi = fake.history_requests[-1]
    assert lo <= srv(REMOVED) - 86400 and hi >= srv(NOW) + 86400     # generous server window
    assert fake.trading_calls == []


def test_connector_fails_closed_when_mt5_returns_none_with_an_error():
    c, _ = connected(none_for={"positions_get"})
    with pytest.raises(MT5Unavailable, match="positions_get failed"):
        c.open_positions(OFFSET)


def test_connector_treats_none_without_error_as_empty():
    c, _ = connected(none_for={"orders_get", "history_deals_get"}, last_error_code=1)
    assert c.pending_orders(OFFSET) == [] and c.deals_between(REMOVED, NOW, OFFSET) == []


def test_connector_incomplete_record_is_mt5_unavailable():
    bad = position(1, 0)
    del bad["identifier"]
    c, _ = connected(positions=[bad])
    with pytest.raises(MT5Unavailable, match="incomplete"):
        c.open_positions(OFFSET)


def test_connector_needs_aware_datetimes():
    c, _ = connected()
    with pytest.raises(ValueError):
        c.deals_between(datetime(2026, 12, 17), NOW, OFFSET)


# ---------- verdicts ----------

def test_clean_account_is_exclusive():
    res = run()
    assert res.verdict is Verdict.EXCLUSIVE and codes(res) == []
    assert len(res.charts) == 3


def test_titan_ea_on_its_own_chart_is_fine():
    res = run(report=charts(("XAUUSD.sim", "H1", "TITAN")))
    assert res.verdict is Verdict.EXCLUSIVE


def test_nasdaqday_still_attached_to_both_charts():
    res = run(report=charts(("US100.sim", "M15", "NasdaqDay"), ("US100.sim", "H1", "NasdaqDay")))
    assert res.verdict is Verdict.NOT_EXCLUSIVE
    assert codes(res) == ["foreign_expert_on_chart", "foreign_expert_on_chart"]


def test_leftover_nasdaqday_position_blocks_and_is_left_alone():
    p = position(11, NASDAQ_MAGIC, "US100.sim", time=srv(REMOVED - timedelta(days=1)))
    res = run(positions=[p])
    assert res.verdict is Verdict.NOT_EXCLUSIVE and codes(res) == ["foreign_position"]
    assert res.positions[0]["owner"] == "FOREIGN" and res.positions[0]["ticket"] == 11


def test_manual_position_and_pending_order_block():
    res = run(positions=[position(21, 0, "XAUUSD.sim")], orders=[order(22, 0, "XAUUSD.sim")])
    assert codes(res) == ["foreign_position", "foreign_order"]


def test_titan_magic_without_journal_blocks():
    res = run(positions=[position(31, TITAN_MAGIC_MIN + 1, "XAUUSD.sim")])
    assert res.verdict is Verdict.NOT_EXCLUSIVE and codes(res) == ["unverified_titan_magic_position"]


def test_trading_since_removal_blocks_but_older_history_does_not():
    old = deal(41, NASDAQ_MAGIC, srv(REMOVED - timedelta(minutes=1)), symbol="US100.sim", entry=1)
    new = deal(42, 0, srv(REMOVED + timedelta(minutes=10)), symbol="XAUUSD.sim")
    assert run(deals=[old]).verdict is Verdict.EXCLUSIVE
    res = run(deals=[old, new])
    assert res.verdict is Verdict.NOT_EXCLUSIVE and codes(res) == ["foreign_trading_since_removal"]


def test_balance_operation_is_reported_but_not_trading():
    res = run(deals=[deal(51, 0, srv(REMOVED + timedelta(minutes=3)), type=2, profit=-5.0, entry=0)])
    assert res.verdict is Verdict.EXCLUSIVE
    assert [f.code for f in res.findings] == ["balance_operation_since_removal"]


@pytest.mark.parametrize("kw,code", [
    ({"since": None}, "removal_time_missing"),
    ({"since": NOW + timedelta(hours=1)}, "removal_time_in_future"),
    ({"report": None, "error": "no chart report at X"}, "chart_report_missing"),
    ({"report": charts(("XAUUSD.sim", "H1", ""), written=NOW - timedelta(hours=2))}, "chart_report_stale"),
    ({"report": charts(("XAUUSD.sim", "H1", ""), login=999)}, "chart_report_other_account"),
    ({"report": charts(("XAUUSD.sim", "H1", ""), server="FTMO-Demo")}, "chart_report_other_account"),
    ({"report": charts(("XAUUSD.sim", "H1", ""), written=REMOVED - timedelta(minutes=1)),
      "since": REMOVED}, "chart_report_before_removal"),
])
def test_anything_unchecked_is_unverified(kw, code):
    if code == "chart_report_before_removal":
        res = assess_exclusivity(server="OANDA-Demo-1", login=123456, positions=[], orders=[],
                                 deals=[], since_utc=REMOVED, chart_report=kw["report"],
                                 chart_report_error=None, now_utc=REMOVED + timedelta(minutes=5))
    else:
        res = run(**kw)
    assert res.verdict is Verdict.UNVERIFIED and code in codes(res)


def test_unverified_wins_over_not_exclusive():
    res = run(positions=[position(11, NASDAQ_MAGIC, "US100.sim")], since=None)
    assert res.verdict is Verdict.UNVERIFIED
    assert {"foreign_position", "removal_time_missing"} <= set(codes(res))


def test_markdown_states_read_only_and_verdict():
    md = render_markdown(run(positions=[position(11, NASDAQ_MAGIC, "US100.sim")]))
    assert md.startswith("# TITAN account exclusivity audit: NOT_EXCLUSIVE")
    assert "closed, modified or cancelled nothing" in md and "foreign_position" in md


# ---------- the MQL5 chart report ----------

def report_json(**over):
    raw = {"kind": "titan_account_audit", "schema": 1, "written_utc": "2026-12-17T14:58:00Z",
           "server": "OANDA-Demo-1", "login": 123456, "terminal_path": "C:/OANDA",
           "chart_count": 2, "charts": [
               {"chart_id": 1, "symbol": "US100.sim", "period": "M15", "expert": "", "script": ""},
               {"chart_id": 2, "symbol": "XAUUSD.sim", "period": "H1", "expert": "",
                "script": "TITAN_AccountAudit"}],
           "positions": [], "orders": [], "trade_deals": [], "script_verdict": "EXCLUSIVE",
           "read_only": True}
    raw.update(over)
    return raw


def test_chart_report_round_trip(tmp_path):
    f = tmp_path / "account_audit.json"
    f.write_text("\ufeff" + json.dumps(report_json()), encoding="utf-8")       # BOM tolerated
    rep = load_chart_report(f)
    assert rep.login == 123456 and len(rep.charts) == 2 and rep.charts[1].script == "TITAN_AccountAudit"
    assert rep.written_utc == datetime(2026, 12, 17, 14, 58, tzinfo=timezone.utc)


@pytest.mark.parametrize("over", [{"kind": "ea_status"}, {"schema": 2}, {"chart_count": 3},
                                  {"written_utc": "yesterday"}, {"charts": [{"chart_id": 1}]}])
def test_bad_chart_reports_are_refused(over):
    with pytest.raises(ChartReportError):
        parse_chart_report(report_json(**over))


def test_missing_chart_report_names_the_script(tmp_path):
    with pytest.raises(ChartReportError, match="TITAN_AccountAudit"):
        load_chart_report(tmp_path / "none.json")


# ---------- CLI end to end (fake terminal) ----------

def _cli(monkeypatch, tmp_path, fake, extra=(), report=True):
    cfg, _ = write_pair(tmp_path)
    monkeypatch.setattr(audit, "MT5Connector", lambda: MT5Connector(fake))
    monkeypatch.setattr(audit, "REPO", tmp_path)
    rep = tmp_path / "account_audit.json"
    if report:
        rep.write_text(json.dumps(report_json(written_utc="2026-12-17T14:58:00Z")), encoding="utf-8")
    out = tmp_path / "reports"
    code = audit.main(["--config", str(cfg), "--chart-report", str(rep), "--out", str(out), *extra],
                      now_utc=NOW)
    return code, out


def _fake(**kw):
    return FakeMT5(server="OANDA-Demo-1", login=123456, symbols=("XAUUSD.sim",), **kw)


def test_cli_clean_account_exit_0_and_writes_reports(monkeypatch, tmp_path, capsys):
    fake = _fake()
    code, out = _cli(monkeypatch, tmp_path, fake, ["--since", "2026-12-17T08:00-06:00"])
    assert code == 0, capsys.readouterr()
    md = next(out.glob("exclusivity-*.md")).read_text(encoding="utf-8")
    data = json.loads(next(out.glob("exclusivity-*.json")).read_text(encoding="utf-8"))
    assert data["verdict"] == "EXCLUSIVE" and data["since_utc"] == "2026-12-17T14:00:00Z"
    assert data["read_only"] is True and "EXCLUSIVE" in md
    assert fake.trading_calls == []
    from titan.storage import db as dbmod                 # verdict stored for the daily reports
    conn = dbmod.connect(tmp_path / "data" / "titan.db")
    assert audit.last_audit(conn, "OANDA-Demo-1", 123456) == {"ts_utc": NOW, "verdict": "EXCLUSIVE"}


def test_cli_nasdaqday_leftovers_exit_1_and_nothing_is_touched(monkeypatch, tmp_path):
    fake = _fake(positions=[position(11, NASDAQ_MAGIC, "US100.sim")],
                 orders=[order(12, NASDAQ_MAGIC, "US100.sim")])
    code, _ = _cli(monkeypatch, tmp_path, fake, ["--since", "2026-12-17T14:00Z"])
    assert code == 1
    assert fake.trading_calls == [] and len(fake.positions) == 1 and len(fake.orders) == 1


def test_cli_without_removal_time_is_unverified(monkeypatch, tmp_path):
    code, _ = _cli(monkeypatch, tmp_path, _fake())
    assert code == 5


def test_cli_without_chart_report_is_unverified(monkeypatch, tmp_path):
    code, _ = _cli(monkeypatch, tmp_path, _fake(), ["--since", "2026-12-17T14:00Z"], report=False)
    assert code == 5


def test_cli_other_account_is_unverified(monkeypatch, tmp_path):
    fake = FakeMT5(server="OANDA-Demo-1", login=999, symbols=("XAUUSD.sim",))
    code, out = _cli(monkeypatch, tmp_path, fake, ["--since", "2026-12-17T14:00Z"])
    assert code == 5
    data = json.loads(next(out.glob("exclusivity-*.json")).read_text(encoding="utf-8"))
    assert data["findings"][0]["code"] == "account_not_confirmed"


def test_cli_needs_the_confirmed_identity(monkeypatch, tmp_path):
    from test_trial_profile import TRIAL
    cfg = tmp_path / TRIAL.name
    cfg.write_text(TRIAL.read_text(encoding="utf-8"), encoding="utf-8")      # no account file
    fake = _fake()
    monkeypatch.setattr(audit, "MT5Connector", lambda: MT5Connector(fake))
    monkeypatch.setattr(audit, "REPO", tmp_path)
    assert audit.main(["--config", str(cfg), "--out", str(tmp_path)], now_utc=NOW) == 3
    assert fake.init_args is None                        # never even connected


def test_cli_refuses_a_removal_time_without_timezone(monkeypatch, tmp_path):
    code, _ = _cli(monkeypatch, tmp_path, _fake(), ["--since", "2026-12-17T14:00"])
    assert code == 3


def test_cli_mt5_failure_exit_2(monkeypatch, tmp_path):
    code, _ = _cli(monkeypatch, tmp_path, _fake(none_for={"positions_get"}),
                   ["--since", "2026-12-17T14:00Z"])
    assert code == 2


# ---------- the MQL5 audit script stays read-only ----------

def test_audit_script_has_no_trading_or_chart_changing_calls():
    src = (ROOT / "mql5" / "Scripts" / "TITAN" / "TITAN_AccountAudit.mq5").read_text(encoding="utf-8")
    code = "\n".join(line.split("//")[0] for line in src.splitlines())
    forbidden = re.compile(r"\b(OrderSend|OrderSendAsync|PositionClose|PositionModify|OrderModify|"
                           r"OrderDelete|CTrade|ChartClose|ChartApplyTemplate|ChartSetSymbolPeriod|"
                           r"ChartSetInteger|ChartSetString|GlobalVariableSet|TerminalClose)\b")
    assert forbidden.findall(code) == []
    for needed in ("CHART_EXPERT_NAME", "PositionsTotal", "OrdersTotal", "HistorySelect",
                   "titan_account_audit", "chart_count"):
        assert needed in code

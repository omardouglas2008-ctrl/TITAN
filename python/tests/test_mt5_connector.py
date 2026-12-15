"""Read-only MT5 connector: failures, ambiguous symbols, bad specs, disconnected terminals."""
import json
import math
import re
from pathlib import Path

import pytest

from fake_mt5 import FakeMT5
from titan.common.config import parse_risk_config
from titan.common.health import evaluate_health
from titan.common.models import HealthState, MarginMode
from titan.data import mt5_connector as mod
from titan.data.mt5_connector import (AmbiguousSymbol, MT5Connector, MT5Unavailable,
                                      estimate_server_utc_offset_s, tick_age_s)

PKG = Path(__file__).resolve().parents[1] / "titan"
CFG_PATH = Path(__file__).resolve().parents[2] / "config" / "ftmo_2step_swing_100k.json"
T0 = 1_765_620_000_000


def conn(**kw):
    c = MT5Connector(FakeMT5(**kw))
    c.connect()
    return c


# ---------- read-only guarantees ----------

@pytest.mark.parametrize("fn", ["order_send", "order_check", "positions_get", "orders_get",
                                "position_close", "Buy", "Sell"])
def test_trading_functions_unreachable_through_connector(fn):
    fake = FakeMT5()
    c = MT5Connector(fake)
    with pytest.raises(PermissionError):
        getattr(c.mt5, fn)
    assert fake.trading_calls == []


def test_read_only_wrapper_cannot_be_reassigned():
    c = MT5Connector(FakeMT5())
    with pytest.raises(PermissionError):
        c.mt5.order_send = lambda *a: None


def test_full_read_never_touches_trading():
    fake = FakeMT5(symbols=("XAUUSD.r",))
    c = MT5Connector(fake)
    c.connect()
    sym = c.find_gold_symbol()
    c.account(), c.validated_symbol_spec(sym, "USD"), c.last_tick(sym), c.terminal_connected()
    c.shutdown()
    assert fake.trading_calls == []


def test_python_package_has_no_trading_calls():
    """No module under titan/ references MT5 trading functions (Phase 1 = no order code)."""
    pat = re.compile(r"\b(order_send|order_check|position_close|OrderSend|PositionClose)\s*\(")
    hits = [f"{p.relative_to(PKG)}" for p in PKG.rglob("*.py") if pat.search(p.read_text("utf-8"))]
    assert hits == []


def test_connect_never_passes_credentials():
    fake = FakeMT5()
    MT5Connector(fake).connect()
    args, kwargs = fake.init_args
    assert not {"login", "password", "server"} & kwargs.keys() and args == ()


# ---------- connection failures ----------

def test_missing_package_is_unavailable(monkeypatch):
    def boom():
        raise MT5Unavailable("MetaTrader5 Python package not available")
    monkeypatch.setattr(mod, "_import_mt5", boom)
    with pytest.raises(MT5Unavailable, match="not available"):
        MT5Connector().connect()


def test_initialize_false_reports_last_error():
    with pytest.raises(MT5Unavailable, match="No IPC connection"):
        MT5Connector(FakeMT5(init_ok=False)).connect()


@pytest.mark.parametrize("fn", ["initialize", "account_info", "symbols_get", "symbol_info",
                                "symbol_info_tick", "terminal_info"])
def test_package_exceptions_become_unavailable(fn):
    c = MT5Connector(FakeMT5(raise_on={fn}))
    with pytest.raises(MT5Unavailable):
        c.connect()
        c.terminal_connected()
        c.account()
        c.symbol_spec("XAUUSD")
        c.last_tick("XAUUSD")
        c.gold_candidates()


def test_disconnected_terminal_detected_and_blocks_health():
    c = conn(connected=False)
    assert c.terminal_connected() is False
    raw = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    raw["account"]["expected_server"], raw["account"]["expected_login"] = "FTMO-Demo", 123456
    acc, spec, tick = c.account(), c.symbol_spec("XAUUSD"), c.last_tick("XAUUSD")
    rep = evaluate_health(cfg=parse_risk_config(raw), terminal_connected=c.terminal_connected(),
                          account=acc, spec=spec, tick=tick, now_ms=T0 + 1000, db_ok=True,
                          server_utc_offset_s=0)
    assert rep.state is HealthState.BLOCKED and rep.checks["terminal_connected"] is False


def test_terminal_info_none_means_disconnected():
    fake = FakeMT5()
    fake.terminal_info = lambda: None
    c = MT5Connector(fake)
    c.connect()
    assert c.terminal_connected() is False


def test_not_logged_in():
    with pytest.raises(MT5Unavailable, match="account_info unavailable"):
        conn(account=False).account()


@pytest.mark.parametrize("kw,msg", [
    ({"login": 0}, "invalid login"), ({"server": ""}, "empty server"),
    ({"currency": ""}, "invalid account currency"), ({"currency": "usd!"}, "invalid account currency"),
])
def test_invalid_account_data_refused(kw, msg):
    with pytest.raises(MT5Unavailable, match=msg):
        conn(**kw).account()


@pytest.mark.parametrize("mode,expected", [(0, MarginMode.NETTING), (1, MarginMode.EXCHANGE),
                                           (2, MarginMode.HEDGING), (None, MarginMode.UNKNOWN)])
def test_margin_mode_and_currency_detected(mode, expected):
    acc = conn(margin_mode=mode).account()
    assert acc.margin_mode is expected and acc.currency == "USD"
    assert acc.login == 123456 and acc.server == "FTMO-Demo"


# ---------- symbol detection ----------

@pytest.mark.parametrize("names,expected", [
    (("XAUUSD",), "XAUUSD"), (("XAUUSD.r",), "XAUUSD.r"), (("XAUUSDm",), "XAUUSDm"),
    (("XAUUSD-ECN",), "XAUUSD-ECN"), (("XAUUSD+",), "XAUUSD+"),
    (("EURUSD", "XAUEUR", "XAGUSD", "XAUUSD.pro"), "XAUUSD.pro"),
    (("GOLD",), "GOLD"),
])
def test_gold_symbol_with_suffix_found(names, expected):
    assert conn(symbols=names).find_gold_symbol() == expected


def test_xauusd_name_preferred_over_gold_alias():
    assert conn(symbols=("GOLD", "XAUUSD")).find_gold_symbol() == "XAUUSD"


@pytest.mark.parametrize("names", [("XAUUSD.a", "XAUUSD.b"), ("XAUUSD", "XAUUSD.r"),
                                   ("GOLD", "GOLD.x")])
def test_ambiguous_symbols_refused(names):
    with pytest.raises(AmbiguousSymbol):
        conn(symbols=names).find_gold_symbol()


def test_ambiguity_resolved_only_by_explicit_valid_choice():
    c = conn(symbols=("XAUUSD", "XAUUSD.r"))
    assert c.find_gold_symbol("XAUUSD.r") == "XAUUSD.r"
    with pytest.raises(MT5Unavailable):
        c.find_gold_symbol("XAUUSD.x")


def test_lookalike_with_wrong_currencies_excluded():
    c = conn(symbols=("XAUUSDT", "XAUUSD"), symbol_currencies={"XAUUSDT": ("XAUT", "USDT")})
    assert c.find_gold_symbol() == "XAUUSD"
    with pytest.raises(MT5Unavailable):
        conn(symbols=("GOLD",), symbol_currencies={"GOLD": ("XAU", "EUR")}).find_gold_symbol()


def test_no_symbol_or_symbols_get_failure():
    with pytest.raises(MT5Unavailable, match="no XAUUSD"):
        conn(symbols=("EURUSD",)).find_gold_symbol()
    with pytest.raises(MT5Unavailable, match="symbols_get failed"):
        conn(symbols=None).find_gold_symbol()


# ---------- contract specification ----------

def test_spec_values_read():
    s = conn().validated_symbol_spec("XAUUSD", "USD")
    assert (s.contract_size, s.tick_size, s.tick_value) == (100.0, 0.01, 1.0)
    assert (s.volume_min, s.volume_step, s.volume_max) == (0.01, 0.01, 50.0)
    assert s.currency_base == "XAU" and s.currency_profit == "USD"


@pytest.mark.parametrize("override,msg", [
    ({"trade_contract_size": 0.0}, "contract_size"),
    ({"trade_tick_size": -0.01}, "tick_size"),
    ({"trade_tick_value": float("nan")}, "tick_value"),
    ({"trade_tick_value": float("inf")}, "tick_value"),
    ({"volume_min": 0.0}, "volume_min"),
    ({"volume_max": 0.001}, "volume_max < volume_min"),
    ({"volume_min": 0.015}, "not a multiple of volume_step"),
    ({"point": 0.001}, "inconsistent with digits"),
    ({"trade_tick_size": 0.001, "point": 0.01}, "smaller than point"),
    ({"trade_tick_value": 10.0}, "contract_size x tick_size"),   # 100 x 0.01 = 1.0
    ({"trade_tick_value_loss": 0.5}, "contract_size x tick_size"),
    ({"trade_stops_level": -1}, "negative stops"),
])
def test_invalid_contract_spec_refused(override, msg):
    with pytest.raises(MT5Unavailable, match=re.escape(msg)):
        conn(spec_overrides=override).validated_symbol_spec("XAUUSD", "USD")


def test_trade_disabled_and_wrong_currency_refused():
    with pytest.raises(MT5Unavailable, match="trading disabled"):
        conn(trade_mode=0).validated_symbol_spec("XAUUSD", "USD")
    with pytest.raises(MT5Unavailable, match="not XAU/USD"):
        conn(symbol_currencies={"XAUUSD": ("XAU", "EUR")}).symbol_spec("XAUUSD")


def test_incomplete_symbol_info_refused():
    fake = FakeMT5()
    orig = fake.symbol_info
    fake.symbol_info = lambda n: (lambda ns: (delattr(ns, "trade_tick_value"), ns)[1])(orig(n))
    c = MT5Connector(fake)
    c.connect()
    with pytest.raises(MT5Unavailable, match="incomplete"):
        c.symbol_spec("XAUUSD")


def test_tick_value_crosscheck_skipped_for_other_account_currency():
    # EUR account: tick value is converted, so no USD cross-check applies.
    s = conn(spec_overrides={"trade_tick_value": 0.92, "trade_tick_value_loss": 0.92})
    assert s.validated_symbol_spec("XAUUSD", "EUR").tick_value == 0.92


# ---------- ticks ----------

def test_tick_read():
    t = conn().last_tick("XAUUSD")
    assert (t.bid, t.ask, t.time_msc) == (2650.10, 2650.35, T0)


@pytest.mark.parametrize("override,msg", [
    ({"bid": 0.0}, "bid/ask invalid"), ({"ask": float("nan")}, "bid/ask invalid"),
    ({"bid": 2651.0, "ask": 2650.0}, "crossed"), ({"time_msc": 0}, "tick time invalid"),
])
def test_bad_ticks_refused(override, msg):
    with pytest.raises(MT5Unavailable, match=msg):
        conn(tick_overrides=override).last_tick("XAUUSD")


def test_missing_tick():
    fake = FakeMT5()
    fake.symbol_info_tick = lambda n: None
    c = MT5Connector(fake)
    c.connect()
    with pytest.raises(MT5Unavailable, match="no tick"):
        c.last_tick("XAUUSD")


def test_tick_freshness_uses_server_offset():
    # Server clock = UTC+2h: a tick written "2 hours ahead" is actually 3 seconds old.
    server_ms = T0 + 2 * 3600_000
    t = conn(tick_time_msc=server_ms).last_tick("XAUUSD")
    now = T0 + 3000
    assert estimate_server_utc_offset_s(t.time_msc, now) == 7200
    assert math.isclose(tick_age_s(t, now, 7200), 3.0)


def test_offset_estimate_rejects_absurd_values():
    with pytest.raises(MT5Unavailable):
        estimate_server_utc_offset_s(T0 + 20 * 3600_000, T0)


def _health(tick_ms, now_ms, offset):
    raw = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    raw["account"]["expected_server"], raw["account"]["expected_login"] = "FTMO-Demo", 123456
    c = conn(tick_time_msc=tick_ms)
    return evaluate_health(cfg=parse_risk_config(raw), terminal_connected=True,
                           account=c.account(), spec=c.symbol_spec("XAUUSD"),
                           tick=c.last_tick("XAUUSD"), now_ms=now_ms, db_ok=True,
                           server_utc_offset_s=offset)


def test_health_tick_freshness_server_clock():
    server_tick = T0 + 7200_000
    assert _health(server_tick, T0 + 2000, 7200).state is HealthState.OK
    # Same tick read as if it were UTC would look 2h in the future: must block.
    assert _health(server_tick, T0 + 2000, 0).checks["tick_fresh"] is False
    # Stale (90 s) blocks.
    assert _health(server_tick, T0 + 90_000, 7200).checks["tick_fresh"] is False
    # Unknown offset blocks.
    rep = _health(server_tick, T0 + 2000, None)
    assert rep.state is HealthState.BLOCKED and rep.checks["server_offset_known"] is False


def test_detect_exit_code_nonzero_when_symbol_missing(monkeypatch, tmp_path):
    from titan import detect
    monkeypatch.setattr(detect, "MT5Connector", lambda: MT5Connector(FakeMT5(symbols=("EURUSD",))))
    monkeypatch.setattr(detect, "REPO", tmp_path)
    rc = detect.main(["--config", str(CFG_PATH), "--db", str(tmp_path / "t.db")])
    assert rc == 2


def test_detect_exit_code_zero_when_everything_read(monkeypatch, tmp_path):
    from titan import detect
    import time
    fresh = int(time.time() * 1000) + 7200_000          # server clock UTC+2
    monkeypatch.setattr(detect, "MT5Connector", lambda: MT5Connector(FakeMT5(tick_time_msc=fresh)))
    monkeypatch.setattr(detect, "REPO", tmp_path)
    assert detect.main(["--config", str(CFG_PATH), "--db", str(tmp_path / "t.db")]) == 0


# ---------- XAUUSD.sim style symbols (decision 2026-12-15: only when named explicitly) ----------

# Shape of OANDA-Demo-1 "XAUUSD.sim" as seen on Omar's FTMO trial terminal (2026-12-15).
SIM_SPEC = {"description": "Simulated Trading - Rolling Gold", "path": "Sim\\Metals\\XAUUSD.sim",
            "currency_margin": "USD", "trade_calc_mode": 2}
SIM = dict(symbols=("XAUUSD.sim", "US100.sim"), symbol_currencies={"XAUUSD.sim": ("USD", "USD"),
                                                                   "US100.sim": ("USD", "USD")},
           spec_overrides=SIM_SPEC)


def sim(**over):
    kw = dict(SIM)
    kw["spec_overrides"] = dict(SIM_SPEC, **over)
    c = conn(**kw)
    c.find_gold_symbol("XAUUSD.sim")
    return c


def test_usd_base_gold_never_auto_detected():
    with pytest.raises(MT5Unavailable, match="no XAUUSD"):
        conn(**SIM).find_gold_symbol()


def test_usd_base_gold_accepted_when_named_and_still_validated():
    c = conn(**SIM)
    assert c.find_gold_symbol("XAUUSD.sim") == "XAUUSD.sim"
    s = c.validated_symbol_spec("XAUUSD.sim", "USD")
    assert s.usd_base_explicit and s.currency_base == "USD"
    # tick value cross-check still applies
    c2 = sim(trade_tick_value=10.0)
    with pytest.raises(MT5Unavailable, match="contract_size x tick_size"):
        c2.validated_symbol_spec("XAUUSD.sim", "USD")


def test_usd_base_exception_is_narrow():
    c = conn(**SIM)
    with pytest.raises(MT5Unavailable):
        c.find_gold_symbol("US100.sim")                     # not gold-named
    with pytest.raises(MT5Unavailable, match="not XAU/USD"):
        conn(**SIM).symbol_spec("XAUUSD.sim")               # not named via find_gold_symbol
    eur = conn(symbols=("XAUUSD.sim",), symbol_currencies={"XAUUSD.sim": ("USD", "EUR")})
    with pytest.raises(MT5Unavailable):
        eur.find_gold_symbol("XAUUSD.sim")                  # profit currency must be USD


def test_valid_xauusd_sim_accepted_and_logged(caplog):
    caplog.set_level("INFO", logger="titan.data.mt5")
    s = sim().validated_symbol_spec("XAUUSD.sim", "USD")
    assert (s.contract_size, s.tick_size, s.tick_value, s.digits) == (100.0, 0.01, 1.0, 2)
    assert s.calc_mode == 2 and s.currency_margin == "USD" and s.usd_base_explicit
    rec = [r for r in caplog.records if "ACCEPTED" in r.getMessage()][-1]
    assert rec.data["basis"].startswith("explicit name") and rec.data["spec"]["name"] == "XAUUSD.sim"
    assert any("compatibility exception" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("over,msg", [
    ({"trade_contract_size": 1.0}, "is not 100 oz"),
    ({"trade_contract_size": 1.0, "trade_tick_value": 0.01, "trade_tick_value_loss": 0.01},
     "is not 100 oz"),                                         # self-consistent but not 100 oz
    ({"trade_tick_size": 0.05}, "contract_size x tick_size"),
    ({"digits": 3}, "inconsistent with digits"),
    ({"volume_step": 0.03}, "not a multiple of volume_step"),
    ({"volume_max": 0.0}, "volume_max"),
    ({"trade_calc_mode": 1}, "unsupported calculation mode"),  # FUTURES
    ({"trade_calc_mode": 32}, "unsupported calculation mode"), # exchange stocks
    ({"currency_margin": "EUR"}, "neither XAU nor USD"),
    ({"description": "Simulated Trading - Rolling Index", "path": "Sim\\Indices\\X"},
     "don't identify the symbol as gold"),
])
def test_xauusd_sim_bad_specs_rejected_and_logged(over, msg, caplog):
    caplog.set_level("INFO", logger="titan.data.mt5")
    with pytest.raises(MT5Unavailable, match=re.escape(msg)):
        sim(**over).validated_symbol_spec("XAUUSD.sim", "USD")
    rec = [r for r in caplog.records if "REJECTED" in r.getMessage()][-1]
    assert any(msg in reason for reason in rec.data["reasons"])


@pytest.mark.parametrize("over,msg", [
    ({"trade_tick_value": None}, "incomplete"),
    ({"trade_tick_value_loss": None}, "incomplete"),
    ({"trade_tick_value": 0.0}, "tick_value"),
    ({"trade_tick_value": float("nan")}, "tick_value"),
    ({"trade_calc_mode": None}, "calculation mode not reported"),
    ({"currency_margin": ""}, "margin currency not reported"),
])
def test_xauusd_sim_missing_values_fail_closed(over, msg):
    with pytest.raises(MT5Unavailable, match=msg):
        sim(**over).validated_symbol_spec("XAUUSD.sim", "USD")


def test_missing_values_also_block_health():
    raw = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    raw["account"]["expected_server"], raw["account"]["expected_login"] = "FTMO-Demo", 123456
    c = sim(trade_calc_mode=None)
    rep = evaluate_health(cfg=parse_risk_config(raw), terminal_connected=True, account=c.account(),
                          spec=c.symbol_spec("XAUUSD.sim"), tick=c.last_tick("XAUUSD.sim"),
                          now_ms=T0 + 1000, db_ok=True, server_utc_offset_s=0)
    assert rep.state is HealthState.BLOCKED and rep.checks["symbol_spec"] is False


def test_sim_symbols_ambiguity_and_no_name_similarity():
    two = dict(SIM, symbols=("XAUUSD.sim", "XAUUSD.sim2"),
               symbol_currencies={"XAUUSD.sim": ("USD", "USD"), "XAUUSD.sim2": ("USD", "USD")})
    with pytest.raises(MT5Unavailable):
        conn(**two).find_gold_symbol()              # never auto-picked, even if only lookalikes
    c = conn(**two)
    assert c.find_gold_symbol("XAUUSD.sim") == "XAUUSD.sim"
    with pytest.raises(MT5Unavailable, match="not XAU/USD"):
        c.symbol_spec("XAUUSD.sim2")                # the exception covers only the named symbol
    # A standard XAU/USD symbol next to a .sim one: auto-detect takes only the standard one.
    mixed = dict(SIM, symbols=("XAUUSD", "XAUUSD.sim"),
                 symbol_currencies={"XAUUSD.sim": ("USD", "USD")}, spec_overrides={})
    assert conn(**mixed).find_gold_symbol() == "XAUUSD"
    # Lookalike names that aren't XAUUSD-named can't use the exception.
    for name in ("GOLD.sim", "XAUEUR.sim", "XAU.sim"):
        alt = dict(SIM, symbols=(name,), symbol_currencies={name: ("USD", "USD")})
        with pytest.raises(MT5Unavailable):
            conn(**alt).find_gold_symbol(name)


def test_standard_symbol_missing_calc_mode_also_fails_closed():
    with pytest.raises(MT5Unavailable, match="calculation mode not reported"):
        conn(spec_overrides={"trade_calc_mode": None}).validated_symbol_spec("XAUUSD", "USD")

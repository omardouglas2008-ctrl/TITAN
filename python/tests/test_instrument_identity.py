"""XAUUSD.sim compatibility exception (Omar 2026-12-15): explicit config only, identity pinned,
no weakening of the standard checks. Plus account-identity checks."""
import copy
import json
import re
from pathlib import Path

import pytest

from fake_mt5 import FakeMT5
from titan.common.config import ConfigError, parse_risk_config
from titan.common.health import evaluate_health
from titan.common.models import PINNED_SPEC_KEYS, HealthState
from titan.data.mt5_connector import AmbiguousSymbol, MT5Connector, MT5Unavailable

CFG_PATH = Path(__file__).resolve().parents[2] / "config" / "ftmo_2step_swing_100k.json"
BASE = json.loads(CFG_PATH.read_text(encoding="utf-8"))
T0 = 1_765_620_000_000

# XAUUSD.sim exactly as read from Omar's OANDA terminal (OANDA-Demo-1) on 2026-12-15.
SIM_INFO = {"description": "Simulated Trading - Rolling Gold",
            "path": "OANDA Simulation Trading\\Simulated Trading - Rolling Commodities\\XAUUSD.sim",
            "currency_margin": "USD", "trade_calc_mode": 4, "digits": 3, "point": 0.001,
            "trade_tick_size": 0.001, "trade_tick_value": 0.1, "trade_tick_value_loss": 0.1,
            "trade_contract_size": 100.0, "volume_min": 0.01, "volume_step": 0.01,
            "volume_max": 10.0}
PIN = {"name": "XAUUSD.sim", "description": SIM_INFO["description"], "path": SIM_INFO["path"],
       "currency_base": "USD", "currency_profit": "USD", "currency_margin": "USD", "calc_mode": 4,
       "contract_size": 100.0, "digits": 3, "point": 0.001, "tick_size": 0.001,
       "volume_min": 0.01, "volume_step": 0.01, "volume_max": 10.0}
assert set(PIN) == PINNED_SPEC_KEYS


def cfg(*, symbol="XAUUSD.sim", allow=True, pin=PIN, account=True, offset=7200, capital=None):
    raw = copy.deepcopy(BASE)
    raw.pop("verification")  # generic health mechanics; the new-account sign-off gate is tested in test_100k_profile.py
    raw["instrument"].update(symbol=symbol, allow_usd_base_currency=allow,
                             expected_spec=copy.deepcopy(pin))
    if account:
        raw["account"].update(expected_server="OANDA-Demo-1", expected_login=123456,
                              identity_verified_by="test", identity_source="fixture",
                              server_utc_offset_s=offset)
    if capital is not None:
        raw["ftmo"]["initial_capital"] = capital
    return parse_risk_config(raw)


def sim_fake(names=("XAUUSD.sim", "US100.sim"), **over):
    info = dict(SIM_INFO, **over)
    cur = {n: ("USD", "USD") for n in names}
    return FakeMT5(symbols=names, symbol_currencies=cur, spec_overrides=info, server="OANDA-Demo-1",
                   tick_time_msc=T0 + 7200_000)


def connect(fake):
    c = MT5Connector(fake)
    c.connect()
    return c


def accept(fake, c=None, pin=PIN):
    """The path titan.detect takes for a configured USD-base symbol."""
    c = c or connect(fake)
    name = c.find_gold_symbol("XAUUSD.sim", allow_usd_base=True)
    return c.validated_symbol_spec(name, "USD", pin)


# ---------- valid, explicitly configured ----------

def test_valid_configured_xauusd_sim_accepted_and_logged(caplog):
    caplog.set_level("INFO", logger="titan.data.mt5")
    spec = accept(sim_fake())
    assert spec.usd_base_explicit and spec.calc_mode == 4 and spec.tick_value == 0.1
    rec = [r for r in caplog.records if "ACCEPTED" in r.getMessage()][-1]
    assert rec.data["basis"].startswith("explicit name") and rec.data["reasons"] == []
    assert rec.data["spec"]["description"] == SIM_INFO["description"]


def test_health_ok_only_with_everything_confirmed():
    c = connect(sim_fake())
    acc = c.account()
    acc = acc.__class__(**{**acc.__dict__, "balance": 100000.0, "login": 123456})
    spec = c.symbol_spec(c.find_gold_symbol("XAUUSD.sim", allow_usd_base=True))
    rep = evaluate_health(cfg=cfg(), terminal_connected=True, account=acc, spec=spec,
                          tick=c.last_tick("XAUUSD.sim"), now_ms=T0 + 2000, db_ok=True)
    assert rep.state is HealthState.OK, rep.reasons


# ---------- never implicit ----------

def test_not_accepted_by_name_alone():
    c = connect(sim_fake())
    with pytest.raises(MT5Unavailable, match="no XAUUSD"):
        c.find_gold_symbol()                                   # auto-detect
    with pytest.raises(MT5Unavailable, match="accepted only when config"):
        c.find_gold_symbol("XAUUSD.sim")                       # --symbol without config


def test_not_accepted_without_pinned_identity():
    c = connect(sim_fake())
    c.find_gold_symbol("XAUUSD.sim", allow_usd_base=True)
    with pytest.raises(MT5Unavailable, match="identity not pinned"):
        c.validated_symbol_spec("XAUUSD.sim", "USD", None)


@pytest.mark.parametrize("names", [("XAUUSD.sim", "XAUUSD.sim2"), ("XAUUSD.sim", "XAUUSD.SIM")])
def test_ambiguous_lookalikes(names):
    c = connect(sim_fake(names=names))
    with pytest.raises(MT5Unavailable):
        c.find_gold_symbol()
    assert c.find_gold_symbol("XAUUSD.sim", allow_usd_base=True) == "XAUUSD.sim"
    other = names[1]
    with pytest.raises(MT5Unavailable, match="not XAU/USD"):
        c.symbol_spec(other)                                   # exception covers only the named one


def test_ambiguous_standard_symbols_still_refused():
    with pytest.raises(AmbiguousSymbol):
        connect(FakeMT5(symbols=("XAUUSD", "XAUUSD.r"))).find_gold_symbol()


@pytest.mark.parametrize("name", ["GOLD.sim", "XAUEUR.sim", "XAU.sim", "US100.sim"])
def test_non_xauusd_names_cannot_use_exception(name):
    c = connect(sim_fake(names=(name,)))
    with pytest.raises(MT5Unavailable):
        c.find_gold_symbol(name, allow_usd_base=True)


# ---------- invalid / incorrect contract values ----------

@pytest.mark.parametrize("over,msg", [
    ({"trade_contract_size": 1.0, "trade_tick_value": 0.001, "trade_tick_value_loss": 0.001},
     "is not 100 oz"),
    ({"trade_contract_size": 10.0}, "contract_size x tick_size"),
    ({"trade_tick_value": 1.0}, "contract_size x tick_size"),
    ({"trade_tick_size": 0.01}, "contract_size x tick_size"),
    ({"digits": 2}, "inconsistent with digits"),
    ({"volume_step": 0.03}, "not a multiple of volume_step"),
    ({"volume_max": 0.001}, "volume_max < volume_min"),
    ({"trade_calc_mode": 1}, "unsupported calculation mode"),
    ({"trade_calc_mode": 32}, "unsupported calculation mode"),
    ({"currency_margin": "EUR"}, "neither XAU nor USD"),
    ({"description": "Simulated Trading - Rolling Index", "path": "Sim\\Indices\\X"},
     "don't identify the symbol as gold"),
])
def test_incorrect_specs_rejected(over, msg, caplog):
    caplog.set_level("INFO", logger="titan.data.mt5")
    with pytest.raises(MT5Unavailable, match=re.escape(msg)):
        accept(sim_fake(**over))
    rec = [r for r in caplog.records if "REJECTED" in r.getMessage()][-1]
    assert any(msg in reason for reason in rec.data["reasons"])


@pytest.mark.parametrize("over", [
    {"volume_max": 50.0}, {"trade_calc_mode": 2}, {"path": "Other\\XAUUSD.sim"},
])
def test_spec_drift_from_pinned_identity_rejected(over):
    # Values that would pass generic checks but differ from what Omar verified.
    with pytest.raises(MT5Unavailable, match="differs from pinned"):
        accept(sim_fake(**over))


@pytest.mark.parametrize("over,msg", [
    ({"trade_tick_value": None}, "incomplete"),
    ({"trade_tick_value_loss": None}, "incomplete"),
    ({"trade_tick_value": 0.0}, "tick_value"),
    ({"trade_tick_value": float("nan")}, "tick_value"),
    ({"trade_calc_mode": None}, "calculation mode not reported"),
    ({"currency_margin": ""}, "margin currency not reported"),
    ({"description": "", "path": ""}, "don't identify the symbol as gold"),
])
def test_missing_metadata_fails_closed(over, msg):
    with pytest.raises(MT5Unavailable, match=msg):
        accept(sim_fake(**over))


def test_standard_symbol_also_needs_calc_mode():
    c = connect(FakeMT5(spec_overrides={"trade_calc_mode": None}))
    with pytest.raises(MT5Unavailable, match="calculation mode not reported"):
        c.validated_symbol_spec("XAUUSD", "USD")


def test_health_blocks_configured_symbol_with_drifted_spec():
    c = connect(sim_fake(volume_max=50.0))
    spec = c.symbol_spec(c.find_gold_symbol("XAUUSD.sim", allow_usd_base=True))
    acc = c.account()
    acc = acc.__class__(**{**acc.__dict__, "balance": 100000.0, "login": 123456})
    rep = evaluate_health(cfg=cfg(), terminal_connected=True, account=acc, spec=spec,
                          tick=c.last_tick("XAUUSD.sim"), now_ms=T0 + 2000, db_ok=True)
    assert rep.state is HealthState.BLOCKED and rep.checks["symbol_spec"] is False


# ---------- config validation of the exception ----------

@pytest.mark.parametrize("kw,msg", [
    (dict(pin=None), "pinned expected_spec"),
    (dict(symbol="XAUUSD.r", pin={**PIN, "name": "XAUUSD.r", "currency_base": "XAU"}), "must be USD"),
    (dict(symbol="GOLD.sim", pin={**PIN, "name": "GOLD.sim"}), "XAUUSD-named"),
    (dict(pin={**PIN, "name": "XAUUSD.x"}), "must equal instrument.symbol"),
    (dict(pin={k: v for k, v in PIN.items() if k != "path"}), "must contain exactly"),
    (dict(pin={**PIN, "extra": 1}), "must contain exactly"),
])
def test_config_rejects_incomplete_exception(kw, msg):
    with pytest.raises(ConfigError, match=msg):
        cfg(**kw)


def test_shipped_config_has_no_exception_enabled():
    c = parse_risk_config(BASE)
    assert c.instrument_symbol is None and c.instrument_allow_usd_base is False
    assert c.instrument_expected_spec is None and c.live_trading_enabled is False


# ---------- account identity ----------

def test_unverified_account_never_treated_as_ftmo():
    c = connect(sim_fake())
    rep = evaluate_health(cfg=parse_risk_config(BASE), terminal_connected=True, account=c.account(),
                          spec=None, tick=None, now_ms=T0, db_ok=True)
    assert rep.checks["server_confirmed"] is False and rep.state is HealthState.BLOCKED


@pytest.mark.parametrize("acct", [
    {"expected_server": "FTMO-Demo", "expected_login": None},
    {"expected_server": "FTMO-Demo", "expected_login": 1, "identity_verified_by": None},
    {"expected_server": "FTMO-Demo", "expected_login": 1, "identity_verified_by": "Omar",
     "identity_source": None},
    {"expected_server": "FTMO-Demo", "expected_login": "123", "identity_verified_by": "Omar",
     "identity_source": "x"},
    {"identity_verified_by": "Omar"},
    {"server_utc_offset_s": 3601},
    {"server_utc_offset_s": 20 * 3600},
])
def test_config_rejects_half_confirmed_account(acct):
    raw = copy.deepcopy(BASE)
    raw["account"].update(acct)
    with pytest.raises(ConfigError):
        parse_risk_config(raw)


def test_wrong_size_account_blocked():
    # A confirmed login on a $10k account under the $100k profile must not pass.
    c = connect(sim_fake())
    acc = c.account()
    acc = acc.__class__(**{**acc.__dict__, "balance": 9578.04, "login": 123456})
    rep = evaluate_health(cfg=cfg(), terminal_connected=True, account=acc, spec=None, tick=None,
                          now_ms=T0, db_ok=True)
    assert rep.checks["account_size_matches"] is False


def test_live_trading_cannot_be_enabled():
    raw = copy.deepcopy(BASE)
    raw["live_trading_enabled"] = True
    with pytest.raises(ConfigError, match="live_trading_enabled"):
        parse_risk_config(raw)


def test_no_credentials_in_config_or_code():
    keys = re.compile(r'"(password|passwd|pwd|api_key|secret|token)"\s*:', re.I)
    assert not keys.search(CFG_PATH.read_text(encoding="utf-8"))

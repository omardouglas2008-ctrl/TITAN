import copy
import json
from pathlib import Path

import pytest

from titan.common.config import ConfigError, load_risk_config, parse_risk_config

CFG_PATH = Path(__file__).resolve().parents[2] / "config" / "ftmo_2step_swing_100k.json"


@pytest.fixture
def raw():
    return json.loads(CFG_PATH.read_text(encoding="utf-8"))


def test_shipped_config_is_valid():
    cfg = load_risk_config(CFG_PATH)
    assert cfg.total_loss_floor == pytest.approx(90_000)
    assert cfg.internal_total_floor == pytest.approx(93_000)
    assert cfg.internal_total_floor > cfg.total_loss_floor


def test_daily_floor_uses_initial_capital_not_balance():
    cfg = load_risk_config(CFG_PATH)
    # After a profitable day the floor moves up with balance but the width stays 5% of 100k.
    assert cfg.daily_floor(104_000) == pytest.approx(99_000)
    assert cfg.internal_daily_floor(104_000) == pytest.approx(101_000)


@pytest.mark.parametrize("section,key,value", [
    ("internal", "daily_loss_stop_pct", 5.0),        # not stricter than FTMO
    ("internal", "total_loss_stop_pct", 12.0),       # looser than FTMO
    ("internal", "risk_per_trade_max_pct", 1.0),     # above 0.50% ceiling
    ("internal", "risk_per_trade_max_pct", 0.60),    # above validated max
    ("internal", "risk_per_trade_validated_max_pct", 0.75),
    ("internal", "max_open_risk_ceiling_pct", 1.5),  # above 1.00% absolute ceiling
    ("internal", "max_open_risk_pct", 0.20),         # can't hold one max-risk trade
    ("internal", "weekend_holding", "ALWAYS"),
    ("internal", "weekend_gap_allowance_points", -5),
    ("internal", "risk_per_trade_min_pct", 0.05),    # below 0.10% floor
    ("internal", "max_open_risk_pct", 3.5),          # above ceiling
    ("internal", "ai_outage_policy", "TRADE_ANYWAY"),
    ("internal", "ai_outage_policy", "DETERMINISTIC_MIN_RISK"),
    ("internal", "max_open_positions", 0),
    ("ftmo", "max_daily_loss_pct_of_initial", 12.0), # daily > total
])
def test_unsafe_configs_are_rejected(raw, section, key, value):
    bad = copy.deepcopy(raw)
    bad[section][key] = value
    with pytest.raises(ConfigError):
        parse_risk_config(bad)


def test_missing_field_is_rejected(raw):
    bad = copy.deepcopy(raw)
    del bad["internal"]["daily_loss_stop_pct"]
    with pytest.raises(ConfigError):
        parse_risk_config(bad)


def test_omar_approved_limits():
    cfg = load_risk_config(CFG_PATH)
    assert cfg.risk_min_pct == 0.10
    assert cfg.risk_cap_pct(strategy_validated=False) == 0.25
    assert cfg.risk_cap_pct(strategy_validated=True) == 0.50
    assert cfg.max_open_risk_pct == 0.50
    assert cfg.max_open_risk_ceiling_pct == 1.00
    assert cfg.max_open_positions == 2


def test_weekend_holding_blocked_until_gap_risk_measured(raw):
    assert load_risk_config(CFG_PATH).weekend_holding_possible is False
    measured = copy.deepcopy(raw)
    measured["internal"]["weekend_gap_allowance_points"] = 1500
    assert parse_risk_config(measured).weekend_holding_possible is True


def test_live_trading_disabled_and_server_unconfirmed():
    cfg = load_risk_config(CFG_PATH)
    assert cfg.live_trading_enabled is False
    assert cfg.expected_server is None and cfg.expected_login is None


def test_live_flag_must_be_boolean(raw):
    bad = copy.deepcopy(raw)
    bad["live_trading_enabled"] = "yes"
    with pytest.raises(ConfigError):
        parse_risk_config(bad)

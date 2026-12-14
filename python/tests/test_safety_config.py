import copy
import json
from pathlib import Path

import pytest

from titan.common.config import ConfigError, parse_risk_config

CFG = json.loads((Path(__file__).resolve().parents[2] / "config" / "ftmo_2step_swing_100k.json")
                 .read_text(encoding="utf-8"))


def test_shipped_safety_config_valid_and_suspension_inactive():
    parse_risk_config(CFG)
    assert CFG["safety"]["strategy_health"]["active"] is False   # until Omar approves thresholds


@pytest.mark.parametrize("path,value", [
    (("ownership", "touch_unverified"), True),
    (("ownership", "require_journal_record"), False),
    (("kill_switch", "persistent"), False),
    (("kill_switch", "manual_modes"), ["KILL"]),
    (("kill_switch", "default_mode"), "ENTRY_BLOCK"),
    (("calendar", "fallback"), "TIME_WINDOWS"),
    (("calendar", "close_positions_for_news"), True),
    (("calendar", "high_impact_pre_min"), 15),
    (("calendar", "tier1_post_min"), 30),
    (("calendar", "tier1_events"), ["FOMC", "NFP"]),
    (("calendar", "max_staleness_hours"), 48),
    (("alerts", "channels"), ["push"]),
    (("alerts", "dedupe_cooldown_minutes"), 0),
    (("alerts", "types"), ["RISK_VIOLATION"]),
    (("strategy_health", "reactivation_requires"), ["RETEST_PASSED"]),
    (("strategy_health", "active"), "yes"),
])
def test_omar_decisions_cannot_be_weakened(path, value):
    bad = copy.deepcopy(CFG)
    bad["safety"][path[0]][path[1]] = value
    with pytest.raises(ConfigError):
        parse_risk_config(bad)


def test_missing_safety_section_rejected():
    bad = copy.deepcopy(CFG)
    del bad["safety"]
    with pytest.raises(ConfigError):
        parse_risk_config(bad)

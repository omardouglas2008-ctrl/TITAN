import ast
import copy
import json
from pathlib import Path

import pytest

from titan.common.config import ConfigError, parse_risk_config
from titan.research.payout import estimated_payout, required_gross_profit, summarize
from titan.storage import db as dbmod

ROOT = Path(__file__).resolve().parents[2]
CFG = json.loads((ROOT / "config" / "ftmo_2step_swing_100k.json").read_text(encoding="utf-8"))


def test_omar_planning_numbers():
    assert required_gross_profit(1000, 0.80) == 1250.00
    assert required_gross_profit(1000, 0.90) == 1111.12   # rounded up, so 90% >= $1,000
    assert estimated_payout(1111.12, 0.90) >= 1000.00


def test_losing_period_pays_nothing():
    assert estimated_payout(-800, 0.80) == 0.0


@pytest.mark.parametrize("ratio", [0, -0.5, 1.2])
def test_bad_ratio_rejected(ratio):
    with pytest.raises(ValueError):
        required_gross_profit(1000, ratio)


def test_summary_keeps_gross_estimate_actual_separate():
    s = summarize([
        {"gross_profit_usd": 1300, "estimated_payout_usd": 1040, "actual_payout_usd": 1040},
        {"gross_profit_usd": -400, "estimated_payout_usd": 0, "actual_payout_usd": None},
        {"gross_profit_usd": 600, "estimated_payout_usd": 480, "actual_payout_usd": None},
    ], target_payout=1000)
    assert (s.periods, s.profitable_periods, s.target_met_periods) == (3, 2, 1)
    assert (s.total_gross, s.total_estimated, s.total_actual) == (1500, 1520, 1040)


def test_config_rejects_payout_driving_trading():
    bad = copy.deepcopy(CFG)
    bad["payout_planning"]["influences_trading"] = True
    with pytest.raises(ConfigError):
        parse_risk_config(bad)


def test_reward_periods_table_exists(tmp_path):
    conn = dbmod.connect(tmp_path / "t.db")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(reward_periods)")}
    assert {"gross_profit_usd", "reward_ratio", "estimated_payout_usd", "actual_payout_usd",
            "fee_reserve_usd"} <= cols


# Packages that make trading decisions must never import payout planning.
TRADING_PACKAGES = ["regime", "agents", "bridge", "common", "data"]


def test_trading_code_never_imports_payout_module():
    offenders = []
    for pkg in TRADING_PACKAGES:
        for f in (ROOT / "python" / "titan" / pkg).rglob("*.py"):
            tree = ast.parse(f.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                elif isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                if any("payout" in n for n in names):
                    offenders.append(str(f))
    assert offenders == []
    mql = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "mql5").rglob("*.mq*"))
    assert "payout" not in mql.lower()

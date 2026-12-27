"""The two entry rules Omar approved on 2026-12-16 (G2/G5 in the plan), Python side.

Shared cases: tests/fixtures/entry_rule_cases.json; TITAN_UnitTests.mq5 runs the same cases
against mql5/Include/TITAN/Risk/EntryRules.mqh on Omar's PC.
"""
from __future__ import annotations

import ast
import json
import re
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from titan import codegen
from titan.common import entry_rules
from titan.common.entry_rules import (LOSS_STREAK_LIMIT, ClosedResult, OpenLeg, add_to_loser_decision,
                                      is_losing_trade, loss_streak_decision)

ROOT = Path(__file__).resolve().parents[2]
CASES = codegen.load_entry_rule_cases()


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


@pytest.mark.parametrize("case", CASES["loss_streak"], ids=[c["label"] for c in CASES["loss_streak"]])
def test_loss_streak_shared_cases(case):
    d = loss_streak_decision([ClosedResult(utc(t), n) for t, n in case["closed"]], utc(case["now_utc"]))
    assert d.allowed is case["allowed"] and d.rule == "LOSS_STREAK"
    assert d.until_utc == (None if case["allowed"] else utc(case["until_utc"]))


@pytest.mark.parametrize("case", CASES["add_to_loser"], ids=[c["label"] for c in CASES["add_to_loser"]])
def test_add_to_loser_shared_cases(case):
    d = add_to_loser_decision(case["symbol"], case["side"], [OpenLeg(**o) for o in case["open"]])
    assert d.allowed is case["allowed"] and d.rule == "NO_ADDING_TO_LOSER"


def test_same_block_as_the_risk_guardian():
    """The stateless rule and the guardian's persistent latch agree at every moment of random histories."""
    from titan.engine import guardian as G
    rng = random.Random(20261222)
    blocked = 0
    for _ in range(400):
        g, closed = G.Guardian(G.Limits(initial_capital=100_000.0)), []
        t = datetime(2026, 3, 27, tzinfo=timezone.utc) + timedelta(minutes=rng.randrange(400_000))
        for _ in range(12):
            t += timedelta(minutes=rng.choice([5, 90, 400, 1500]))
            net = rng.choice([-25.0, -12.5, -0.01, 0.0, 40.0])
            closed.append(ClosedResult(t, net))
            g.on_position_completed(int(t.timestamp()), net)
            for later in (0, 30, 600, 1440):
                now = t + timedelta(minutes=later)
                d = loss_streak_decision(closed, now)
                assert d.allowed is (g.st.streak_latch_until <= now.timestamp())
                if not d.allowed:
                    assert d.until_utc.timestamp() == g.st.streak_latch_until
                    blocked += 1
    assert blocked > 500


def test_fixture_covers_the_edges():
    labels = " ".join(c["label"] for c in CASES["loss_streak"])
    for word in ("still blocked", "break-even", "yesterday", "third loss", "23:10", "summer", "spring-forward"):
        assert word in labels
    assert sum(not c["allowed"] for c in CASES["add_to_loser"]) >= 5


def test_losing_threshold_is_one_cent():
    assert is_losing_trade(-0.01) and not is_losing_trade(0.0) and not is_losing_trade(-0.004)


def test_nan_position_counts_as_losing():
    leg = OpenLeg("XAUUSD.sim", "BUY", 2650.0, float("nan"), 0.0)
    assert add_to_loser_decision("XAUUSD.sim", "BUY", [leg]).allowed is False


def test_rules_are_constants_shared_with_the_ea():
    mqh = (ROOT / "mql5" / "Include" / "TITAN" / "Risk" / "EntryRules.mqh").read_text(encoding="utf-8")
    assert int(re.search(r"#define TITAN_LOSS_STREAK_LIMIT\s+(\d+)", mqh).group(1)) == LOSS_STREAK_LIMIT == 2
    assert float(re.search(r"#define TITAN_HALF_CENT\s+([\d.]+)", mqh).group(1)) == entry_rules.HALF_CENT
    # No input, global or config switch can turn them off.
    assert "input " not in mqh and "extern " not in mqh


def test_rules_ignore_targets_days_and_ai():
    """Deterministic: the only inputs are trades, positions and the clock."""
    tree = ast.parse(Path(entry_rules.__file__).read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported <= {"__future__", "dataclasses", "datetime", "typing", "titan.common.ftmo_time"}
    src = Path(entry_rules.__file__).read_text(encoding="utf-8").lower()
    for word in ("target", "evaluation", "anthropic", "openai", "claude", "random"):
        assert word not in src.split('"""', 2)[2], word    # code after the module docstring


def test_not_wired_to_any_order_path():
    """The dry-run engine uses the rules to report blocks; nothing that uses them can send an
    order (test_repo_hygiene.py proves no send call exists; the flag below says so in the build)."""
    users = [p for p in (ROOT / "python" / "titan").rglob("*.py")
             if "entry_rules" in p.read_text(encoding="utf-8") and p.name != "entry_rules.py"]
    assert [p.name for p in users] == []
    mql_users = [p.name for p in (ROOT / "mql5").rglob("*.mq*")
                 if "EntryRules.mqh" in p.read_text(encoding="utf-8")]
    assert sorted(mql_users) == ["Engine.mqh", "TITAN_UnitTests.mq5"]
    plan = (ROOT / "mql5/Include/TITAN/Execution/OrderPlan.mqh").read_text(encoding="utf-8")
    assert "#define TITAN_SENDING_BUILT false" in plan


def test_generated_entry_rule_cases_are_up_to_date():
    assert codegen.ENTRY_RULE_FILE not in codegen.stale_files()
    text = codegen.ENTRY_RULE_FILE.read_text(encoding="utf-8")
    assert f"TitanStreakCaseCount(void) {{ return({len(CASES['loss_streak'])}); }}" in text
    assert "D'2026.12.17 23:00:00'" in text


def test_mql_datetime_needs_utc():
    assert codegen.mql_datetime("2027-03-28T22:00:00Z") == "D'2027.03.28 22:00:00'"
    with pytest.raises(codegen.CodegenError):
        codegen.mql_datetime("2027-03-28T22:00:00")
    with pytest.raises(codegen.CodegenError):
        codegen.mql_datetime("2027-03-28T22:00:00.5Z")


def test_blocked_case_without_until_is_refused(tmp_path):
    raw = json.loads(codegen.ENTRY_RULE_FIXTURE.read_text(encoding="utf-8"))
    raw["loss_streak"][2].pop("until_utc")
    f = tmp_path / "rules.json"
    f.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(codegen.CodegenError, match="until_utc"):
        codegen.load_entry_rule_cases(f)

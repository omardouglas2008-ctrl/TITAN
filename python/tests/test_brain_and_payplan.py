import ast
import random
from pathlib import Path

import pytest

from titan.brain.drift import PageHinkley
from titan.brain.evidence import Cell, estimate
from titan.brain.weights import decide, target_weight
from titan.research.payplan_sim import Edge, Plan, run_once, simulate

ROOT = Path(__file__).resolve().parents[2]


def _cell(results):
    c = Cell()
    for r in results:
        c.add(r)
    return c


def test_welford_matches_statistics():
    import statistics
    xs = [1.5, -1, -1, 2.0, -1, 0.5]
    c = _cell(xs)
    assert c.mean == pytest.approx(statistics.mean(xs))
    assert c.sd == pytest.approx(statistics.stdev(xs))


def test_non_finite_result_rejected():
    with pytest.raises(ValueError):
        Cell().add(float("nan"))


def test_lucky_small_sample_earns_no_weight():
    est = estimate(_cell([2.0] * 10))          # 10 straight winners
    assert est.status == "INSUFFICIENT"
    assert target_weight(est) == 0.0


def test_large_real_edge_earns_weight_but_no_edge_does_not():
    rng = random.Random(1)
    good = _cell([1.8 if rng.random() < 0.48 else -1.0 for _ in range(400)])
    flat = _cell([1.5 if rng.random() < 0.40 else -1.0 for _ in range(400)])
    assert estimate(good).status == "EDGE" and target_weight(estimate(good)) > 0
    assert estimate(flat).status == "NO_EDGE" and target_weight(estimate(flat)) == 0


def test_decrease_applies_immediately():
    est = estimate(_cell([-1.0, 0.5] * 40))
    d = decide(0.8, est)
    assert d.effective == 0.0 and not d.needs_approval


def test_increase_held_without_approval_and_capped_by_approval():
    rng = random.Random(2)
    est = estimate(_cell([1.8 if rng.random() < 0.5 else -1.0 for _ in range(600)]))
    tgt = target_weight(est)
    assert tgt > 0.3
    held = decide(0.1, est)
    assert held.effective == 0.1 and held.needs_approval
    partial = decide(0.1, est, approval_for=0.3)
    assert partial.effective == pytest.approx(0.3)
    full = decide(0.1, est, approval_for=1.0)
    assert full.effective == pytest.approx(tgt) and not full.needs_approval


def test_page_hinkley_calibration():
    """Known-answer: rare false alarms at the expected edge, reliable alarm on decay."""
    fa = det = 0
    for seed in range(200):
        rng = random.Random(seed)
        ok = PageHinkley(expected_mean=0.2)
        s = [ok.add(1.8 if rng.random() < 0.43 else -1.0) for _ in range(200)]  # ~+0.2R
        assert s[5] == "INSUFFICIENT"
        fa += "DRIFT" in s
        bad = PageHinkley(expected_mean=0.2)
        det += "DRIFT" in [bad.add(1.0 if rng.random() < 0.35 else -1.0) for _ in range(200)]
    assert fa / 200 < 0.12
    assert det / 200 > 0.95


def test_brain_never_touches_orders_or_payout():
    bad_words = ("payout", "reserve", "payplan", "order_send", "OrderSend", "MetaTrader5")
    for f in (ROOT / "python" / "titan" / "brain").rglob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            assert not any(w in n for n in names for w in bad_words), f


def test_trading_code_never_imports_payplan():
    for pkg in ["regime", "agents", "bridge", "common", "backtest", "brain"]:
        for f in (ROOT / "python" / "titan" / pkg).rglob("*.py"):
            assert "payplan" not in f.read_text(encoding="utf-8"), f


def test_payplan_deterministic_and_sane():
    e = Edge("t", win_rate=0.48, payoff_r=1.8, trades_per_day=1.0)
    a = simulate(e, Plan(), weeks=52, sims=30, seed=5)
    b = simulate(e, Plan(), weeks=52, sims=30, seed=5)
    assert a == b
    neg = simulate(Edge("n", 0.35, 1.5, 1.0), Plan(), weeks=52, sims=30, seed=5)
    assert neg.no_reward_share == 1.0 and neg.net_per_month_p50 < 0


def test_payplan_fees_counted_and_breach_rebuys():
    r = run_once(Edge("n", 0.30, 1.5, 3.0), Plan(accounts=1), weeks=52, rng=random.Random(0))
    assert r.breaches >= 1
    assert r.fees == pytest.approx(619.0 * (1 + r.breaches), abs=619.0)

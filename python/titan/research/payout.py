"""Reward/payout planning arithmetic (reporting only).

Nothing in this module may be imported by risk, strategy-selection or execution
code: the payout target is a planning figure, never a trading input
(docs/DECISIONS.md, 2026-12-14). A test enforces that import boundary.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal


def _cents_up(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_CEILING)


def required_gross_profit(target_payout: float, reward_ratio: float) -> float:
    """Gross simulated profit needed so that ratio × profit ≥ target (rounded up to the cent)."""
    if not 0 < reward_ratio <= 1:
        raise ValueError("reward_ratio must be in (0, 1]")
    if target_payout < 0:
        raise ValueError("target_payout must be >= 0")
    return float(_cents_up(Decimal(str(target_payout)) / Decimal(str(reward_ratio))))


def estimated_payout(gross_profit: float, reward_ratio: float) -> float:
    """Estimated reward for a period. A losing period pays nothing (no negative payout)."""
    if not 0 < reward_ratio <= 1:
        raise ValueError("reward_ratio must be in (0, 1]")
    g = max(Decimal(str(gross_profit)), Decimal(0))
    return float((g * Decimal(str(reward_ratio))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class PeriodSummary:
    periods: int
    profitable_periods: int
    target_met_periods: int
    total_gross: float
    total_estimated: float
    total_actual: float


def summarize(periods: list[dict], target_payout: float) -> PeriodSummary:
    """Summarise reward periods; gross, estimated and actual stay separate."""
    gross = [float(p.get("gross_profit_usd") or 0.0) for p in periods]
    est = [float(p.get("estimated_payout_usd") or 0.0) for p in periods]
    act = [float(p.get("actual_payout_usd") or 0.0) for p in periods]
    return PeriodSummary(
        periods=len(periods),
        profitable_periods=sum(g > 0 for g in gross),
        target_met_periods=sum(e >= target_payout for e in est),
        total_gross=round(sum(gross), 2),
        total_estimated=round(sum(est), 2),
        total_actual=round(sum(act), 2),
    )

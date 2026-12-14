"""Replacement-challenge reserve (Omar, 2026-12-14). Accounting only.

Policy:
- Contribute 50% of every ACTUAL received FTMO payout until the reserve covers
  one replacement $100k 2-Step challenge fee + 25% buffer; after that, 25%.
- A payout that crosses the target is split: 50% until the target is reached,
  25% of the rest of that payout.
- If the fee is unknown, the target is unknown, so the higher 50% rate applies.
- If the balance later falls below target (fee increase or approved purchase),
  the 50% rate applies again.
- Simulated profit and estimated payouts are never accepted as money.
- Withdrawals (challenge purchases) require Omar's approval; nothing here buys anything.
Not importable by trading code (see tests/test_payout.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def _d(x: float) -> Decimal:
    return Decimal(str(x))


def _money(x: Decimal) -> float:
    return float(x.quantize(CENT, rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class ReservePolicy:
    initial_rate: float = 0.50
    reduced_rate: float = 0.25
    target_buffer: float = 0.25
    challenge_fee: float | None = None

    def __post_init__(self) -> None:
        if not 0 < self.reduced_rate <= self.initial_rate <= 1:
            raise ValueError("rates must satisfy 0 < reduced <= initial <= 1")
        if self.target_buffer < 0:
            raise ValueError("target_buffer must be >= 0")
        if self.challenge_fee is not None and self.challenge_fee <= 0:
            raise ValueError("challenge_fee must be positive or None (unknown)")

    @property
    def target(self) -> float | None:
        if self.challenge_fee is None:
            return None
        return _money(_d(self.challenge_fee) * (1 + _d(self.target_buffer)))


def contribution(policy: ReservePolicy, actual_payout_received: float, reserve_balance: float) -> float:
    """Amount to move into the reserve from one actually received payout."""
    if actual_payout_received < 0:
        raise ValueError("a received payout can't be negative")
    p = _d(actual_payout_received)
    hi, lo = _d(policy.initial_rate), _d(policy.reduced_rate)
    if policy.target is None:
        return _money(p * hi)
    needed = _d(policy.target) - _d(reserve_balance)
    if needed <= 0:
        return _money(p * lo)
    if p * hi <= needed:
        return _money(p * hi)
    used = needed / hi                       # part of the payout needed to fill the target at 50%
    return _money(needed + (p - used) * lo)


class ApprovalRequired(PermissionError):
    pass


def withdrawal(amount: float, reserve_balance: float, approved_by: str | None) -> float:
    """New balance after an approved challenge purchase. Refuses without Omar's approval."""
    if not approved_by or approved_by.strip().lower() != "omar":
        raise ApprovalRequired("challenge purchases need Omar's explicit approval")
    if amount <= 0 or amount > reserve_balance:
        raise ValueError("withdrawal must be positive and within the reserve balance")
    return _money(_d(reserve_balance) - _d(amount))

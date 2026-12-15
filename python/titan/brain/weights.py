"""Strategy weight for the selection score / adaptive risk (ARCHITECTURE.md §5-6).

``w_strategy`` in [0, 1] maps the evidence lower bound to a weight. The Brain
may apply a DECREASE immediately (safety). An INCREASE only becomes effective
with Omar's approval record; until then the old weight stays in force and the
increase is listed as a pending proposal. The EA still clamps everything to the
Risk Guardian's limits (0.10-0.25%, 0.50% only for validated strategies).
"""
from __future__ import annotations

from dataclasses import dataclass

from .evidence import Estimate

# LCB (R/trade) at which the weight reaches 1.0. 0.15R after costs is a
# strong, proven edge; anything above earns no extra weight.
FULL_WEIGHT_LCB = 0.15


def target_weight(est: Estimate) -> float:
    if est.status != "EDGE":
        return 0.0
    return max(0.0, min(1.0, est.lcb / FULL_WEIGHT_LCB))


@dataclass(frozen=True)
class WeightDecision:
    effective: float          # what the EA may use now
    proposed: float           # what the evidence supports
    needs_approval: bool      # True when proposed > effective
    reason: str


def decide(current: float, est: Estimate, approval_for: float | None = None) -> WeightDecision:
    """Apply the one-way ratchet.

    ``approval_for`` is the weight Omar approved (from an approval record),
    or None. An increase is applied only up to the approved value.
    """
    if not 0.0 <= current <= 1.0:
        raise ValueError("current weight must be in [0, 1]")
    tgt = round(target_weight(est), 4)
    if tgt <= current:
        return WeightDecision(tgt, tgt, False,
                              f"evidence supports {tgt:.2f} <= current {current:.2f}: applied")
    if approval_for is not None and approval_for >= current:
        eff = round(min(tgt, approval_for), 4)
        return WeightDecision(eff, tgt, eff < tgt,
                              f"increase to {eff:.2f} applied under Omar's approval")
    return WeightDecision(current, tgt, True,
                          f"evidence supports {tgt:.2f} > current {current:.2f}: held for Omar's approval")

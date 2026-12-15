"""Per-cell evidence: running stats of trade results in R and a shrunk estimate.

A cell is (strategy_id, version, regime). Results are net R (after spread,
commission, swap, slippage) from the EA's journal: backtest (OOS only), demo or live.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

# One-sided z for an 80% lower confidence bound. Conservative on purpose: the
# weight is earned by the *lower* bound of expectancy, not the average.
Z_LCB = 0.8416


@dataclass
class Cell:
    n: int = 0
    mean: float = 0.0
    m2: float = 0.0           # Welford sum of squared deviations

    def add(self, r: float) -> None:
        if not math.isfinite(r):
            raise ValueError("trade result must be a finite number of R")
        self.n += 1
        d = r - self.mean
        self.mean += d / self.n
        self.m2 += d * (r - self.mean)

    @property
    def sd(self) -> float:
        return math.sqrt(self.m2 / (self.n - 1)) if self.n > 1 else float("nan")


@dataclass(frozen=True)
class Prior:
    """Skeptical prior: no edge (mean 0R) worth ``strength`` trades, SD ``sd`` R."""
    mean: float = 0.0
    strength: float = 30.0
    sd: float = 1.2


@dataclass(frozen=True)
class Estimate:
    n: int
    raw_mean: float
    shrunk_mean: float
    lcb: float                # lower confidence bound of expectancy (R/trade)
    status: str               # INSUFFICIENT / NO_EDGE / EDGE


def estimate(cell: Cell, prior: Prior = Prior(), min_n: int = 30) -> Estimate:
    """Shrink the cell mean toward the no-edge prior, then take a lower bound.

    shrunk = (n*mean + k*prior_mean) / (n + k);  se = sd / sqrt(n + k).
    With few trades the estimate stays near zero, so a lucky streak can't
    earn weight. Status is INSUFFICIENT below ``min_n`` whatever the numbers.
    """
    k = prior.strength
    if cell.n == 0:
        return Estimate(0, 0.0, prior.mean, prior.mean - Z_LCB * prior.sd / math.sqrt(k),
                        "INSUFFICIENT")
    sd = cell.sd if cell.n > 2 and cell.sd > 0 else prior.sd
    # blend observed and prior spread so tiny samples can't claim a low SD
    sd = math.sqrt((cell.n * sd**2 + k * prior.sd**2) / (cell.n + k))
    shrunk = (cell.n * cell.mean + k * prior.mean) / (cell.n + k)
    lcb = shrunk - Z_LCB * sd / math.sqrt(cell.n + k)
    if cell.n < min_n:
        status = "INSUFFICIENT"
    else:
        status = "EDGE" if lcb > 0 else "NO_EDGE"
    return Estimate(cell.n, cell.mean, shrunk, lcb, status)

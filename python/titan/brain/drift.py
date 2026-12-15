"""Page-Hinkley test for a DROP in expectancy versus the approved backtest.

Feeds R4 (drift) and R3 (suspension, only stricter). It never raises anything.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PageHinkley:
    expected_mean: float      # OOS expectancy from the approved backtest (R/trade)
    delta: float = 0.20       # tolerated shortfall per trade (R); calibrated in tests
    threshold: float = 20.0   # cumulative R shortfall that raises the alarm (FA ~7% per 200 trades at SD 1.4R)
    min_n: int = 20
    n: int = 0
    _cum: float = 0.0
    _max: float = 0.0
    history: list[float] = field(default_factory=list)

    def add(self, r: float) -> str:
        """Returns INSUFFICIENT, OK or DRIFT after adding one trade result."""
        self.n += 1
        # shortfall vs expectation; positive when results are worse than expected
        self._cum += (self.expected_mean - r) - self.delta
        self._cum = max(0.0, self._cum)
        self._max = max(self._max, self._cum)
        self.history.append(self._cum)
        if self.n < self.min_n:
            return "INSUFFICIENT"
        return "DRIFT" if self._cum > self.threshold else "OK"

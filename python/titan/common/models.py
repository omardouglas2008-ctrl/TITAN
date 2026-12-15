"""Typed data models shared across TITAN's Python layer."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum


class MarginMode(str, Enum):
    """MT5 ACCOUNT_MARGIN_MODE values (0 netting, 1 exchange, 2 hedging)."""
    NETTING = "NETTING"
    EXCHANGE = "EXCHANGE"
    HEDGING = "HEDGING"
    UNKNOWN = "UNKNOWN"

    @classmethod
    def from_mt5(cls, value: int | None) -> "MarginMode":
        return {0: cls.NETTING, 1: cls.EXCHANGE, 2: cls.HEDGING}.get(value, cls.UNKNOWN)


class ExecutionMode(str, Enum):
    """How TITAN may run strategies on the detected account (architecture D8)."""
    MULTI_STRATEGY = "MULTI_STRATEGY"      # hedging: one position per strategy, own magic
    SINGLE_OWNER = "SINGLE_OWNER"          # netting: one strategy owns the net position
    BLOCKED = "BLOCKED"                    # exchange/unknown: no trading


class HealthState(str, Enum):
    OK = "OK"              # all checks pass (trading still subject to the Risk Guardian)
    BLOCKED = "BLOCKED"    # at least one critical check failed: no new entries


@dataclass(frozen=True)
class AccountSnapshot:
    login: int
    server: str
    company: str
    currency: str
    margin_mode: MarginMode
    leverage: int
    balance: float
    equity: float
    trade_allowed: bool
    trade_expert: bool


@dataclass(frozen=True)
class SymbolSpec:
    name: str
    digits: int
    point: float
    tick_size: float
    tick_value: float
    tick_value_loss: float
    contract_size: float
    volume_min: float
    volume_step: float
    volume_max: float
    stops_level: int
    freeze_level: int
    trade_mode: int
    filling_mode: int
    currency_profit: str
    currency_base: str = ""

    def problems(self, account_currency: str | None = None) -> list[str]:
        """Return reasons the spec can't be trusted for sizing (empty list = usable).

        With `account_currency`, also cross-checks tick value against contract size x tick
        size when the profit currency equals the account currency (then they must agree).
        """
        out = []
        for name in ("point", "tick_size", "tick_value", "tick_value_loss", "contract_size",
                     "volume_min", "volume_step", "volume_max"):
            v = getattr(self, name)
            if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
                out.append(f"{name} is missing, not finite or not positive")
        if out:
            return out  # the relations below are meaningless with bad inputs
        if self.digits < 0 or self.digits > 8:
            out.append(f"digits {self.digits} out of range")
        elif not math.isclose(self.point, 10.0 ** -self.digits, rel_tol=1e-6):
            out.append(f"point {self.point} inconsistent with digits {self.digits}")
        if self.tick_size + 1e-12 < self.point:
            out.append(f"tick_size {self.tick_size} smaller than point {self.point}")
        if self.volume_max < self.volume_min:
            out.append("volume_max < volume_min")
        if self.volume_step > self.volume_max:
            out.append("volume_step > volume_max")
        ratio = self.volume_min / self.volume_step
        if abs(ratio - round(ratio)) > 1e-6:
            out.append(f"volume_min {self.volume_min} not a multiple of volume_step {self.volume_step}")
        if self.stops_level < 0 or self.freeze_level < 0:
            out.append("negative stops/freeze level")
        if self.trade_mode == 0:  # SYMBOL_TRADE_MODE_DISABLED
            out.append("trading disabled for symbol")
        if self.currency_base and self.currency_base.upper() != "XAU":
            out.append(f"base currency {self.currency_base} is not XAU")
        if self.currency_profit.upper() != "USD":
            out.append(f"profit currency {self.currency_profit} is not USD")
        if account_currency and account_currency.upper() == self.currency_profit.upper():
            expected = self.contract_size * self.tick_size
            for name in ("tick_value", "tick_value_loss"):
                v = getattr(self, name)
                if not math.isclose(v, expected, rel_tol=0.01):
                    out.append(f"{name} {v} != contract_size x tick_size {expected:g}")
        return out


@dataclass(frozen=True)
class TickSnapshot:
    time_msc: int
    bid: float
    ask: float


@dataclass
class HealthReport:
    state: HealthState
    execution_mode: ExecutionMode
    reasons: list[str] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)

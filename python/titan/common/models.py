"""Typed data models shared across TITAN's Python layer."""
from __future__ import annotations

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

    def problems(self) -> list[str]:
        """Return reasons the spec can't be trusted for sizing (empty list = usable)."""
        out = []
        for name in ("point", "tick_size", "tick_value", "tick_value_loss", "contract_size",
                     "volume_min", "volume_step", "volume_max"):
            if not getattr(self, name) > 0:
                out.append(f"{name} is missing or not positive")
        if self.volume_max < self.volume_min:
            out.append("volume_max < volume_min")
        if self.trade_mode == 0:  # SYMBOL_TRADE_MODE_DISABLED
            out.append("trading disabled for symbol")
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

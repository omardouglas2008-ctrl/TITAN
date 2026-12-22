"""Two entry rules Omar approved on 2026-12-16, as pure deterministic functions.

  1. LOSS STREAK: after two consecutive losing TITAN trades, no new entries until the next FTMO
     trading day (00:00 Prague). A later win or break-even the same day does not lift the block
     (Omar 2026-12-17: the stricter persistent daily latch; same rule as the Risk Guardian).
  2. NO ADDING TO A LOSER: never open a position in the same direction on the same symbol while a
     TITAN position there is losing.

They are fixed in code, not configurable, and stricter than everything before them, so neither
loosens an approved limit. Neither consults AI, targets, days left or past profits.

The MQL5 twin is mql5/Include/TITAN/Risk/EntryRules.mqh; both are checked against the shared cases
in python/tests/fixtures/entry_rule_cases.json. Wiring them into the order path is Package 4
(Risk Guardian, Phase 2), which is not approved yet: today nothing places orders.

Readings that were chosen (stated so Omar can confirm them):
  * A trade is losing when its net result (profit + commission + swap + fee) is below -0.005,
    i.e. at least one cent lost. Break-even (0.00) is not a loss and ends a streak
    (the count restarts; a block already set that day stays).
  * Only TITAN's own closed trades count; trades of other sources never do.
  * The streak is not reset by the day change: a third loss in a row is again "two consecutive
    losing trades" and blocks the rest of that FTMO day.
  * A position is losing when its price has moved against it or its floating P/L (profit + swap)
    is below -0.005. Missing or invalid prices count as losing (fail closed).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from titan.common.ftmo_time import ftmo_day_end_utc, ftmo_day_start_utc

LOSS_STREAK_LIMIT = 2          # mql5 EntryRules.mqh TITAN_LOSS_STREAK_LIMIT (parity test)
HALF_CENT = 0.005              # mql5 TITAN_HALF_CENT


@dataclass(frozen=True)
class ClosedResult:
    """One closed TITAN trade: when it closed (UTC) and its net result in account currency."""
    close_utc: datetime
    net: float


@dataclass(frozen=True)
class OpenLeg:
    """One open TITAN position as the rules need it."""
    symbol: str
    side: str            # BUY | SELL
    price_open: float
    price_current: float
    floating: float      # profit + swap


@dataclass(frozen=True)
class RuleDecision:
    allowed: bool
    rule: str
    reason: str
    until_utc: datetime | None = None


def is_losing_trade(net: float) -> bool:
    return net < -HALF_CENT


def loss_streak_decision(closed: Sequence[ClosedResult], now_utc: datetime) -> RuleDecision:
    """Rule 1. `closed`: TITAN's closed trades, any order (sorted here by close time)."""
    trades = sorted(closed, key=lambda t: t.close_utc)
    day_start = ftmo_day_start_utc(now_utc)
    streak = 0
    latched: tuple[int, datetime] | None = None      # (losses in a row, close of the last of them)
    for t in trades:
        streak = streak + 1 if is_losing_trade(t.net) else 0
        if streak >= LOSS_STREAK_LIMIT and t.close_utc >= day_start:
            latched = (streak, t.close_utc)          # stays set whatever closes later that day
    if latched is not None:
        n, last = latched
        return RuleDecision(False, "LOSS_STREAK",
                            f"{n} losing TITAN trades in a row, the last at {last:%Y-%m-%d %H:%M} "
                            f"UTC: no new entries until the next FTMO day", ftmo_day_end_utc(now_utc))
    return RuleDecision(True, "LOSS_STREAK",
                        f"{streak} losing trade(s) in a row, none completing a streak this FTMO day")


def is_losing_position(leg: OpenLeg) -> bool:
    vals = (leg.price_open, leg.price_current, leg.floating)
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in vals):
        return True
    if leg.price_open <= 0 or leg.price_current <= 0 or leg.side not in ("BUY", "SELL"):
        return True
    against = (leg.price_current < leg.price_open if leg.side == "BUY"
               else leg.price_current > leg.price_open)
    return against or leg.floating < -HALF_CENT


def add_to_loser_decision(symbol: str, side: str, open_titan: Sequence[OpenLeg]) -> RuleDecision:
    """Rule 2. Would an entry `side` on `symbol` add to a losing TITAN position?"""
    if side not in ("BUY", "SELL"):
        return RuleDecision(False, "NO_ADDING_TO_LOSER", f"unknown side {side!r}")
    losers = [p for p in open_titan if p.symbol == symbol and p.side == side and is_losing_position(p)]
    if losers:
        return RuleDecision(False, "NO_ADDING_TO_LOSER",
                            f"{len(losers)} losing {side} position(s) on {symbol}: never add to a loser")
    return RuleDecision(True, "NO_ADDING_TO_LOSER", "no losing position in that direction")

"""Objective sets: the actual FTMO US 2-Step Free Trial and the FULL_CHALLENGE_SHADOW.

Both are loaded from the profile's `evaluation` block and cross-checked so the paid Challenge's
10% target can never be applied to the trial (or the trial's 5% to the shadow) by mistake.
"""
from __future__ import annotations

from dataclasses import dataclass

from titan.common.config import ConfigError

# FTMO Challenge 2-Step, Phase 1 (ftmo.oanda.com/trading-objectives/#2-step, read 2026-12-16).
# The shadow must match these exactly: it answers "would this have passed a paid Phase 1?".
PAID_PHASE1 = {"profit_target_pct": 10.0, "max_daily_loss_pct": 5.0, "max_loss_pct": 10.0,
               "min_trading_days": 4}
# FTMO US 2-Step Free Trial (ftmo.oanda.com/ftmo-free-trial, read 2026-12-16): the Challenge
# objectives with a 5% target and 2 minimum trading days; 14 days; ends after 7 days without a
# trade. The actual set must match exactly, so the paid 10% can never land on the trial.
FREE_TRIAL = {"profit_target_pct": 5.0, "max_daily_loss_pct": 5.0, "max_loss_pct": 10.0,
              "min_trading_days": 2, "duration_days": 14, "no_trade_deadline_days": 7}
ACTUAL_NAME = "ACTUAL_FREE_TRIAL"
SHADOW_NAME = "FULL_CHALLENGE_SHADOW"


@dataclass(frozen=True)
class ObjectiveSet:
    name: str
    initial_capital: float
    profit_target_pct: float
    max_daily_loss_pct: float
    max_loss_pct: float
    min_trading_days: int
    duration_days: int | None
    no_trade_deadline_days: int | None

    @property
    def profit_target_money(self) -> float:
        return self.initial_capital * self.profit_target_pct / 100

    @property
    def pass_balance(self) -> float:
        return self.initial_capital + self.profit_target_money

    @property
    def max_daily_loss_money(self) -> float:
        return self.initial_capital * self.max_daily_loss_pct / 100

    @property
    def max_loss_money(self) -> float:
        return self.initial_capital * self.max_loss_pct / 100

    @property
    def max_loss_floor(self) -> float:
        return self.initial_capital - self.max_loss_money


def _req(cond: bool, msg: str) -> None:
    if not cond:
        raise ConfigError(msg)


def _num(block: dict, key: str, where: str) -> float:
    v = block.get(key)
    _req(isinstance(v, (int, float)) and not isinstance(v, bool), f"{where}.{key} must be a number")
    return float(v)


def _days(block: dict, key: str, where: str, nullable: bool) -> int | None:
    v = block.get(key)
    if v is None and nullable:
        return None
    _req(type(v) is int and v > 0, f"{where}.{key} must be a positive integer"
         + (" or null" if nullable else ""))
    return v


def _objective(block: dict, where: str, capital: float) -> ObjectiveSet:
    _req(isinstance(block, dict), f"{where} missing")
    return ObjectiveSet(
        name=str(block.get("name")),
        initial_capital=capital,
        profit_target_pct=_num(block, "profit_target_pct", where),
        max_daily_loss_pct=_num(block, "max_daily_loss_pct", where),
        max_loss_pct=_num(block, "max_loss_pct", where),
        min_trading_days=_days(block, "min_trading_days", where, nullable=False),
        duration_days=_days(block, "duration_days", where, nullable=True),
        no_trade_deadline_days=_days(block, "no_trade_deadline_days", where, nullable=True),
    )


def load_objectives(raw: dict) -> tuple[ObjectiveSet, ObjectiveSet]:
    """Return (actual, shadow) from a profile; refuse anything inconsistent."""
    ev = raw.get("evaluation")
    _req(isinstance(ev, dict), "profile has no evaluation block")
    _req(ev.get("influences_trading") is False,
         "evaluation.influences_trading must be false: objectives may never drive trading")
    f = raw["ftmo"]
    capital = float(f["initial_capital"])
    actual = _objective(ev.get("actual"), "evaluation.actual", capital)
    shadow = _objective(ev.get("shadow"), "evaluation.shadow", capital)

    _req(actual.name == ACTUAL_NAME, f"evaluation.actual.name must be {ACTUAL_NAME}")
    _req(raw.get("product", {}).get("type") == "FREE_TRIAL"
         and raw["product"].get("challenge") == "2-Step"
         and raw["product"].get("challenge_status") == "CONFIRMED",
         "actual objectives need a confirmed 2-Step FREE_TRIAL product")
    trial_target = f.get("profit_target_pct", {}).get("free_trial")
    _req(actual.profit_target_pct == trial_target,
         f"actual profit target {actual.profit_target_pct}% != Free Trial target {trial_target}% "
         "(the paid 10% must not be applied to the trial)")
    _req(actual.max_daily_loss_pct == float(f["max_daily_loss_pct_of_initial"]),
         "actual daily loss must equal the profile's FTMO daily loss")
    _req(actual.max_loss_pct == float(f["max_loss_pct_of_initial"]),
         "actual max loss must equal the profile's FTMO max loss")
    _req(actual.min_trading_days == int(f["min_trading_days"]),
         "actual minimum trading days must equal the profile's")
    for key, want in FREE_TRIAL.items():
        _req(getattr(actual, key) == want,
             f"actual {key} must be the verified Free Trial value {want}, got {getattr(actual, key)}")

    _req(shadow.name == SHADOW_NAME, f"evaluation.shadow.name must be {SHADOW_NAME}")
    for key, want in PAID_PHASE1.items():
        _req(getattr(shadow, key) == want,
             f"shadow {key} must be the paid Phase 1 value {want}, got {getattr(shadow, key)}")
    _req(shadow.no_trade_deadline_days is None and shadow.duration_days is None,
         "the shadow (paid 2-Step Phase 1) has no time limit and no no-trade deadline")
    return actual, shadow

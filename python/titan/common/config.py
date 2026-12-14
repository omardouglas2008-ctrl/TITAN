"""Load and validate TITAN risk configuration.

The loader refuses any config where TITAN's internal limits are looser than the
FTMO limits, or where the per-trade risk range leaves 0.10%-0.50%.
Failing loudly here is deliberate: a bad risk config must never reach the EA.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

RISK_FLOOR_PCT = 0.10
RISK_CEIL_PCT = 0.50
OPEN_RISK_ABS_CEIL_PCT = 1.00  # Omar 2026-12-13: absolute ceiling, raising to it needs approval
VALID_WEEKEND_POLICIES = {"NEVER", "STRATEGY_OPT_IN"}
VALID_AI_POLICIES = {"FAIL_CLOSED"}  # directive 2: no trade-without-AI mode


class ConfigError(ValueError):
    """Raised when a configuration is unsafe or malformed."""


@dataclass(frozen=True)
class RiskConfig:
    initial_capital: float
    ftmo_daily_loss_pct: float
    ftmo_total_loss_pct: float
    daily_reset_timezone: str
    daily_loss_stop_pct: float
    daily_loss_restrict_pct: float
    total_loss_stop_pct: float
    total_loss_restrict_pct: float
    risk_min_pct: float
    risk_max_pct: float
    risk_validated_max_pct: float
    max_open_risk_pct: float
    max_open_risk_ceiling_pct: float
    max_open_positions: int
    max_trades_per_day: int
    ai_outage_policy: str
    weekend_holding: str
    weekend_gap_allowance_points: float | None
    weekend_no_entry_before_close_min: int
    weekend_reopen_no_entry_min: int
    expected_server: str | None
    expected_login: int | None
    live_trading_enabled: bool

    @property
    def weekend_holding_possible(self) -> bool:
        """Weekend holding needs a measured gap allowance; unknown gap risk = no holding."""
        return (self.weekend_holding == "STRATEGY_OPT_IN"
                and self.weekend_gap_allowance_points is not None)

    def risk_cap_pct(self, strategy_validated: bool) -> float:
        """Per-trade risk ceiling: 0.50% is reachable only by a validated strategy."""
        return self.risk_validated_max_pct if strategy_validated else self.risk_max_pct

    @property
    def total_loss_floor(self) -> float:
        """Equity level FTMO treats as a Maximum Loss breach (static)."""
        return self.initial_capital * (1 - self.ftmo_total_loss_pct / 100)

    @property
    def internal_total_floor(self) -> float:
        return self.initial_capital * (1 - self.total_loss_stop_pct / 100)

    def daily_floor(self, balance_at_day_start: float) -> float:
        """FTMO daily floor: day-start balance minus x% of INITIAL capital."""
        return balance_at_day_start - self.initial_capital * self.ftmo_daily_loss_pct / 100

    def internal_daily_floor(self, balance_at_day_start: float) -> float:
        return balance_at_day_start - self.initial_capital * self.daily_loss_stop_pct / 100


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ConfigError(msg)


def parse_risk_config(raw: dict) -> RiskConfig:
    try:
        f, i = raw["ftmo"], raw["internal"]
        cfg = RiskConfig(
            initial_capital=float(f["initial_capital"]),
            ftmo_daily_loss_pct=float(f["max_daily_loss_pct_of_initial"]),
            ftmo_total_loss_pct=float(f["max_loss_pct_of_initial"]),
            daily_reset_timezone=str(f["daily_reset_timezone"]),
            daily_loss_stop_pct=float(i["daily_loss_stop_pct"]),
            daily_loss_restrict_pct=float(i["daily_loss_restrict_pct"]),
            total_loss_stop_pct=float(i["total_loss_stop_pct"]),
            total_loss_restrict_pct=float(i["total_loss_restrict_pct"]),
            risk_min_pct=float(i["risk_per_trade_min_pct"]),
            risk_max_pct=float(i["risk_per_trade_max_pct"]),
            risk_validated_max_pct=float(i["risk_per_trade_validated_max_pct"]),
            max_open_risk_pct=float(i["max_open_risk_pct"]),
            max_open_risk_ceiling_pct=float(i["max_open_risk_ceiling_pct"]),
            max_open_positions=int(i["max_open_positions"]),
            max_trades_per_day=int(i["max_trades_per_day"]),
            ai_outage_policy=str(i["ai_outage_policy"]),
            weekend_holding=str(i["weekend_holding"]),
            weekend_gap_allowance_points=(None if i["weekend_gap_allowance_points"] is None
                                          else float(i["weekend_gap_allowance_points"])),
            weekend_no_entry_before_close_min=int(i["weekend_no_new_entries_minutes_before_close"]),
            weekend_reopen_no_entry_min=int(i["weekend_reopen_no_entries_minutes"]),
            expected_server=raw["account"]["expected_server"],
            expected_login=raw["account"]["expected_login"],
            live_trading_enabled=raw["live_trading_enabled"],
        )
    except (KeyError, TypeError) as exc:
        raise ConfigError(f"missing or malformed field: {exc}") from exc

    _require(cfg.initial_capital > 0, "initial_capital must be positive")
    _require(0 < cfg.ftmo_daily_loss_pct < cfg.ftmo_total_loss_pct < 100,
             "FTMO limits must satisfy 0 < daily < total < 100")
    _require(0 < cfg.daily_loss_restrict_pct < cfg.daily_loss_stop_pct < cfg.ftmo_daily_loss_pct,
             "internal daily limits must be stricter than FTMO (restrict < stop < FTMO)")
    _require(0 < cfg.total_loss_restrict_pct < cfg.total_loss_stop_pct < cfg.ftmo_total_loss_pct,
             "internal total limits must be stricter than FTMO (restrict < stop < FTMO)")
    _require(RISK_FLOOR_PCT <= cfg.risk_min_pct <= cfg.risk_max_pct
             <= cfg.risk_validated_max_pct <= RISK_CEIL_PCT,
             "per-trade risk must satisfy 0.10 <= min <= max <= validated max <= 0.50")
    _require(cfg.risk_max_pct <= cfg.max_open_risk_pct <= cfg.max_open_risk_ceiling_pct
             <= OPEN_RISK_ABS_CEIL_PCT,
             "open risk must cover one max-risk trade and stay within the 1.00% absolute ceiling")
    _require(cfg.max_open_risk_ceiling_pct < cfg.daily_loss_stop_pct,
             "open-risk ceiling must stay below the internal daily stop")
    _require(cfg.weekend_holding in VALID_WEEKEND_POLICIES,
             f"weekend_holding must be one of {sorted(VALID_WEEKEND_POLICIES)}")
    _require(cfg.weekend_gap_allowance_points is None or cfg.weekend_gap_allowance_points > 0,
             "weekend_gap_allowance_points must be positive or null (unknown)")
    _require(cfg.max_open_positions >= 1, "max_open_positions must be >= 1")
    _require(cfg.max_trades_per_day >= 1, "max_trades_per_day must be >= 1")
    _require(cfg.ai_outage_policy in VALID_AI_POLICIES,
             f"ai_outage_policy must be one of {sorted(VALID_AI_POLICIES)}")
    _require(cfg.weekend_no_entry_before_close_min >= 0 and cfg.weekend_reopen_no_entry_min >= 0,
             "weekend entry blackout minutes must be >= 0")
    _require(isinstance(cfg.live_trading_enabled, bool), "live_trading_enabled must be true/false")
    payout = raw.get("payout_planning")
    _require(isinstance(payout, dict), "payout_planning section missing")
    _require(payout.get("influences_trading") is False,
             "payout_planning.influences_trading must be false: the payout target may never drive risk or trading")
    reserve = payout.get("challenge_reserve")
    _require(isinstance(reserve, dict), "payout_planning.challenge_reserve missing")
    _require(reserve.get("auto_purchase") is False,
             "challenge_reserve.auto_purchase must be false: purchases need Omar's approval")
    return cfg


def load_risk_config(path: str | Path) -> RiskConfig:
    with open(path, encoding="utf-8") as fh:
        return parse_risk_config(json.load(fh))

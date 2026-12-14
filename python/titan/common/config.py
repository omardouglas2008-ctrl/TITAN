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
    _validate_safety(raw.get("safety"))
    _validate_data_sources(raw.get("data_sources"))
    reserve = payout.get("challenge_reserve")
    _require(isinstance(reserve, dict), "payout_planning.challenge_reserve missing")
    _require(reserve.get("auto_purchase") is False,
             "challenge_reserve.auto_purchase must be false: purchases need Omar's approval")
    return cfg


REQUIRED_ALERT_TYPES = {"EMERGENCY_SHUTDOWN", "RISK_VIOLATION", "EXECUTION_FAILURE",
                        "STRATEGY_SUSPENSION", "DISCONNECTION", "RECOVERY_FAILURE"}


def _validate_safety(safety: object) -> None:
    """Omar's R1-R10 decisions (2026-12-14) are invariants, not tunables."""
    _require(isinstance(safety, dict), "safety section missing")
    own, kill = safety.get("ownership", {}), safety.get("kill_switch", {})
    cal, alerts, sh = safety.get("calendar", {}), safety.get("alerts", {}), safety.get("strategy_health", {})
    _require(own.get("require_magic_range") is True and own.get("require_journal_record") is True,
             "ownership must require both TITAN magic range and a journal record")
    _require(own.get("touch_unverified") is False, "unverified positions must never be touched")
    _require(set(kill.get("manual_modes", [])) == {"KILL", "ENTRY_BLOCK"}, "kill modes must be KILL and ENTRY_BLOCK")
    _require(kill.get("persistent") is True, "kill switch must be persistent")
    _require(kill.get("default_mode") == "KILL", "default emergency mode must be KILL")
    _require(cal.get("fallback") == "FAIL_CLOSED", "calendar fallback must be FAIL_CLOSED")
    _require(cal.get("close_positions_for_news") is False, "positions are not closed for news")
    _require(cal.get("high_impact_pre_min", 0) >= 30 and cal.get("high_impact_post_min", 0) >= 30,
             "high-impact news window must be at least 30/30 minutes")
    _require(cal.get("tier1_pre_min", 0) >= 60 and cal.get("tier1_post_min", 0) >= 60,
             "FOMC/NFP/CPI window must be at least 60/60 minutes")
    _require({"FOMC", "NFP", "CPI"} <= set(cal.get("tier1_events", [])), "tier-1 events must include FOMC, NFP, CPI")
    _require(0 < float(cal.get("max_staleness_hours", 0)) <= 24, "calendar staleness limit must be 0-24h")
    _require({"push", "email"} <= set(alerts.get("channels", [])), "alerts must go to push and email")
    _require(REQUIRED_ALERT_TYPES <= set(alerts.get("types", [])), "missing required alert types")
    _require(float(alerts.get("dedupe_cooldown_minutes", 0)) > 0, "alert de-duplication must be on")
    _require(isinstance(sh.get("active"), bool), "strategy_health.active must be true/false")
    _require(set(sh.get("reactivation_requires", [])) >= {"RETEST_PASSED", "OMAR_APPROVAL"},
             "reactivation must require a passed retest and Omar's approval")


def _validate_data_sources(ds: object) -> None:
    """Omar's data-source policy (2026-12-14)."""
    _require(isinstance(ds, dict), "data_sources section missing")
    src = ds.get("sources", {})
    _require(ds.get("authoritative_execution_source") == "FTMO_MT5",
             "FTMO MT5 must be the authoritative execution/backtest source")
    tv = src.get("TRADINGVIEW", {})
    _require(tv.get("ingest") is False and tv.get("counts_as_validation") is False,
             "TradingView data may never be ingested or count as validation")
    _require(set(tv.get("allowed_uses", [])) <= {"PINE_IDEA_CHECK_INSIDE_TRADINGVIEW"},
             "TradingView allowed uses are limited to Pine idea checks inside TradingView")
    for name, s in src.items():
        _require(not (s.get("ingest") and not str(s.get("status", "")).startswith("APPROVED")),
                 f"{name}: only APPROVED sources may be ingested")
    _require(ds.get("fill_gaps") is False, "data gaps must never be filled")


def load_risk_config(path: str | Path) -> RiskConfig:
    with open(path, encoding="utf-8") as fh:
        return parse_risk_config(json.load(fh))

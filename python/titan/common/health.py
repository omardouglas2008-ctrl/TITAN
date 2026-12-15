"""System health evaluation (fail closed).

Any failed critical check → BLOCKED (no new entries). Phase 1 also blocks when
the account server/login has not been confirmed by Omar, and always reports
live trading as disabled while the config says so.
"""
from __future__ import annotations

from titan.common.config import RiskConfig
from titan.common.models import (AccountSnapshot, ExecutionMode, HealthReport, HealthState,
                                 MarginMode, SymbolSpec, TickSnapshot)

MAX_TICK_AGE_S = 60.0
MAX_CLOCK_SKEW_S = 5.0  # tolerate small PC/server clock drift


def execution_mode_for(margin_mode: MarginMode) -> ExecutionMode:
    if margin_mode is MarginMode.HEDGING:
        return ExecutionMode.MULTI_STRATEGY
    if margin_mode is MarginMode.NETTING:
        return ExecutionMode.SINGLE_OWNER
    return ExecutionMode.BLOCKED


def evaluate_health(*, cfg: RiskConfig, terminal_connected: bool,
                    account: AccountSnapshot | None, spec: SymbolSpec | None,
                    tick: TickSnapshot | None, now_ms: int, db_ok: bool,
                    market_open: bool = True,
                    server_utc_offset_s: int | None = None) -> HealthReport:
    """`now_ms` is real UTC. MT5 tick times are in the server clock, so tick age needs
    `server_utc_offset_s` (server - UTC); unknown offset = freshness can't be proven = BLOCKED.
    """
    checks: dict[str, bool] = {}
    reasons: list[str] = []

    def check(name: str, ok: bool, why: str) -> None:
        checks[name] = ok
        if not ok:
            reasons.append(why)

    check("terminal_connected", terminal_connected, "MT5 terminal not connected to broker")
    check("account_info", account is not None, "account information unavailable")
    mode = ExecutionMode.BLOCKED
    if account is not None:
        mode = execution_mode_for(account.margin_mode)
        check("account_mode_supported", mode is not ExecutionMode.BLOCKED,
              f"unsupported account margin mode {account.margin_mode.value}")
        check("algo_trading_allowed", account.trade_allowed and account.trade_expert,
              "account does not allow (algorithmic) trading")
        confirmed = (cfg.expected_server is not None and cfg.expected_login is not None)
        check("server_confirmed", confirmed,
              f"server '{account.server}' / login {account.login} not yet confirmed by Omar")
        if confirmed:
            check("server_matches", account.server == cfg.expected_server
                  and account.login == cfg.expected_login,
                  f"connected to '{account.server}'/{account.login}, expected "
                  f"'{cfg.expected_server}'/{cfg.expected_login}")
    spec_problems = spec.problems(account.currency if account else None) if spec else []
    check("symbol_spec", spec is not None and not spec_problems,
          "XAUUSD specification unavailable or invalid"
          + (f": {'; '.join(spec_problems)}" if spec_problems else ""))
    if market_open:
        check("server_offset_known", server_utc_offset_s is not None,
              "server UTC offset unknown: tick freshness can't be verified")
        fresh = False
        if tick is not None and server_utc_offset_s is not None:
            age = (now_ms - (tick.time_msc - server_utc_offset_s * 1000)) / 1000
            fresh = -MAX_CLOCK_SKEW_S <= age <= MAX_TICK_AGE_S
        check("tick_fresh", fresh, "XAUUSD price data stale or missing")
        check("tick_sane", tick is not None and 0 < tick.bid < tick.ask,
              "XAUUSD bid/ask invalid")
    check("database", db_ok, "database unavailable")

    state = HealthState.OK if not reasons else HealthState.BLOCKED
    return HealthReport(state=state, execution_mode=mode, reasons=reasons, checks=checks)

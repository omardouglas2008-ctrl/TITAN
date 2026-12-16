"""Two separate daily reports: ACTUAL_FREE_TRIAL and FULL_CHALLENGE_SHADOW.

Built only from broker records (deals, positions, orders) and recorded equity snapshots. They
report; they never change what TITAN does (Omar 2026-12-16: "The shadow profile must never affect
actual execution").
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from titan.common.config import RiskConfig
from titan.common.ftmo_time import PRAGUE, ftmo_trading_date
from titan.common.records import Deal, EquityPoint, OpenPosition, Owner, PendingOrder
from titan.evaluation.evaluator import EvaluationResult, Status, evaluate
from titan.evaluation.metrics import (by_strategy, closed_trades, exclusivity_status, max_drawdown,
                                      open_risk, summarize)
from titan.evaluation.objectives import ObjectiveSet

ACTUAL, SHADOW = "ACTUAL_FREE_TRIAL", "FULL_CHALLENGE_SHADOW"
OBSERVATION_NOTE = ("FTMO watches equity continuously; this report sees it only at recorded equity "
                    "snapshots and whenever no position is open. FTMO's Account MetriX is "
                    "authoritative. The MQL5 Risk Guardian (Phase 2, per tick) is what protects the "
                    "account, never this report.")
SHADOW_NOTE = ("Shadow measurement only: what a paid 2-Step Phase 1 (10% target, 4 trading days) "
               "would show on the same trades. It never influences execution, risk, strategy "
               "selection or position sizing. FTMO ends the Free Trial at 5% and 2 trading days, "
               "so the shadow usually ends INCOMPLETE on a passed trial.")


def _objective_section(r: EvaluationResult, o: ObjectiveSet) -> dict:
    return {
        "name": o.name,
        "status": r.status.value,
        "reason": r.reason,
        "ended_utc": r.end_utc,
        "profit_target": {"pct": o.profit_target_pct, "money": o.profit_target_money,
                          "pass_balance": o.pass_balance,
                          "progress_pct": r.target_progress_pct(o.initial_capital),
                          "remaining": max(0.0, o.pass_balance - r.balance),
                          "first_met_utc": r.target_first_met_utc},
        "trading_days": {"completed": len(r.trading_days), "required": o.min_trading_days,
                         "dates": r.trading_days},
        "max_daily_loss": {"money": o.max_daily_loss_money, "today_floor": r.daily_floor,
                           "distance": r.distance_to_daily_floor},
        "max_loss": {"money": o.max_loss_money, "floor": o.max_loss_floor,
                     "distance": r.distance_to_max_floor},
        "duration_days": o.duration_days,
        "no_trade_deadline_days": o.no_trade_deadline_days,
        "days_elapsed": r.days_elapsed,
        "days_remaining": r.days_remaining,
        "violations": [vars(v) for v in r.violations],
    }


def _internal_levels(cfg: RiskConfig, day_start: float, equity: float) -> dict:
    cap = cfg.initial_capital
    lv = {
        "daily_restrict": day_start - cap * cfg.daily_loss_restrict_pct / 100,
        "daily_stop": day_start - cap * cfg.daily_loss_stop_pct / 100,
        "total_restrict": cap * (1 - cfg.total_loss_restrict_pct / 100),
        "total_stop": cap * (1 - cfg.total_loss_stop_pct / 100),
    }
    if equity <= lv["total_stop"]:
        state = "HALTED_TOTAL"
    elif equity <= lv["daily_stop"]:
        state = "HALTED_DAY"
    elif equity <= lv["daily_restrict"] or equity <= lv["total_restrict"]:
        state = "RESTRICTED"
    else:
        state = "NORMAL"
    return {"levels": lv, "distances": {k: equity - v for k, v in lv.items()},
            "guardian_state_estimate": state}


def _internal_hits(cfg: RiskConfig, r: EvaluationResult) -> list[dict]:
    """Near-breaches: every observed point at or below TITAN's internal stop levels."""
    hits = []
    for ob in r.observations:
        if ob.equity <= ob.day_start_balance - cfg.initial_capital * cfg.daily_loss_stop_pct / 100:
            hits.append({"time_utc": ob.time_utc, "rule": "INTERNAL_DAILY_STOP", "value": ob.equity,
                         "basis": ob.basis})
        if ob.equity <= cfg.internal_total_floor:
            hits.append({"time_utc": ob.time_utc, "rule": "INTERNAL_TOTAL_STOP", "value": ob.equity,
                         "basis": ob.basis})
    return hits


def build_reports(*, cfg: RiskConfig, actual: ObjectiveSet, shadow: ObjectiveSet, profile: str,
                  deals: list[Deal], positions: list[OpenPosition], orders: list[PendingOrder],
                  snapshots: list[EquityPoint], contract: dict[str, tuple[float, float]],
                  now_utc: datetime, identity_verified: bool, last_audit: dict | None = None,
                  journal: frozenset[int] = frozenset(),
                  start_utc: datetime | None = None) -> dict[str, dict[str, Any]]:
    """Return {"actual": report, "shadow": report}: two complete, separate reports."""
    a = evaluate(actual, deals, snapshots, now_utc, start_utc=start_utc)
    window_end = a.end_utc if a.terminal else None
    s = evaluate(shadow, deals, snapshots, now_utc, start_utc=a.start_utc, window_end_utc=window_end,
                 window_reason=(f"the trial ended ({a.status.value}) before the full-Challenge "
                                "objectives were met" if window_end else ""))
    trades = closed_trades(deals, journal)
    titan_trades = [t for t in trades if t.owner is Owner.TITAN]
    risk = open_risk(positions, orders, contract, journal)
    excl = exclusivity_status(last_audit, deals, positions, orders, journal)
    no_sl = [r["ticket"] for r in risk["rows"] if r["sl"] is None]
    problems = []
    if not identity_verified:
        problems.append("Account identity not confirmed: this report is not attributed to the FTMO trial.")
    problems += a.inconsistencies
    if a.status is Status.UNKNOWN:
        problems.append(a.reason)
    account = {
        "initial_capital": actual.initial_capital,
        "trial_start_utc": a.start_utc,
        "day_start_balance": a.day_start_balance,
        "balance": a.balance,
        "equity": a.equity,
        "daily_pl": a.equity - a.day_start_balance,
        "overall_pl": a.equity - actual.initial_capital,
        "overall_closed_pl": a.balance - actual.initial_capital,
    }

    def one(kind: str, r: EvaluationResult, o: ObjectiveSet) -> dict[str, Any]:
        rep = {
            "report": kind,
            "objective_set": o.name,
            "profile": profile,
            "date_prague": ftmo_trading_date(now_utc),
            "generated_utc": now_utc,
            "generated_prague": now_utc.astimezone(PRAGUE),
            "identity_verified": identity_verified,
            "live_trading_enabled": cfg.live_trading_enabled,
            "influences_trading": False,
            "data_problems": list(problems),
            "account": dict(account),
            "objectives": _objective_section(r, o),
            "internal": _internal_levels(cfg, r.day_start_balance, r.equity),
            "trades": summarize(trades),
            "trades_titan_only": summarize(titan_trades),
            "strategies": by_strategy(trades),
            "drawdown": max_drawdown(deals, snapshots, actual.initial_capital),
            "open_risk": risk,
            "exclusivity": excl,
            "rule_violations": {
                "ftmo": [vars(v) for v in r.violations],
                "internal_stop_hits": _internal_hits(cfg, r),
                "positions_or_orders_without_sl": no_sl,
                "foreign_exposure": excl["verdict"] != "EXCLUSIVE",
            },
            "observation_note": OBSERVATION_NOTE,
        }
        if kind == SHADOW:
            rep["shadow_note"] = SHADOW_NOTE
            rep["actual_trial_status"] = a.status.value
        return rep

    return {"actual": one(ACTUAL, a, actual), "shadow": one(SHADOW, s, shadow)}


def _m(x: float | None) -> str:
    return "n/a" if x is None else f"${x:,.2f}"


def _p(x: float | None, digits: int = 1) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}%"


def _n(x: float | None, digits: int) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


def _t(x: datetime | None) -> str:
    return "n/a" if x is None else f"{x:%Y-%m-%d %H:%M} UTC"


def _pf(st: dict) -> str:
    if st["profit_factor"] is None:
        return "n/a (no losing trades)" if st["trades"] else "n/a"
    return f"{st['profit_factor']:.2f}"


def render_markdown(r: dict[str, Any]) -> str:
    acc, o, tr, tt = r["account"], r["objectives"], r["trades"], r["trades_titan_only"]
    lv, dist = r["internal"]["levels"], r["internal"]["distances"]
    ex, rv, dd = r["exclusivity"], r["rule_violations"], r["drawdown"]
    title = "Actual Free Trial" if r["report"] == ACTUAL else "Full Challenge Shadow"
    out = [
        f"# TITAN daily report: {title} ({r['objective_set']}), {r['date_prague']}",
        "",
        f"Profile `{r['profile']}`. Generated {r['generated_prague']:%Y-%m-%d %H:%M} Prague "
        f"({_t(r['generated_utc'])}). Read-only; live trading enabled: **{r['live_trading_enabled']}**; "
        f"influences trading: **{r['influences_trading']}**.",
    ]
    if r.get("shadow_note"):
        out += ["", f"> {r['shadow_note']} Actual trial status: **{r['actual_trial_status']}**."]
    if r["data_problems"]:
        out += ["", "**Data problems (treat the figures below with caution):**"]
        out += [f"- {p}" for p in r["data_problems"]]
    pt, td = o["profit_target"], o["trading_days"]
    remaining = ("no time limit" if o["duration_days"] is None
                 else f"{_n(o['days_remaining'], 1)} of {o['duration_days']}")
    out += [
        "", f"## Status: {o['status']}", "", o["reason"], "",
        "| Item | Value |", "|---|---|",
        f"| Starting balance today (00:00 Prague) | {_m(acc['day_start_balance'])} |",
        f"| Current balance | {_m(acc['balance'])} |",
        f"| Current equity | {_m(acc['equity'])} |",
        f"| Daily P/L (equity − day start) | {_m(acc['daily_pl'])} |",
        f"| Overall P/L (equity − initial {_m(acc['initial_capital'])}) | {_m(acc['overall_pl'])} |",
        f"| Distance to max daily loss | {_m(o['max_daily_loss']['distance'])} "
        f"(floor {_m(o['max_daily_loss']['today_floor'])}) |",
        f"| Distance to max loss | {_m(o['max_loss']['distance'])} (floor {_m(o['max_loss']['floor'])}) |",
        f"| Profit target | {pt['pct']:g}% = {_m(pt['money'])} (balance {_m(pt['pass_balance'])}, "
        f"all positions closed) |",
        f"| Target progress | {_p(pt['progress_pct'])} ({_m(pt['remaining'])} to go) |",
        f"| Trading days completed | {td['completed']} of {td['required']} |",
        f"| Days remaining | {remaining} |",
        f"| Trial started | {_t(acc['trial_start_utc'])} |",
        "", "## TITAN's internal safety levels (stricter than FTMO)",
        f"Guardian state from equity (estimate; the MQL5 Risk Guardian decides): "
        f"**{r['internal']['guardian_state_estimate']}**", "",
        "| Level | Value | Equity above it |", "|---|---|---|",
    ]
    names = {"daily_restrict": "Daily restrict", "daily_stop": "Daily stop",
             "total_restrict": "Total restrict", "total_stop": "Total stop"}
    out += [f"| {names[k]} | {_m(lv[k])} | {_m(dist[k])} |" for k in names]
    out += [
        "", "## Trading",
        "| | All sources | TITAN only |", "|---|---|---|",
        f"| Trades taken (closed) | {tr['trades']} | {tt['trades']} |",
        f"| Win rate | {_p(tr['win_rate_pct'])} | {_p(tt['win_rate_pct'])} |",
        f"| Profit factor | {_pf(tr)} | {_pf(tt)} |",
        f"| Net closed P/L | {_m(tr['net'])} | {_m(tt['net'])} |",
        f"| Max drawdown | {_m(dd['max_drawdown'])} ({_p(dd['max_drawdown_pct_of_initial'], 2)} "
        f"of initial) | |",
        "", f"Drawdown basis: {dd['basis']}.",
        "", "### Results by strategy / source",
        "| Source | Trades | Win rate | Profit factor | Net |", "|---|---|---|---|---|",
    ]
    for name, st in r["strategies"].items():
        out.append(f"| {name} | {st['trades']} | {_p(st['win_rate_pct'])} | {_pf(st)} | {_m(st['net'])} |")
    if not r["strategies"]:
        out.append("| (no closed trades) | | | | |")
    out += ["", "## Open risk (to stop-loss, excluding gaps and slippage)",
            "| Owner | Open positions/orders | Risk to SL | Without SL or unknown (unbounded) |",
            "|---|---|---|---|"]
    for who, t in r["open_risk"]["totals"].items():
        out.append(f"| {who} | {t['count']} | {_m(t['risk_to_sl'])} | {t['unbounded']} |")
    out += [
        "", f"## Is TITAN alone on the account? {ex['verdict']}",
        f"{ex['reason']}. Last audit {_t(ex['last_audit_utc'])}; other-source positions "
        f"{ex['foreign_positions']}, pending orders {ex['foreign_pending_orders']}, deals since the "
        f"audit {ex['foreign_deals_since_audit']}; last other-source deal {_t(ex['last_foreign_deal_utc'])}.",
        "Magic numbers seen from other sources: " + (", ".join(
            f"{m} ({'/'.join(sy)})" for m, sy in ex["magics_seen"].items()) or "none") + ".",
    ]
    if ex["titan_range_clash"]:
        out.append(f"**Clash: other-source magic inside TITAN's range {ex['titan_range_clash']}: "
                   "entries stay blocked.**")
    out += ["", "## Rule violations and near-breaches"]
    lines = [f"- FTMO ({o['name']}): {v['rule']} at {_t(v['time_utc'])}: {v['basis']} "
             f"{_m(v['value'])} below {_m(v['limit'])}" for v in rv["ftmo"]]
    lines += [f"- TITAN internal: {h['rule']} reached at {_t(h['time_utc'])} ({h['basis']} {_m(h['value'])})"
              for h in rv["internal_stop_hits"]]
    if rv["positions_or_orders_without_sl"]:
        lines.append(f"- Open positions/orders without a stop-loss: {rv['positions_or_orders_without_sl']}")
    if rv["foreign_exposure"]:
        lines.append("- The account is not verified as TITAN's alone (see above).")
    out += lines or ["- None at the observed points."]
    out += ["", f"_{r['observation_note']}_", ""]
    return "\n".join(out)

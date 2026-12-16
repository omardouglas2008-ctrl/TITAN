"""Replay broker history against one objective set (actual trial or full-Challenge shadow).

FTMO's own rules (ftmo.oanda.com, 2-Step, read 2026-12-16):
- Daily limit = balance at 00:00 CE(S)T − daily %, of initial capital (initial capital on the
  first day). Max Loss limit = initial − max %, static. Equity must stay at or above both.
- Profit target met when the balance reaches initial + target **with all positions closed**.
- A trading day = a CE(S)T calendar day on which at least one position is opened.
- All objectives must hold concurrently. The Free Trial also ends after 14 days, or after 7 days
  without a trade.

TITAN sees equity only at the points it observes: its own equity snapshots, and every deal after
which no position is open (equity = balance then). FTMO watches equity continuously, so a breach
between observations can be missed here; FTMO's Account MetriX stays authoritative, and the MQL5
Risk Guardian (per tick) is what protects the account. Never the other way round.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Iterable

from titan.common.ftmo_time import ftmo_day_start_utc, ftmo_trading_date
from titan.common.records import Deal, EquityPoint, sort_deals
from titan.evaluation.objectives import ObjectiveSet

EPS = 1e-9
BALANCE_TOLERANCE = 0.01


class Status(str, Enum):
    IN_PROGRESS = "IN_PROGRESS"
    PASSED = "PASSED"
    FAILED = "FAILED"
    ENDED_TIME_UP = "ENDED_TIME_UP"
    ENDED_NO_TRADE = "ENDED_NO_TRADE"
    INCOMPLETE = "INCOMPLETE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class Violation:
    time_utc: datetime
    rule: str          # MAX_DAILY_LOSS | MAX_LOSS
    value: float
    limit: float
    basis: str


@dataclass(frozen=True)
class Observation:
    """A moment where TITAN knows the account equity."""
    time_utc: datetime
    equity: float
    basis: str               # "equity snapshot" | "balance, no open positions"
    day_start_balance: float


@dataclass
class EvaluationResult:
    name: str
    status: Status
    reason: str
    start_utc: datetime | None
    end_utc: datetime | None
    trading_days: list[str] = field(default_factory=list)
    target_first_met_utc: datetime | None = None
    violations: list[Violation] = field(default_factory=list)
    observations: list[Observation] = field(default_factory=list)
    inconsistencies: list[str] = field(default_factory=list)
    # As of `now`
    balance: float = 0.0
    equity: float = 0.0
    day_start_balance: float = 0.0
    daily_floor: float = 0.0
    max_loss_floor: float = 0.0
    profit_target_money: float = 0.0
    days_elapsed: float | None = None
    days_remaining: float | None = None

    @property
    def terminal(self) -> bool:
        return self.status not in (Status.IN_PROGRESS, Status.UNKNOWN)

    @property
    def distance_to_daily_floor(self) -> float:
        return self.equity - self.daily_floor

    @property
    def distance_to_max_floor(self) -> float:
        return self.equity - self.max_loss_floor

    def target_progress_pct(self, initial: float) -> float:
        return (self.balance - initial) / self.profit_target_money * 100 if self.profit_target_money else 0.0


def _first_deposit(deals: list[Deal]) -> datetime | None:
    return next((d.time_utc for d in deals if d.kind == "BALANCE" and d.cash > 0), None)


def evaluate(obj: ObjectiveSet, deals: Iterable[Deal], snapshots: Iterable[EquityPoint],
             now_utc: datetime, *, start_utc: datetime | None = None,
             window_end_utc: datetime | None = None, window_reason: str = "") -> EvaluationResult:
    deals = sort_deals(deals)
    snaps = sorted(snapshots, key=lambda s: s.time_utc)
    start = start_utc or _first_deposit(deals)
    res = EvaluationResult(name=obj.name, status=Status.IN_PROGRESS, reason="", start_utc=start,
                           end_utc=None, max_loss_floor=obj.max_loss_floor,
                           profit_target_money=obj.profit_target_money)
    if start is None:
        if obj.duration_days is not None:
            res.status, res.reason = Status.UNKNOWN, "trial start unknown: no deposit in the deal history"
            _as_of_now(res, obj, deals, snaps, now_utc, None)
            return res
        start = deals[0].time_utc if deals else now_utc
        res.start_utc = start

    start_day = ftmo_trading_date(start)
    deadline = start + timedelta(days=obj.duration_days) if obj.duration_days else None
    no_trade_by = (start + timedelta(days=obj.no_trade_deadline_days)
                   if obj.no_trade_deadline_days else None)
    events = ([(d.time_utc, 0, d.ticket, d) for d in deals]
              + [(s.time_utc, 1, i, s) for i, s in enumerate(snaps)])
    events.sort(key=lambda e: e[:3])

    balance = 0.0
    open_vol: dict[int, float] = {}
    day_start: dict[str, float] = {}

    def end(t: datetime, status: Status, reason: str) -> None:
        if res.status is Status.IN_PROGRESS:
            res.status, res.end_utc, res.reason = status, t, reason

    def time_rules(t: datetime) -> None:
        candidates = []
        if deadline is not None and t >= deadline:
            candidates.append((deadline, Status.ENDED_TIME_UP,
                               f"{obj.duration_days} days passed without meeting every objective"))
        if no_trade_by is not None and t >= no_trade_by and not res.trading_days:
            candidates.append((no_trade_by, Status.ENDED_NO_TRADE,
                               f"no position opened in the first {obj.no_trade_deadline_days} days"))
        # The window closes after the instant the trial ended: a close at that same instant
        # still counts for the shadow (both can pass, or fail, on the same deal).
        if window_end_utc is not None and t > window_end_utc:
            candidates.append((window_end_utc, Status.INCOMPLETE, window_reason
                               or "measurement window closed before the objectives were met"))
        if candidates:
            end(*min(candidates, key=lambda c: c[0]))

    def observe(t: datetime, value: float, basis: str, day: str) -> None:
        ds = day_start[day]
        res.observations.append(Observation(t, value, basis, ds))
        if res.status is not Status.IN_PROGRESS:
            return
        daily = ds - obj.max_daily_loss_money
        if value < daily - EPS:
            res.violations.append(Violation(t, "MAX_DAILY_LOSS", value, daily, basis))
        if value < obj.max_loss_floor - EPS:
            res.violations.append(Violation(t, "MAX_LOSS", value, obj.max_loss_floor, basis))
        if res.violations:
            v = res.violations[0]
            end(t, Status.FAILED, f"{v.rule}: {v.basis} {v.value:.2f} below limit {v.limit:.2f}")

    for t, _, _, ev in events:
        time_rules(t)
        day = ftmo_trading_date(t)
        if day not in day_start:
            day_start[day] = obj.initial_capital if (day == start_day or balance <= 0) else balance
        if isinstance(ev, Deal):
            if ev.kind == "TRADE":
                pid, vol = ev.position_id, ev.volume
                if ev.entry == "IN":
                    open_vol[pid] = open_vol.get(pid, 0.0) + vol
                elif ev.entry in ("OUT", "OUT_BY"):
                    left = open_vol.get(pid, 0.0) - vol
                    if left > EPS:
                        open_vol[pid] = left
                    else:
                        open_vol.pop(pid, None)
                elif ev.entry == "INOUT":           # reversal: closes the old size, opens the rest
                    left = vol - open_vol.get(pid, 0.0)
                    if left > EPS:
                        open_vol[pid] = left
                    else:
                        open_vol.pop(pid, None)
                if ev.opens and t >= start and day not in res.trading_days:
                    res.trading_days.append(day)
            balance += ev.cash
            if not open_vol and balance > 0:
                observe(t, balance, "balance, no open positions", day)
                if (res.status is Status.IN_PROGRESS and t >= start
                        and balance >= obj.pass_balance - EPS):
                    res.target_first_met_utc = res.target_first_met_utc or t
                    if len(res.trading_days) >= obj.min_trading_days:
                        end(t, Status.PASSED,
                            f"balance {balance:.2f} reached {obj.pass_balance:.2f} with all positions "
                            f"closed after {len(res.trading_days)} trading days")
        else:
            if abs(ev.balance - balance) > BALANCE_TOLERANCE:
                res.inconsistencies.append(
                    f"{t:%Y-%m-%d %H:%M} UTC: account balance {ev.balance:.2f} but deal history "
                    f"gives {balance:.2f} (history incomplete?)")
            observe(t, ev.equity, "equity snapshot", day)

    time_rules(now_utc)
    _as_of_now(res, obj, deals, snaps, now_utc, start)
    if res.status is Status.IN_PROGRESS and res.inconsistencies:
        # Fail closed: a result built on incomplete history is not a result.
        res.status = Status.UNKNOWN
        res.reason = "deal history does not reproduce the account balance (history incomplete?)"
    elif res.status is Status.IN_PROGRESS:
        res.reason = "objectives not met yet; no rule breached at the observed points"
    return res


def _as_of_now(res: EvaluationResult, obj: ObjectiveSet, deals: list[Deal],
               snaps: list[EquityPoint], now: datetime, start: datetime | None) -> None:
    hist_balance = sum(d.cash for d in deals if d.time_utc <= now)
    last = snaps[-1] if snaps else None
    res.balance = last.balance if last else hist_balance
    res.equity = last.equity if last else hist_balance
    today_start = ftmo_day_start_utc(now)
    before = sum(d.cash for d in deals if d.time_utc < today_start)
    first_day = start is not None and ftmo_trading_date(start) == ftmo_trading_date(now)
    res.day_start_balance = obj.initial_capital if (first_day or before <= 0) else before
    res.daily_floor = res.day_start_balance - obj.max_daily_loss_money
    if start is not None:
        res.days_elapsed = max(0.0, (now - start).total_seconds() / 86400)
        if obj.duration_days:
            res.days_remaining = max(0.0, obj.duration_days - res.days_elapsed)

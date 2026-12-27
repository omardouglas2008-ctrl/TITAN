"""Risk Guardian reference model (research prototype; the MQL5 twin is the one that would own
execution, and only inside the Strategy Tester for this build).

Deterministic, no AI, no calendar dependency for managing existing risk, no imports of strategy,
evaluation, payout or reviewer code (static test). Every refusal has a bounded reason code.

Approved limits (DECISIONS.md 2026-12-13/16, unchanged): daily restrict 2% / stop 3%, total restrict
5% / stop 7% (all of initial capital; daily from the Prague-midnight balance, total static); firm
5% daily / 10% total modelled separately; risk 0.10% research baseline, 0.10-0.25% initial range,
0.50% validated-only ceiling, 0.50% aggregate open risk; $0.50/oz spread cap; $0.30/oz adverse
slippage allowance (price units, so 2-digit and 3-digit gold get the same limit); 3 entries per Prague day; 30 minutes between entries; at most 2 same-direction
positions from different strategies (this build starts with 1); no opposite positions; no adding
to a loser; two consecutive losses latch an entry block until the next Prague day.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from typing import Iterable

from titan.engine import timeutil as tu

HALF_CENT = 0.005

# ---- reason codes (bounded set; parity with MQL5 TITAN_R_* constants) --------------------------
REASONS = (
    "OK", "CONTEXT_NOT_TESTER", "KILLED", "HALTED_TOTAL", "HALTED_DAY", "ENTRY_BLOCK_MANUAL",
    "MISSING_FACT", "LEDGER_MISMATCH", "STALE_QUOTE", "SPREAD_TOO_WIDE", "CALENDAR_BLOCK",
    "CALENDAR_UNAVAILABLE", "WEEKEND_CLOSED", "WEEKEND_PRE_CLOSE", "WEEKEND_POST_REOPEN",
    "WEEKEND_HOLD_GAP_UNKNOWN", "MAX_ENTRIES_DAY", "ENTRY_SPACING", "MAX_POSITIONS",
    "OPPOSITE_POSITION", "SAME_STRATEGY_OPEN", "ADD_TO_LOSER", "LOSS_STREAK_LATCH", "NO_STOP",
    "STOP_WRONG_SIDE", "STOP_INSIDE_BROKER_LEVEL", "VOLUME_BELOW_MIN", "RISK_PCT_INVALID",
    "OPEN_RISK_CAP", "HEADROOM_DAILY", "HEADROOM_TOTAL", "MARGIN_INSUFFICIENT", "FOREIGN_EXPOSURE",
    "DUPLICATE_PROPOSAL", "NONFINITE_INPUT", "PROPOSAL_EXPIRED", "RISK_UP_IN_DRAWDOWN",
)


@dataclass(frozen=True)
class Limits:
    initial_capital: float
    daily_restrict_pct: float = 2.0
    daily_stop_pct: float = 3.0
    total_restrict_pct: float = 5.0
    total_stop_pct: float = 7.0
    firm_daily_pct: float = 5.0
    firm_total_pct: float = 10.0
    risk_baseline_pct: float = 0.10
    risk_min_pct: float = 0.10
    risk_max_initial_pct: float = 0.25
    risk_validated_max_pct: float = 0.50
    max_open_risk_pct: float = 0.50
    # US dollars per ounce, i.e. the unit XAUUSD is quoted in; never broker points, whose size
    # depends on the symbol's digits (0.01 on 2-digit gold, 0.001 on 3-digit gold)
    max_spread_usd: float = 0.50
    slippage_allowance_usd: float = 0.30
    max_entries_per_day: int = 3
    min_minutes_between_entries: int = 30
    max_positions: int = 1                 # approved maximum is 2; this build starts with one
    loss_streak_limit: int = 2
    weekend_before_close_min: int = 120
    weekend_after_open_min: int = 60
    gap_allowance_points: float | None = None   # unknown -> no weekend holds
    max_quote_age_s: int = 30

    APPROVED = {
        "daily_restrict_pct": 2.0, "daily_stop_pct": 3.0, "total_restrict_pct": 5.0,
        "total_stop_pct": 7.0, "firm_daily_pct": 5.0, "firm_total_pct": 10.0,
        "risk_min_pct": 0.10, "risk_max_initial_pct": 0.25, "risk_validated_max_pct": 0.50,
        "max_open_risk_pct": 0.50, "max_spread_usd": 0.50, "slippage_allowance_usd": 0.30,
        "max_entries_per_day": 3, "min_minutes_between_entries": 30, "loss_streak_limit": 2,
        "weekend_before_close_min": 120, "weekend_after_open_min": 60,
    }

    def __post_init__(self):
        a = self.APPROVED
        loosened = []
        # larger is looser for these
        for k in ("daily_restrict_pct", "daily_stop_pct", "total_restrict_pct", "total_stop_pct",
                  "risk_max_initial_pct", "risk_validated_max_pct", "max_open_risk_pct",
                  "max_spread_usd", "max_entries_per_day", "loss_streak_limit"):
            if getattr(self, k) > a[k]:
                loosened.append(k)
        # smaller is looser for these
        for k in ("slippage_allowance_usd", "min_minutes_between_entries",
                  "weekend_before_close_min", "weekend_after_open_min"):
            if getattr(self, k) < a[k]:
                loosened.append(k)
        for k in ("max_spread_usd", "slippage_allowance_usd"):
            if not math.isfinite(getattr(self, k)):      # NaN would pass both comparisons above
                loosened.append(k)
        # FTMO's daily limit is 5%, or 3% on some Swing accounts bought from 2026-12-17
        if self.firm_daily_pct not in (3.0, 5.0) or self.firm_total_pct != 10.0:
            loosened.append("firm limits are facts, not settings")
        if not 0 < self.daily_restrict_pct < self.daily_stop_pct < self.firm_daily_pct:
            loosened.append("daily stop must stay inside the firm's daily limit")
        if not (0 < self.max_positions <= 2):
            loosened.append("max_positions")
        if self.risk_baseline_pct != self.risk_min_pct:
            loosened.append("risk_baseline_pct")
        if not (self.initial_capital > 0 and math.isfinite(self.initial_capital)):
            loosened.append("initial_capital")
        if loosened:
            raise ValueError(f"limits looser than approved or invalid: {loosened}")


# ---- floors -------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Floors:
    daily_restrict: float
    daily_stop: float
    firm_daily: float
    total_restrict: float
    total_stop: float
    firm_total: float

    @property
    def internal_stop(self) -> float:      # the strictest stop level that halts entries
        return max(self.daily_stop, self.total_stop)

    @property
    def internal_restrict(self) -> float:
        return max(self.daily_restrict, self.total_restrict)


def floors(lim: Limits, day_start_balance: float) -> Floors:
    i = lim.initial_capital
    return Floors(
        daily_restrict=day_start_balance - lim.daily_restrict_pct / 100 * i,
        daily_stop=day_start_balance - lim.daily_stop_pct / 100 * i,
        firm_daily=day_start_balance - lim.firm_daily_pct / 100 * i,
        total_restrict=i * (1 - lim.total_restrict_pct / 100),
        total_stop=i * (1 - lim.total_stop_pct / 100),
        firm_total=i * (1 - lim.firm_total_pct / 100),
    )


# ---- ledger: Prague-midnight balance from deal history --------------------------------------
@dataclass(frozen=True)
class LedgerDeal:
    """A balance-changing deal (open commission, close P/L, swap, fee, deposit)."""
    deal_id: str
    time: int
    amount: float          # net change of balance
    position_id: str = ""  # "" for deposits / balance operations
    kind: str = "TRADE"    # TRADE | DEPOSIT | BALANCE
    seq: int = 0


def day_start_balance(deals: Iterable[LedgerDeal], t: int, current_balance: float,
                      initial_capital: float) -> tuple[float | None, str]:
    """Balance at the Prague midnight that starts t's day, rebuilt from the ledger and verified
    against the current balance. Returns (value, "OK") or (None, reason)."""
    ds = list(deals)
    if not ds:
        return None, "MISSING_FACT:ledger_empty"
    if not any(d.kind == "DEPOSIT" for d in ds):
        return None, "MISSING_FACT:no_initial_deposit"
    for d in ds:
        if not math.isfinite(d.amount):
            return None, "NONFINITE_INPUT:ledger_amount"
    ids = [d.deal_id for d in ds]
    if len(ids) != len(set(ids)):
        return None, "LEDGER_MISMATCH:duplicate_deal_ids"
    total = sum(d.amount for d in ds)
    if abs(total - current_balance) > HALF_CENT:
        return None, f"LEDGER_MISMATCH:ledger={total:.2f} balance={current_balance:.2f}"
    start = tu.prague_day_start(t)
    first_day = min(d.time for d in ds if d.kind == "DEPOSIT")
    if tu.prague_day_start(first_day) == start:
        return initial_capital, "OK:first_day_initial_capital"
    return round(sum(d.amount for d in ds if d.time < start), 2), "OK"


# ---- completed-position grouping and the loss-streak latch --------------------------------------
@dataclass
class PositionLedger:
    """Aggregates partial closes per position id; exactly-once by deal id."""
    open_volume: dict[str, float] = field(default_factory=dict)
    net: dict[str, float] = field(default_factory=dict)
    seen_deals: set[str] = field(default_factory=set)
    completed: list[tuple[int, str, float]] = field(default_factory=list)  # (time, pos, net)

    def apply(self, deal_id: str, position_id: str, time: int, volume_in: float,
              volume_out: float, cash: float) -> tuple[bool, float | None]:
        """Apply one deal. Returns (applied, net_if_position_completed)."""
        if deal_id in self.seen_deals:
            return False, None
        self.seen_deals.add(deal_id)
        v = self.open_volume.get(position_id, 0.0) + volume_in - volume_out
        self.open_volume[position_id] = round(v, 8)
        self.net[position_id] = self.net.get(position_id, 0.0) + cash
        if volume_out > 0 and self.open_volume[position_id] <= 1e-9:
            n = round(self.net[position_id], 2)
            self.completed.append((time, position_id, n))
            return True, n
        return True, None


def is_loss(net: float) -> bool:
    """A completed TITAN position is a loss when it lost at least one cent (Omar 2026-12-16)."""
    return net < -HALF_CENT


# ---- persistent state -------------------------------------------------------------------------
@dataclass
class GuardianState:
    killed: bool = False
    kill_reason: str = ""
    manual_entry_block: bool = False
    halted_total: bool = False                # manual reset only
    halted_day_until: int = 0
    streak: int = 0
    streak_latch_until: int = 0
    entries: list[int] = field(default_factory=list)       # entry times (UTC)
    proposal_ids: list[str] = field(default_factory=list)  # duplicate-proposal protection
    processed_events: list[str] = field(default_factory=list)
    last_event_seq: int = 0
    equity_min_by_day: dict[str, float] = field(default_factory=dict)
    alerts_sent: list[dict] = field(default_factory=list)

    # --- persistence with checksum; a corrupt file never silently resets ---
    def dumps(self) -> str:
        body = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return json.dumps({"sha256": hashlib.sha256(body.encode()).hexdigest(), "state": json.loads(body)},
                          sort_keys=True)

    @staticmethod
    def loads(text: str) -> "GuardianState":
        """Raises ValueError on corruption: the caller must then latch an entry block."""
        obj = json.loads(text)
        body = json.dumps(obj["state"], sort_keys=True, separators=(",", ":"))
        if hashlib.sha256(body.encode()).hexdigest() != obj.get("sha256"):
            raise ValueError("guardian state checksum mismatch")
        return GuardianState(**obj["state"])


# ---- state machine ---------------------------------------------------------------------------
STATES = ("NORMAL", "RESTRICTED", "HALTED_DAY", "HALTED_TOTAL", "KILLED")


@dataclass
class Guardian:
    lim: Limits
    st: GuardianState = field(default_factory=GuardianState)

    # alerts go to a sink with de-duplication (test sink in research)
    def alert(self, now: int, kind: str, subject: str, severity: int, text: str,
              cooldown_s: int = 900) -> bool:
        key = f"{kind}|{subject}"
        for a in reversed(self.st.alerts_sent):
            if a["key"] == key:
                if severity <= a["severity"] and now - a["time"] < cooldown_s:
                    a["suppressed"] = a.get("suppressed", 0) + 1
                    return False
                break
        self.st.alerts_sent.append({"key": key, "time": now, "severity": severity, "text": text,
                                    "suppressed": 0})
        return True

    def on_equity(self, now: int, equity: float, day_start_bal: float | None) -> str:
        """Called on every tick. Logs the Prague-day equity minimum and moves latches."""
        if not math.isfinite(equity):
            self.alert(now, "RISK", "equity", 3, "non-finite equity")
            return "MISSING_FACT"
        d = tu.prague_date(now)
        m = self.st.equity_min_by_day.get(d)
        if m is None or equity < m:
            self.st.equity_min_by_day[d] = equity
        if day_start_bal is None:
            return self.state(now)
        f = floors(self.lim, day_start_bal)
        if equity <= f.total_stop + HALF_CENT and not self.st.halted_total:
            self.st.halted_total = True
            self.alert(now, "RISK", "total_stop", 3, f"equity {equity:.2f} <= total stop {f.total_stop:.2f}")
        if equity <= f.daily_stop + HALF_CENT and self.st.halted_day_until <= now:
            self.st.halted_day_until = tu.prague_day_end(now)
            self.alert(now, "RISK", "daily_stop", 3, f"equity {equity:.2f} <= daily stop {f.daily_stop:.2f}")
        return self.state(now, equity, day_start_bal)

    def state(self, now: int, equity: float | None = None, day_start_bal: float | None = None) -> str:
        if self.st.killed:
            return "KILLED"
        if self.st.halted_total:
            return "HALTED_TOTAL"
        if self.st.halted_day_until > now:
            return "HALTED_DAY"
        if equity is not None and day_start_bal is not None:
            if equity <= floors(self.lim, day_start_bal).internal_restrict + HALF_CENT:
                return "RESTRICTED"
        return "NORMAL"

    def kill(self, now: int, reason: str) -> None:
        self.st.killed = True
        self.st.kill_reason = reason
        self.alert(now, "KILL", "kill", 4, reason)

    def reset_manual(self, who: str, reason: str, now: int) -> None:
        if not who or not reason:
            raise ValueError("manual reset needs who and reason")
        self.st.killed = False
        self.st.halted_total = False
        self.st.manual_entry_block = False
        self.alert(now, "RESET", who, 1, reason)

    def on_position_completed(self, now: int, net: float) -> None:
        """Feed one completed TITAN-owned position (all partial closes and costs included)."""
        if is_loss(net):
            self.st.streak += 1
        else:
            self.st.streak = 0                 # net break-even or better ends the streak
        if self.st.streak >= self.lim.loss_streak_limit:
            self.st.streak_latch_until = max(self.st.streak_latch_until, tu.prague_day_end(now))
            self.alert(now, "RISK", "loss_streak", 2, f"{self.st.streak} consecutive losses")

    def record_entry(self, now: int, proposal_id: str) -> None:
        self.st.entries.append(now)
        self.st.proposal_ids.append(proposal_id)


# ---- sizing ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class SymbolFacts:
    point: float
    tick_size: float
    tick_value_loss: float        # account currency per tick per 1.0 lot, loss side
    volume_min: float
    volume_step: float
    volume_max: float
    stops_level_points: int
    freeze_level_points: int
    commission_per_lot_side: float     # account currency, >= 0 (charged on entry and exit)
    swap_per_lot_night_worst: float    # account currency lost per lot per night, >= 0
    margin_per_lot: float              # broker margin for 1 lot at the entry side

    def problems(self) -> list[str]:
        out = []
        for k, v in asdict(self).items():
            if not isinstance(v, (int, float)) or not math.isfinite(v):
                out.append(f"{k}:nonfinite")
        if out:
            return out
        if self.point <= 0 or self.tick_size <= 0 or self.tick_value_loss <= 0:
            out.append("tick:nonpositive")
        if self.volume_min <= 0 or self.volume_step <= 0 or self.volume_max < self.volume_min:
            out.append("volume:invalid")
        if self.commission_per_lot_side < 0 or self.swap_per_lot_night_worst < 0 or self.margin_per_lot <= 0:
            out.append("cost:invalid")
        return out


@dataclass(frozen=True)
class SizeResult:
    ok: bool
    reason: str
    volume: float = 0.0
    worst_case_loss: float = 0.0
    risk_money: float = 0.0


def worst_case_loss(volume: float, entry: float, stop: float, spread: float, s: SymbolFacts,
                    lim: Limits, nights: int) -> float:
    """Loss in account currency if the stop fills badly: stop distance + spread paid + adverse
    slippage allowance + gap allowance (if the position may be held through a gap) + round-trip
    commission + worst swap per night held."""
    gap = (lim.gap_allowance_points or 0.0) * s.point if nights > 0 else 0.0
    dist = abs(entry - stop) + spread + lim.slippage_allowance_usd + gap
    ticks = dist / s.tick_size
    return volume * (ticks * s.tick_value_loss + 2 * s.commission_per_lot_side
                     + nights * s.swap_per_lot_night_worst)


def size(equity: float, risk_pct: float, entry: float, stop: float, spread: float, s: SymbolFacts,
         lim: Limits, nights: int = 0, validated: bool = False) -> SizeResult:
    if not all(math.isfinite(x) for x in (equity, risk_pct, entry, stop, spread)):
        return SizeResult(False, "NONFINITE_INPUT")
    probs = s.problems()
    if probs:
        return SizeResult(False, "MISSING_FACT:" + ",".join(probs))
    cap = lim.risk_validated_max_pct if validated else lim.risk_max_initial_pct
    if not (lim.risk_min_pct - 1e-12 <= risk_pct <= cap + 1e-12):
        return SizeResult(False, "RISK_PCT_INVALID")
    if stop <= 0 or entry <= 0:
        return SizeResult(False, "NO_STOP")
    if nights > 0 and lim.gap_allowance_points is None:
        return SizeResult(False, "WEEKEND_HOLD_GAP_UNKNOWN")
    risk_money = equity * risk_pct / 100.0
    per_lot = worst_case_loss(1.0, entry, stop, spread, s, lim, nights)
    if per_lot <= 0:
        return SizeResult(False, "NO_STOP")
    raw = min(risk_money / per_lot, s.volume_max)
    steps = math.floor(raw / s.volume_step + 1e-9)
    vol = round(steps * s.volume_step, 8)
    # never round up into more risk
    while vol > 0 and worst_case_loss(vol, entry, stop, spread, s, lim, nights) > risk_money + 1e-9:
        vol = round(vol - s.volume_step, 8)
    if vol < s.volume_min - 1e-12:
        return SizeResult(False, "VOLUME_BELOW_MIN", 0.0, 0.0, risk_money)
    return SizeResult(True, "OK", vol, worst_case_loss(vol, entry, stop, spread, s, lim, nights), risk_money)


# ---- pre-trade check ----------------------------------------------------------------------------
@dataclass(frozen=True)
class OpenPos:
    strategy: str
    side: str
    entry: float
    price_now: float
    floating: float           # profit + swap
    worst_case_remaining: float
    owned: bool = True        # TITAN magic AND journal record


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    time: int
    strategy: str
    side: str                 # BUY | SELL
    entry: float              # executable price (ask for BUY, bid for SELL)
    stop: float
    target: float
    risk_pct: float
    expires: int
    planned_exit_by: int      # latest timeout exit (UTC)


@dataclass(frozen=True)
class Market:
    bid: float
    ask: float
    quote_time: int
    equity: float
    balance: float
    free_margin: float
    calendar_status: str      # OK | UNAVAILABLE | STALE | INCOMPLETE | CHECKSUM_MISMATCH
    calendar_block: str | None    # event name if inside a window


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reasons: tuple[str, ...]
    volume: float = 0.0
    worst_case_loss: float = 0.0


def pre_trade(g: Guardian, p: Proposal, m: Market, s: SymbolFacts, open_pos: list[OpenPos],
              day_start_bal: float | None, is_tester: bool = True, validated: bool = False) -> Verdict:
    """Every refusal reason is collected (not just the first) so logs explain fully. Allowed only
    when the list is empty."""
    r: list[str] = []
    now = p.time
    if not is_tester:
        r.append("CONTEXT_NOT_TESTER")
    nums = (p.entry, p.stop, p.target, p.risk_pct, m.bid, m.ask, m.equity, m.balance, m.free_margin)
    if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in nums):
        return Verdict(False, ("NONFINITE_INPUT",))
    st = g.state(now, m.equity, day_start_bal)
    if st in ("KILLED", "HALTED_TOTAL", "HALTED_DAY"):
        r.append(st)
    if g.st.manual_entry_block:
        r.append("ENTRY_BLOCK_MANUAL")
    if day_start_bal is None:
        r.append("MISSING_FACT")
    if now > p.expires:
        r.append("PROPOSAL_EXPIRED")
    if p.proposal_id in g.st.proposal_ids:
        r.append("DUPLICATE_PROPOSAL")
    if now - m.quote_time > g.lim.max_quote_age_s or m.quote_time > now:
        r.append("STALE_QUOTE")
    if m.ask < m.bid or m.bid <= 0:
        r.append("STALE_QUOTE")
    if not s.point > 0 or m.ask - m.bid > g.lim.max_spread_usd + 1e-9:
        r.append("SPREAD_TOO_WIDE")
    if m.calendar_status != "OK":
        r.append("CALENDAR_UNAVAILABLE")
    elif m.calendar_block:
        r.append("CALENDAR_BLOCK")
    wk = tu.weekend_entry_block(now, g.lim.weekend_before_close_min, g.lim.weekend_after_open_min)
    if wk:
        r.append(wk)
    if st == "RESTRICTED" and p.risk_pct > g.lim.risk_min_pct + 1e-12:
        r.append("RISK_PCT_INVALID")
    # never raise risk to win back losses (2026-12-17): below the initial balance only the 0.10% floor
    if m.balance < g.lim.initial_capital - HALF_CENT and p.risk_pct > g.lim.risk_min_pct + 1e-12:
        r.append("RISK_UP_IN_DRAWDOWN")
    nights = 0
    # no weekend holds while the gap allowance is unknown: the planned exit must come before the
    # pre-close window (positions are also flattened there by the position manager)
    if p.planned_exit_by >= tu.weekly_close_utc(now) - g.lim.weekend_before_close_min * 60:
        if g.lim.gap_allowance_points is None:
            r.append("WEEKEND_HOLD_GAP_UNKNOWN")
    today0 = tu.prague_day_start(now)
    if sum(1 for e in g.st.entries if e >= today0) >= g.lim.max_entries_per_day:
        r.append("MAX_ENTRIES_DAY")
    if g.st.entries and now - max(g.st.entries) < g.lim.min_minutes_between_entries * 60:
        r.append("ENTRY_SPACING")
    if g.st.streak_latch_until > now:
        r.append("LOSS_STREAK_LATCH")
    foreign = [q for q in open_pos if not q.owned]
    if foreign:
        r.append("FOREIGN_EXPOSURE")
    own = [q for q in open_pos if q.owned]
    if len(own) >= g.lim.max_positions:
        r.append("MAX_POSITIONS")
    if any(q.side != p.side for q in own):
        r.append("OPPOSITE_POSITION")
    if any(q.strategy == p.strategy for q in own):
        r.append("SAME_STRATEGY_OPEN")
    for q in own:
        if q.side == p.side:
            vals = (q.entry, q.price_now, q.floating)
            bad = not all(math.isfinite(v) for v in vals) or q.entry <= 0 or q.price_now <= 0
            against = (q.price_now < q.entry) if q.side == "BUY" else (q.price_now > q.entry)
            if bad or against or q.floating < -HALF_CENT:
                r.append("ADD_TO_LOSER")
                break
    # stop validity
    if p.stop <= 0:
        r.append("NO_STOP")
    elif (p.side == "BUY" and p.stop >= m.bid) or (p.side == "SELL" and p.stop <= m.ask):
        r.append("STOP_WRONG_SIDE")
    else:
        min_dist = max(s.stops_level_points, s.freeze_level_points) * s.point
        ref = m.bid if p.side == "BUY" else m.ask
        if abs(ref - p.stop) <= min_dist:
            r.append("STOP_INSIDE_BROKER_LEVEL")
    if p.side not in ("BUY", "SELL"):
        r.append("NO_STOP")
    sz = size(m.equity, p.risk_pct, p.entry, p.stop, m.ask - m.bid, s, g.lim, nights, validated)
    if not sz.ok:
        r.append(sz.reason.split(":")[0] if sz.reason.split(":")[0] in REASONS else "MISSING_FACT")
    else:
        open_wc = sum(q.worst_case_remaining for q in open_pos)
        if open_wc + sz.worst_case_loss > m.equity * g.lim.max_open_risk_pct / 100 + 1e-9:
            r.append("OPEN_RISK_CAP")
        if day_start_bal is not None:
            f = floors(g.lim, day_start_bal)
            after = m.equity - open_wc - sz.worst_case_loss
            if after < f.daily_stop:
                r.append("HEADROOM_DAILY")
            if after < f.total_stop:
                r.append("HEADROOM_TOTAL")
        if sz.volume * s.margin_per_lot > m.free_margin:
            r.append("MARGIN_INSUFFICIENT")
    r = list(dict.fromkeys(r))     # stable de-duplication
    if r:
        return Verdict(False, tuple(r))
    return Verdict(True, ("OK",), sz.volume, sz.worst_case_loss)

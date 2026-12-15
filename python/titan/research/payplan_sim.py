"""FTMO multi-account pay-plan simulator (planning research only).

What this is
------------
A Monte Carlo model of running N FTMO 2-Step $100k Swing accounts on ONE bot,
with rewards paid into a "bot bank" and a Friday pay rule. It answers:
"if TITAN's strategies had edge X, at the approved risk, what would the plan pay
and how long would it take?"

What this is NOT
----------------
* Not a backtest. Trade outcomes are drawn from an ASSUMED edge (win rate,
  payoff, trade rate, cost). No price data is used. Results are only as good as
  those assumptions, and they must never be reported as TITAN performance.
* Not a trading input. Like ``payout.py`` and ``reserve.py``, nothing in
  risk, selection or execution may import this module (DECISIONS.md 2026-12-14;
  enforced by tests/test_safety_config.py-style import-boundary test).

Model (each item is a stated assumption)
----------------------------------------
* One market path per simulation; every live account takes the SAME trades that
  day (correlation 1: one bot), but accounts sit at different lifecycle stages.
* Trades per day ~ Binomial(max_trades_per_day, trades_per_day / max).
* Each trade: +payoff_r with prob win_rate, else -1R; minus cost_r. With
  prob tail_prob a loss is tail_mult R instead of 1R (gap / slippage).
* Risk is a fixed % of INITIAL balance (100k) - TITAN sizes from equity, which
  is very close at these risk levels.
* Internal lockouts (config "internal"): stop the day at -daily_stop_pct of
  initial; account is treated as FAILED at -total_stop_pct (TITAN stops trading
  for good there; FTMO's 10% is never reached first in this model).
* Challenge: phase 1 +10%, phase 2 +5%, each needing >= min_trading_days days
  with a trade. No time limit. setup_days trading days between phases.
* Funded: first request >= 14 calendar days (10 trading days) after first trade,
  then every reward_every_trading_days; pays reward_ratio x profit if profit >=
  min_reward_profit_usd; balance then RESETS to 100k (FTMO pages don't say;
  ASSUMPTION carried over from the pay-plan doc).
* First reward refunds the account's challenge fee.
* After any failure a new challenge is bought the next trading day from the bank.
* Bank: starts with ``bank_start`` (default = N fees). Every Friday it pays
  ``friday_share`` x (bank - floor), floor = N fees. If the bank can't pay a fee,
  the owner tops it up (counted as money put in).
"""
from __future__ import annotations

import random
import statistics
from dataclasses import dataclass, field

INITIAL = 100_000.0


@dataclass(frozen=True)
class Edge:
    """Assumed per-trade statistics. Hypothetical until measured in MT5."""
    name: str
    win_rate: float
    payoff_r: float          # average win in R
    trades_per_day: float    # average trades per trading day
    cost_r: float = 0.05     # spread+commission+slippage per trade, in R
    tail_prob: float = 0.02  # share of losses that are bigger than 1R
    tail_mult: float = 2.0

    @property
    def expectancy_r(self) -> float:
        loss = (1 - self.tail_prob) * 1.0 + self.tail_prob * self.tail_mult
        return self.win_rate * self.payoff_r - (1 - self.win_rate) * loss - self.cost_r


@dataclass(frozen=True)
class Plan:
    accounts: int = 4
    stagger_trading_days: int = 5          # buy one challenge a week
    risk_pct: float = 0.25                 # approved max for unvalidated strategies
    challenge_risk_pct: float | None = None  # None = same as risk_pct
    max_trades_per_day: int = 3
    daily_stop_pct: float = 3.0
    total_stop_pct: float = 7.0
    p1_target_pct: float = 10.0
    p2_target_pct: float = 5.0
    min_trading_days: int = 4
    setup_days: int = 2
    first_reward_trading_days: int = 10
    reward_every_trading_days: int = 10
    reward_ratio: float = 0.80
    min_reward_profit_usd: float = 20.0
    fee: float = 619.0
    friday_share: float = 0.15
    bank_start: float | None = None        # None = accounts x fee
    stagger_reward_weeks: bool = True      # odd accounts wait one extra week once


@dataclass
class _Acct:
    stage: str = "P1"   # P1, P2, SETUP, FUNDED, WAIT
    bal: float = INITIAL
    days_traded: int = 0
    wait: int = 0
    next_stage: str = "P1"
    funded_days: int = 0
    next_reward_day: int = 0
    refunded: bool = False


@dataclass
class Result:
    first_reward_week: int | None
    rewards: float
    refunds: float
    fees: float
    breaches: int
    weekly_pay: list[float] = field(default_factory=list)
    topped_up: float = 0.0


def _trade_r(rng: random.Random, e: Edge) -> float:
    if rng.random() < e.win_rate:
        return e.payoff_r - e.cost_r
    mult = e.tail_mult if rng.random() < e.tail_prob else 1.0
    return -mult - e.cost_r


def run_once(edge: Edge, plan: Plan, weeks: int, rng: random.Random) -> Result:
    n_days = weeks * 5
    accts: list[_Acct | None] = [None] * plan.accounts
    start_day = [i * plan.stagger_trading_days for i in range(plan.accounts)]
    bank = plan.bank_start if plan.bank_start is not None else plan.accounts * plan.fee
    res = Result(None, 0.0, 0.0, 0.0, 0)
    p_trade = min(1.0, edge.trades_per_day / plan.max_trades_per_day)
    ch_risk = plan.challenge_risk_pct if plan.challenge_risk_pct is not None else plan.risk_pct

    def buy() -> _Acct:
        nonlocal bank
        if bank < plan.fee:
            res.topped_up += plan.fee - bank
            bank = plan.fee
        bank -= plan.fee
        res.fees += plan.fee
        return _Acct()

    for day in range(n_days):
        for i in range(plan.accounts):
            if accts[i] is None and day == start_day[i]:
                accts[i] = buy()
        # one market path for the bot today
        n = sum(rng.random() < p_trade for _ in range(plan.max_trades_per_day))
        trades = [_trade_r(rng, edge) for _ in range(n)]

        for i, a in enumerate(accts):
            if a is None:
                continue
            if a.stage in ("SETUP", "WAIT"):
                a.wait -= 1
                if a.wait <= 0:
                    if a.stage == "WAIT":       # replacement challenge
                        accts[i] = a = buy()
                    else:
                        a.stage = a.next_stage
                        a.bal, a.days_traded = INITIAL, 0
                        if a.stage == "FUNDED":
                            extra = 5 if (plan.stagger_reward_weeks and i % 2 == 1) else 0
                            a.funded_days = 0
                            a.next_reward_day = plan.first_reward_trading_days + extra
                continue
            risk = (ch_risk if a.stage in ("P1", "P2") else plan.risk_pct) / 100 * INITIAL
            day_start = a.bal
            traded = False
            for r in trades:
                if day_start - a.bal >= plan.daily_stop_pct / 100 * INITIAL:
                    break
                a.bal += r * risk
                traded = True
            if traded:
                a.days_traded += 1
            if INITIAL - a.bal >= plan.total_stop_pct / 100 * INITIAL:
                res.breaches += 1
                accts[i] = _Acct(stage="WAIT", wait=1)
                continue
            if a.stage == "P1" and a.bal >= INITIAL * (1 + plan.p1_target_pct / 100) \
                    and a.days_traded >= plan.min_trading_days:
                a.stage, a.wait, a.next_stage = "SETUP", plan.setup_days, "P2"
            elif a.stage == "P2" and a.bal >= INITIAL * (1 + plan.p2_target_pct / 100) \
                    and a.days_traded >= plan.min_trading_days:
                a.stage, a.wait, a.next_stage = "SETUP", plan.setup_days, "FUNDED"
            elif a.stage == "FUNDED":
                a.funded_days += 1
                if a.funded_days >= a.next_reward_day:
                    profit = a.bal - INITIAL
                    if profit >= plan.min_reward_profit_usd:
                        pay = plan.reward_ratio * profit
                        res.rewards += pay
                        bank += pay
                        if not a.refunded:
                            a.refunded = True
                            res.refunds += plan.fee
                            bank += plan.fee
                        if res.first_reward_week is None:
                            res.first_reward_week = day // 5
                        a.bal = INITIAL
                    a.next_reward_day = a.funded_days + plan.reward_every_trading_days

        if day % 5 == 4:   # Friday
            floor = plan.accounts * plan.fee
            pay = max(0.0, bank - floor) * plan.friday_share
            bank -= pay
            res.weekly_pay.append(pay)
    return res


@dataclass(frozen=True)
class Summary:
    edge: str
    expectancy_r: float
    risk_pct: float
    challenge_risk_pct: float
    first_reward_months_p50: float | None
    first_reward_months_p90: float | None
    no_reward_share: float
    net_per_month_p50: float
    net_per_month_p10: float
    weeks_paid_250_share: float
    friday_pay_p50_after_first: float
    breaches_per_year: float
    topped_up_p50: float


def simulate(edge: Edge, plan: Plan, weeks: int = 104, sims: int = 400, seed: int = 7) -> Summary:
    rng = random.Random(seed)
    firsts, nets, paid, pays, br, top = [], [], [], [], [], []
    none = 0
    for _ in range(sims):
        r = run_once(edge, plan, weeks, rng)
        months = weeks / 4.345
        nets.append((r.rewards + r.refunds - r.fees) / months)
        br.append(r.breaches / (weeks / 52))
        top.append(r.topped_up)
        if r.first_reward_week is None:
            none += 1
            continue
        firsts.append(r.first_reward_week / 4.345)
        after = r.weekly_pay[r.first_reward_week:]
        if after:
            paid.append(sum(p >= 250 for p in after) / len(after))
            pays.append(statistics.median(after))

    def q(xs: list[float], p: float) -> float | None:
        if not xs:
            return None
        xs = sorted(xs)
        return xs[min(len(xs) - 1, int(p * len(xs)))]

    return Summary(
        edge=edge.name,
        expectancy_r=round(edge.expectancy_r, 3),
        risk_pct=plan.risk_pct,
        challenge_risk_pct=plan.challenge_risk_pct or plan.risk_pct,
        first_reward_months_p50=_r(q(firsts, 0.5)),
        first_reward_months_p90=_r(q(firsts, 0.9)),
        no_reward_share=round(none / sims, 3),
        net_per_month_p50=round(q(nets, 0.5) or 0.0),
        net_per_month_p10=round(q(nets, 0.1) or 0.0),
        weeks_paid_250_share=round(statistics.mean(paid), 3) if paid else 0.0,
        friday_pay_p50_after_first=round(statistics.median(pays)) if pays else 0.0,
        breaches_per_year=round(statistics.mean(br), 2),
        topped_up_p50=round(q(top, 0.5) or 0.0),
    )


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 1)


# Hypothetical edges for planning. None of these is a measured TITAN result.
SCENARIOS = [
    Edge("no edge (costs only)", win_rate=0.40, payoff_r=1.5, trades_per_day=1.0),
    Edge("thin edge", win_rate=0.42, payoff_r=1.6, trades_per_day=1.0),
    Edge("modest edge", win_rate=0.45, payoff_r=1.7, trades_per_day=1.0),
    Edge("good edge", win_rate=0.48, payoff_r=1.8, trades_per_day=1.0),
    Edge("good edge, selective", win_rate=0.48, payoff_r=1.8, trades_per_day=0.5),
]


if __name__ == "__main__":  # pragma: no cover - manual research run
    import argparse
    import json
    from dataclasses import asdict

    ap = argparse.ArgumentParser()
    ap.add_argument("--sims", type=int, default=300)
    ap.add_argument("--weeks", type=int, default=104)
    args = ap.parse_args()
    plans = {
        "approved 0.25% everywhere": Plan(),
        "PROPOSAL 0.50% in challenge, 0.25% funded": Plan(challenge_risk_pct=0.50),
        "1 account, 0.25%": Plan(accounts=1),
    }
    out = []
    for pname, plan in plans.items():
        for e in SCENARIOS:
            s = asdict(simulate(e, plan, weeks=args.weeks, sims=args.sims))
            s["plan"] = pname
            out.append(s)
    print(json.dumps(out, indent=1))

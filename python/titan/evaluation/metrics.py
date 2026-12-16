"""Trade statistics, drawdown, open risk and exclusivity status from broker records."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from titan.common.records import (TITAN_MAGIC_MIN, Deal, EquityPoint, OpenPosition, Owner,
                                  PendingOrder, is_titan_magic, owner, sort_deals)

EPS = 1e-9


@dataclass(frozen=True)
class ClosedTrade:
    position_id: int
    magic: int
    owner: Owner
    symbol: str
    open_utc: datetime
    close_utc: datetime
    volume: float
    net: float          # profit + commission + swap + fee of every deal of the position


def closed_trades(deals: Iterable[Deal], journal: frozenset[int] = frozenset()) -> list[ClosedTrade]:
    """Positions that are fully closed, with their net result (all their deals' cash)."""
    by_pos: dict[int, list[Deal]] = defaultdict(list)
    for d in sort_deals(deals):
        if d.kind == "TRADE":
            by_pos[d.position_id].append(d)
    out = []
    for pid, ds in by_pos.items():
        vol, opened, closed_any = 0.0, 0.0, False
        for d in ds:
            if d.entry == "IN":
                vol += d.volume
                opened += d.volume
            elif d.entry in ("OUT", "OUT_BY"):
                vol -= d.volume
                closed_any = True
            elif d.entry == "INOUT":
                vol = d.volume - vol
                closed_any = True
        first_in = next((d for d in ds if d.entry in ("IN", "INOUT")), ds[0])
        if closed_any and vol <= EPS:
            out.append(ClosedTrade(pid, first_in.magic, owner(first_in.magic, pid, journal),
                                   first_in.symbol, ds[0].time_utc, ds[-1].time_utc, opened,
                                   round(sum(d.cash for d in ds), 2)))
    return sorted(out, key=lambda t: (t.close_utc, t.position_id))


def summarize(trades: list[ClosedTrade]) -> dict:
    wins = [t.net for t in trades if t.net > EPS]
    losses = [t.net for t in trades if t.net < -EPS]
    gp, gl = sum(wins), -sum(losses)
    return {
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": len(trades) - len(wins) - len(losses),
        "win_rate_pct": (len(wins) / len(trades) * 100) if trades else None,
        "gross_profit": round(gp, 2),
        "gross_loss": round(gl, 2),
        "profit_factor": (gp / gl) if gl > EPS else None,   # None: no losing trade (or no trades)
        "net": round(gp - gl, 2),
        "average_win": (gp / len(wins)) if wins else None,
        "average_loss": (-gl / len(losses)) if losses else None,
        "largest_loss": min(losses) if losses else None,
    }


def strategy_label(t: ClosedTrade) -> str:
    if t.owner is Owner.TITAN:
        return f"TITAN strategy {t.magic - TITAN_MAGIC_MIN}"
    if t.owner is Owner.FOREIGN:
        return f"other source (magic {t.magic})"
    return f"unverified TITAN magic {t.magic}"


def by_strategy(trades: list[ClosedTrade]) -> dict[str, dict]:
    groups: dict[str, list[ClosedTrade]] = defaultdict(list)
    for t in trades:
        groups[strategy_label(t)].append(t)
    return {k: summarize(v) for k, v in sorted(groups.items())}


def max_drawdown(deals: Iterable[Deal], snapshots: Iterable[EquityPoint], initial: float) -> dict:
    """Peak-to-trough on the closed-balance curve merged with recorded equity snapshots."""
    pts: list[tuple[datetime, float]] = []
    bal = 0.0
    for d in sort_deals(deals):
        bal += d.cash
        if bal > 0:
            pts.append((d.time_utc, bal))
    pts += [(s.time_utc, s.equity) for s in snapshots]
    pts.sort(key=lambda p: p[0])
    peak, worst, when = initial, 0.0, None
    for t, v in pts:
        peak = max(peak, v)
        if peak - v > worst:
            worst, when = peak - v, t
    return {"max_drawdown": round(worst, 2),
            "max_drawdown_pct_of_initial": worst / initial * 100 if initial else None,
            "at_utc": when, "points": len(pts),
            "basis": "closed balance after each deal + recorded equity snapshots (intraday equity "
                     "between them is not seen)"}


def _risk(side_buy: bool, ref: float, sl: float, volume: float,
          contract: tuple[float, float] | None) -> float | None:
    if sl <= 0 or contract is None:
        return None
    tick_size, tick_value_loss = contract
    if not (tick_size > 0 and tick_value_loss > 0):
        return None
    dist = (ref - sl) if side_buy else (sl - ref)
    return round(max(0.0, dist) / tick_size * tick_value_loss * volume, 2)


def open_risk(positions: list[OpenPosition], orders: list[PendingOrder],
              contract: dict[str, tuple[float, float]], journal: frozenset[int] = frozenset()) -> dict:
    """Loss to stop-loss from the current price (positions) or from the entry (pending orders).

    `contract`: symbol -> (tick_size, tick_value_loss). No stop-loss, or contract values unknown,
    means the loss is unbounded (None). Gaps and slippage past the stop are not included.
    """
    rows = []
    for p in positions:
        r = _risk(p.side == "BUY", p.price_current, p.sl, p.volume, contract.get(p.symbol))
        rows.append({"kind": "position", "ticket": p.ticket, "symbol": p.symbol, "side": p.side,
                     "volume": p.volume, "magic": p.magic,
                     "owner": owner(p.magic, p.identifier, journal).value,
                     "sl": p.sl or None, "floating": round(p.profit + p.swap, 2), "risk_to_sl": r})
    for o in orders:
        r = _risk(o.kind.startswith("BUY"), o.price_open, o.sl, o.volume, contract.get(o.symbol))
        rows.append({"kind": "pending order", "ticket": o.ticket, "symbol": o.symbol, "side": o.kind,
                     "volume": o.volume, "magic": o.magic, "owner": owner(o.magic, o.ticket, journal).value,
                     "sl": o.sl or None, "floating": 0.0, "risk_to_sl": r})
    totals: dict[str, dict] = {}
    for who in sorted({r["owner"] for r in rows} | {Owner.TITAN.value, Owner.FOREIGN.value}):
        mine = [r for r in rows if r["owner"] == who]
        bounded = [r["risk_to_sl"] for r in mine if r["risk_to_sl"] is not None]
        totals[who] = {"count": len(mine), "risk_to_sl": round(sum(bounded), 2),
                       "unbounded": sum(1 for r in mine if r["risk_to_sl"] is None)}
    return {"rows": rows, "totals": totals}


def exclusivity_status(last_audit: dict | None, deals: Iterable[Deal], positions: list[OpenPosition],
                       orders: list[PendingOrder], journal: frozenset[int] = frozenset()) -> dict:
    """Is TITAN still alone on the account? EXCLUSIVE only if the last stored audit said so and
    nothing foreign has appeared since (any foreign position, order or deal reverts it).

    `last_audit`: {"ts_utc": datetime, "verdict": str} from the database, or None.
    """
    deals = list(deals)
    fpos = [p for p in positions if owner(p.magic, p.identifier, journal) is not Owner.TITAN]
    ford = [o for o in orders if owner(o.magic, o.ticket, journal) is not Owner.TITAN]
    since = last_audit["ts_utc"] if last_audit else None
    fdeals = [d for d in deals if d.kind == "TRADE" and since is not None and d.time_utc >= since
              and owner(d.magic, d.position_id, journal) is not Owner.TITAN]
    magics: dict[int, set[str]] = defaultdict(set)
    for d in deals:
        if d.kind == "TRADE" and owner(d.magic, d.position_id, journal) is not Owner.TITAN:
            magics[d.magic].add(d.symbol)
    for p in fpos:
        magics[p.magic].add(p.symbol)
    if last_audit is None:
        verdict, why = "UNVERIFIED", "no exclusivity audit stored yet (python -m titan.audit)"
    elif last_audit["verdict"] != "EXCLUSIVE":
        verdict, why = "NOT_EXCLUSIVE", f"last audit verdict {last_audit['verdict']}"
    elif fpos or ford or fdeals:
        verdict, why = "NOT_EXCLUSIVE", "foreign activity since the last EXCLUSIVE audit"
    else:
        verdict, why = "EXCLUSIVE", "last audit EXCLUSIVE and nothing foreign since"
    return {"verdict": verdict, "reason": why, "last_audit_utc": since,
            "foreign_positions": len(fpos), "foreign_pending_orders": len(ford),
            "foreign_deals_since_audit": len(fdeals),
            "last_foreign_deal_utc": max((d.time_utc for d in deals if d.kind == "TRADE"
                                          and owner(d.magic, d.position_id, journal) is not Owner.TITAN),
                                         default=None),
            "magics_seen": {m: sorted(s) for m, s in sorted(magics.items())},
            "titan_range_clash": sorted(m for m in magics if is_titan_magic(m))}

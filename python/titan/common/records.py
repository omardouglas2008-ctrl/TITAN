"""Broker records (positions, pending orders, deals) as plain data, in UTC, with ownership.

MT5 reports deal, order and position times on the trade server's clock. They are converted with
the server UTC offset Omar confirmed (account file `server_utc_offset_s`), never an estimate.

Ownership (Omar 2026-12-14, docs/DECISIONS.md): TITAN-owned needs the TITAN magic range AND a
record in TITAN's own journal. The magic number alone proves nothing (any EA can use it), so it
is UNVERIFIED. Everything else is FOREIGN. TITAN never closes, modifies or otherwise touches a
position or order that is not TITAN-owned.

The converters are strict: a record missing a field raises, so incomplete broker data fails
closed instead of being read as zero.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable

# mql5/Include/TITAN/Core/Version.mqh TITAN_MAGIC_BASE / TITAN_MAGIC_MAX (parity test reads them).
TITAN_MAGIC_MIN, TITAN_MAGIC_MAX = 7_700_000, 7_700_099

# MetaTrader5 constants
DEAL_TYPE_BUY, DEAL_TYPE_SELL, DEAL_TYPE_BALANCE, DEAL_TYPE_CREDIT = 0, 1, 2, 3
DEAL_ENTRY = {0: "IN", 1: "OUT", 2: "INOUT", 3: "OUT_BY"}
POSITION_SIDE = {0: "BUY", 1: "SELL"}
ORDER_KIND = {0: "BUY", 1: "SELL", 2: "BUY_LIMIT", 3: "SELL_LIMIT", 4: "BUY_STOP",
              5: "SELL_STOP", 6: "BUY_STOP_LIMIT", 7: "SELL_STOP_LIMIT", 8: "CLOSE_BY"}


class Owner(str, Enum):
    TITAN = "TITAN"                          # TITAN magic AND in TITAN's journal
    UNVERIFIED = "UNVERIFIED_TITAN_MAGIC"    # TITAN magic, no journal record: not TITAN's
    FOREIGN = "FOREIGN"                      # another EA, a manual trade, anything else


def is_titan_magic(magic: int) -> bool:
    return TITAN_MAGIC_MIN <= magic <= TITAN_MAGIC_MAX


def owner(magic: int, position_id: int, journal: frozenset[int] | set[int] = frozenset()) -> Owner:
    """`journal`: position ids TITAN itself opened. TITAN has no order code yet (Phase 8), so the
    journal is empty and any TITAN-magic record is UNVERIFIED, which blocks like FOREIGN."""
    if is_titan_magic(magic):
        return Owner.TITAN if position_id in journal else Owner.UNVERIFIED
    return Owner.FOREIGN


def server_ms_to_utc(server_ms: int | float, server_utc_offset_s: int) -> datetime:
    return datetime.fromtimestamp(server_ms / 1000 - server_utc_offset_s, timezone.utc)


def utc_to_server_epoch_s(utc: datetime, server_utc_offset_s: int) -> int:
    """A UTC instant on the server clock, as the seconds MT5's history functions take."""
    return int(utc.timestamp()) + server_utc_offset_s


@dataclass(frozen=True)
class Deal:
    ticket: int
    order: int
    time_utc: datetime
    kind: str            # TRADE | BALANCE | CREDIT | OTHER
    type_code: int       # raw DEAL_TYPE
    entry: str | None    # IN | OUT | INOUT | OUT_BY for TRADE deals
    position_id: int
    magic: int
    symbol: str
    volume: float
    price: float
    profit: float
    commission: float
    swap: float
    fee: float
    comment: str = ""

    @property
    def cash(self) -> float:
        """Effect on balance. Credit is not balance (FTMO limits use balance and equity)."""
        return 0.0 if self.kind == "CREDIT" else self.profit + self.commission + self.swap + self.fee

    @property
    def opens(self) -> bool:
        return self.kind == "TRADE" and self.entry in ("IN", "INOUT")

    @property
    def closes(self) -> bool:
        return self.kind == "TRADE" and self.entry in ("OUT", "INOUT", "OUT_BY")


@dataclass(frozen=True)
class OpenPosition:
    ticket: int
    identifier: int      # position id (equals the ticket of the opening order on MT5)
    time_utc: datetime
    magic: int
    symbol: str
    side: str            # BUY | SELL
    volume: float
    price_open: float
    price_current: float
    sl: float            # 0 = no stop loss
    tp: float
    profit: float        # floating P/L in account currency
    swap: float
    comment: str = ""


@dataclass(frozen=True)
class PendingOrder:
    ticket: int
    time_utc: datetime
    magic: int
    symbol: str
    kind: str
    volume: float
    price_open: float
    sl: float
    tp: float
    comment: str = ""


@dataclass(frozen=True)
class EquityPoint:
    time_utc: datetime
    balance: float
    equity: float


def _ms(rec: Any, msc_name: str, sec_name: str) -> int:
    ms = getattr(rec, msc_name)
    return int(ms) if ms else int(getattr(rec, sec_name)) * 1000


def deal_from_mt5(d: Any, offset_s: int) -> Deal:
    t = int(d.type)
    kind = ("TRADE" if t in (DEAL_TYPE_BUY, DEAL_TYPE_SELL) else "BALANCE" if t == DEAL_TYPE_BALANCE
            else "CREDIT" if t == DEAL_TYPE_CREDIT else "OTHER")
    return Deal(ticket=int(d.ticket), order=int(d.order),
                time_utc=server_ms_to_utc(_ms(d, "time_msc", "time"), offset_s), kind=kind,
                type_code=t, entry=DEAL_ENTRY.get(int(d.entry)) if kind == "TRADE" else None,
                position_id=int(d.position_id), magic=int(d.magic), symbol=str(d.symbol),
                volume=float(d.volume), price=float(d.price), profit=float(d.profit),
                commission=float(d.commission), swap=float(d.swap), fee=float(d.fee),
                comment=str(d.comment))


def position_from_mt5(p: Any, offset_s: int) -> OpenPosition:
    return OpenPosition(ticket=int(p.ticket), identifier=int(p.identifier),
                        time_utc=server_ms_to_utc(_ms(p, "time_msc", "time"), offset_s),
                        magic=int(p.magic), symbol=str(p.symbol),
                        side=POSITION_SIDE.get(int(p.type), f"TYPE_{int(p.type)}"),
                        volume=float(p.volume), price_open=float(p.price_open),
                        price_current=float(p.price_current), sl=float(p.sl), tp=float(p.tp),
                        profit=float(p.profit), swap=float(p.swap), comment=str(p.comment))


def order_from_mt5(o: Any, offset_s: int) -> PendingOrder:
    return PendingOrder(ticket=int(o.ticket),
                        time_utc=server_ms_to_utc(_ms(o, "time_setup_msc", "time_setup"), offset_s),
                        magic=int(o.magic), symbol=str(o.symbol),
                        kind=ORDER_KIND.get(int(o.type), f"TYPE_{int(o.type)}"),
                        volume=float(o.volume_current), price_open=float(o.price_open),
                        sl=float(o.sl), tp=float(o.tp), comment=str(o.comment))


def sort_deals(deals: Iterable[Deal]) -> list[Deal]:
    return sorted(deals, key=lambda d: (d.time_utc, d.ticket))

"""FTMO trading-day boundaries.

FTMO resets the Maximum Daily Loss at 00:00 CE(S)T (Europe/Prague), which moves
against UTC and against the broker's server clock when daylight saving changes.
These helpers are the Python reference; the EA's MQL5 version will be tested
against the same cases.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

PRAGUE = ZoneInfo("Europe/Prague")


def _require_aware(ts: datetime) -> None:
    if ts.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")


def ftmo_day_start_utc(ts: datetime) -> datetime:
    """UTC instant of the 00:00 Prague midnight that starts ts's FTMO day."""
    _require_aware(ts)
    local = ts.astimezone(PRAGUE)
    midnight = datetime(local.year, local.month, local.day, tzinfo=PRAGUE)
    return midnight.astimezone(timezone.utc)


def ftmo_day_end_utc(ts: datetime) -> datetime:
    """UTC instant of the next Prague midnight (exclusive end of ts's FTMO day)."""
    _require_aware(ts)
    local = ts.astimezone(PRAGUE)
    nxt = (datetime(local.year, local.month, local.day) + timedelta(days=1))
    return nxt.replace(tzinfo=PRAGUE).astimezone(timezone.utc)


def ftmo_trading_date(ts: datetime) -> str:
    """ISO date (Prague calendar) that FTMO uses for ts."""
    _require_aware(ts)
    return ts.astimezone(PRAGUE).date().isoformat()

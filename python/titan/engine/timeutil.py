"""Integer-UTC time helpers shared bit-for-bit with mql5/Include/TITAN_Research/TimeRules.mqh.

Prague (FTMO day): EU rules, summer time from the last Sunday of March 01:00 UTC to the last
Sunday of October 01:00 UTC.
New York (gold's weekly session and US releases): US rules, summer time from the second Sunday of
March 02:00 local (07:00 UTC) to the first Sunday of November 02:00 local (06:00 UTC).

The two sets of rules disagree for ~3 weeks a year; both are computed independently and never
inferred from the broker clock.
"""
from __future__ import annotations

import calendar
from datetime import datetime, timezone

DAY = 86400


def _ymd(t: int) -> tuple[int, int, int, int]:
    d = datetime.fromtimestamp(t, tz=timezone.utc)
    return d.year, d.month, d.day, (d.weekday() + 1) % 7  # 0 = Sunday, like MQL5


def utc(y: int, m: int, d: int, hh: int = 0, mm: int = 0, ss: int = 0) -> int:
    return calendar.timegm((y, m, d, hh, mm, ss, 0, 0, 0))


def _last_sunday(year: int, month: int) -> int:
    t = utc(year, month, 31)
    return t - _ymd(t)[3] * DAY


def _nth_sunday(year: int, month: int, n: int) -> int:
    first = utc(year, month, 1)
    dow = _ymd(first)[3]
    return first + ((7 - dow) % 7) * DAY + (n - 1) * 7 * DAY


def prague_offset(t: int) -> int:
    y = _ymd(t)[0]
    start = _last_sunday(y, 3) + 3600
    end = _last_sunday(y, 10) + 3600
    return 7200 if start <= t < end else 3600


def new_york_offset(t: int) -> int:
    """Seconds to ADD to UTC to get New York local time (negative)."""
    y = _ymd(t)[0]
    start = _nth_sunday(y, 3, 2) + 7 * 3600      # 02:00 EST = 07:00 UTC
    end = _nth_sunday(y, 11, 1) + 6 * 3600       # 02:00 EDT = 06:00 UTC
    return -4 * 3600 if start <= t < end else -5 * 3600


def prague_day_start(t: int) -> int:
    local = t + prague_offset(t)
    midnight_local = local - local % DAY
    for off in (3600, 7200):
        cand = midnight_local - off
        if prague_offset(cand) == off:
            return cand
    return midnight_local - 3600  # unreachable for valid input


def prague_day_end(t: int) -> int:
    return prague_day_start(prague_day_start(t) + 26 * 3600)


def prague_date(t: int) -> str:
    return datetime.fromtimestamp(prague_day_start(t) + 6 * 3600, tz=timezone.utc).strftime("%Y-%m-%d")


def ny_local(t: int) -> int:
    return t + new_york_offset(t)


def weekly_close_utc(t: int) -> int:
    """Friday 17:00 New York at or after t's week (gold CFD weekly close convention).

    Research assumption, to be replaced by the verified broker session table: the actual
    broker's Friday close and Sunday reopen must be read from the new terminal (pending)."""
    # Friday of the New-York week (Sunday..Saturday) that contains t.
    local = ny_local(t)
    dow = _ymd(local)[3]
    cand_local = local - local % DAY + (5 - dow) * DAY + 17 * 3600
    return _ny_local_to_utc(cand_local)


def _ny_local_to_utc(local: int) -> int:
    cand = local + 5 * 3600
    if new_york_offset(cand) == -4 * 3600:
        cand = local + 4 * 3600
    return cand


def weekly_reopen_utc(t: int) -> int:
    """Sunday 18:00 New York at or before t (most recent reopen)."""
    local = ny_local(t)
    dow = _ymd(local)[3]
    cand = _ny_local_to_utc(local - local % DAY - dow * DAY + 18 * 3600)
    if cand > t:
        cand = _ny_local_to_utc(local - local % DAY - (dow + 7) * DAY + 18 * 3600)
    return cand


def weekend_entry_block(t: int, before_close_min: int = 120, after_open_min: int = 60) -> str | None:
    """Reason code when t is inside the approved no-new-entry windows around the weekly close,
    or inside the weekend itself; None otherwise."""
    local = ny_local(t)
    if _ymd(local)[3] == 0 and (local % DAY) < 18 * 3600:
        return "WEEKEND_CLOSED"           # Sunday before the 18:00 New York reopen
    close = weekly_close_utc(t)
    reopen = weekly_reopen_utc(t)
    if t >= close:
        return "WEEKEND_CLOSED"
    if t >= close - before_close_min * 60:
        return "WEEKEND_PRE_CLOSE"
    if reopen <= t < reopen + after_open_min * 60:
        return "WEEKEND_POST_REOPEN"
    return None


def session_of(t: int) -> str:
    h = (t % DAY) // 3600
    if h < 7:
        return "ASIA"
    if h < 12:
        return "LONDON"
    if h < 16:
        return "OVERLAP"
    if h < 21:
        return "NEWYORK"
    return "LATE"


SESSIONS = ("ASIA", "LONDON", "OVERLAP", "NEWYORK", "LATE")


# ---- broker server clock -> UTC (twin of TrServerToUtc) ------------------------------------------
SRV_UNVERIFIED, SRV_EET_EU_DST, SRV_NY_PLUS7, SRV_UTC, SRV_FIXED_PLUS2 = 0, 1, 2, 3, 4


def server_to_utc(s: int, rule: int) -> int:
    """Rule ids as in TimeRules.mqh. Returns -1 when the rule is unverified/unknown: callers must
    then refuse new entries (MISSING_FACT) and fall back to clock-free protective management."""
    if rule == SRV_EET_EU_DST:
        return s - (prague_offset(s - 3 * 3600) + 3600)
    if rule == SRV_NY_PLUS7:
        return _ny_local_to_utc(s - 7 * 3600)
    if rule == SRV_UTC:
        return s
    if rule == SRV_FIXED_PLUS2:
        return s - 2 * 3600
    return -1

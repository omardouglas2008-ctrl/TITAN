from datetime import datetime, timezone

import pytest

from titan.common.ftmo_time import ftmo_day_end_utc, ftmo_day_start_utc, ftmo_trading_date

UTC = timezone.utc


def test_winter_day_starts_23_utc():
    ts = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
    assert ftmo_day_start_utc(ts) == datetime(2026, 12, 12, 23, 0, tzinfo=UTC)
    assert ftmo_day_end_utc(ts) == datetime(2026, 12, 13, 23, 0, tzinfo=UTC)


def test_summer_day_starts_22_utc():
    ts = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    assert ftmo_day_start_utc(ts) == datetime(2026, 6, 30, 22, 0, tzinfo=UTC)


def test_late_utc_evening_belongs_to_next_prague_day():
    assert ftmo_trading_date(datetime(2026, 12, 13, 23, 30, tzinfo=UTC)) == "2026-12-14"
    assert ftmo_trading_date(datetime(2026, 7, 1, 22, 30, tzinfo=UTC)) == "2026-07-02"


def test_spring_forward_day_is_23_hours():
    # EU DST starts 2026-03-29 01:00 UTC.
    ts = datetime(2026, 3, 29, 12, 0, tzinfo=UTC)
    start, end = ftmo_day_start_utc(ts), ftmo_day_end_utc(ts)
    assert start == datetime(2026, 3, 28, 23, 0, tzinfo=UTC)
    assert end == datetime(2026, 3, 29, 22, 0, tzinfo=UTC)
    assert (end - start).total_seconds() == 23 * 3600


def test_fall_back_day_is_25_hours():
    # EU DST ends 2026-10-25 01:00 UTC.
    ts = datetime(2026, 10, 25, 12, 0, tzinfo=UTC)
    start, end = ftmo_day_start_utc(ts), ftmo_day_end_utc(ts)
    assert (end - start).total_seconds() == 25 * 3600


def test_naive_timestamp_rejected():
    with pytest.raises(ValueError):
        ftmo_day_start_utc(datetime(2026, 12, 13, 10, 0))

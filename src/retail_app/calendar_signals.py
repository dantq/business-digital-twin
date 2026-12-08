"""Decoupled retail calendar signals (2018-2035) independent of twin simulator."""
from datetime import date, timedelta
import math

# Gregorian dates of Vietnamese Lunar New Year (Tet) from 2018 through 2035
# to prevent silent post-2026 feature decay while remaining independent of twin.
TET_DATES = {
    2018: date(2018, 2, 16),
    2019: date(2019, 2, 5),
    2020: date(2020, 1, 25),
    2021: date(2021, 2, 12),
    2022: date(2022, 2, 1),
    2023: date(2023, 1, 22),
    2024: date(2024, 2, 10),
    2025: date(2025, 1, 29),
    2026: date(2026, 2, 17),
    2027: date(2027, 2, 6),
    2028: date(2028, 1, 26),
    2029: date(2029, 2, 13),
    2030: date(2030, 2, 3),
    2031: date(2031, 1, 23),
    2032: date(2032, 2, 11),
    2033: date(2033, 1, 31),
    2034: date(2034, 2, 19),
    2035: date(2035, 2, 8),
}


def _tet_distance(day):
    """Return signed days until the nearest Tet holiday (or 999 outside range)."""
    best = 999
    for year in (day.year - 1, day.year, day.year + 1):
        tet = TET_DATES.get(year)
        if tet is not None:
            dist = (tet - day).days
            if abs(dist) < abs(best):
                best = dist
    return best


def holiday_phase(day):
    """Return 3 mutually exclusive Tet indicators: 1-7d before, 8-14d before, Tet window."""
    distance = _tet_distance(day)
    return (
        int(1 <= distance <= 7),
        int(8 <= distance <= 14),
        int(-3 <= distance <= 0),
    )


def classic_calendar(day):
    """Return 5 generic cyclic weekday/annual seasonality and month features."""
    return [
        math.sin(2.0 * math.pi * day.weekday() / 7.0),
        math.cos(2.0 * math.pi * day.weekday() / 7.0),
        math.sin(2.0 * math.pi * (day.timetuple().tm_yday - 1) / 365.25),
        math.cos(2.0 * math.pi * (day.timetuple().tm_yday - 1) / 365.25),
        day.month / 12.0,
    ]


def retail_calendar(day):
    """Return 11 backward-compatible calendar features for retail forecasting."""
    return classic_calendar(day) + [
        int(day.day in (10, 20)),
        int(day.month in (11, 12)),
        int(day.month in (5, 6)),
        *holiday_phase(day),
    ]


def horizon_target_calendar(day):
    """Return 15 rich target-day features for horizon-aware global panel ML models."""
    month_days = 31.0 if day.month in (1, 3, 5, 7, 8, 10, 12) else (28.0 if day.month == 2 else 30.0)
    dom_angle = 2.0 * math.pi * (day.day - 1) / month_days
    is_weekend = int(day.weekday() >= 5)
    is_month_end = int((day + timedelta(days=1)).month != day.month or day.day >= 28)
    is_payday = int(day.day in (1, 5, 10, 15, 20, 25))
    return classic_calendar(day) + [
        math.sin(dom_angle),
        math.cos(dom_angle),
        is_weekend,
        is_month_end,
        is_payday,
        int(day.day in (10, 20)),
        int(day.month in (11, 12)),
        *holiday_phase(day),
    ]


def known_calendar_event(day):
    """Return a concise Vietnamese label if a date matches a known retail/holiday event."""
    distance = _tet_distance(day)
    if -3 <= distance <= 0:
        return 'Kỳ nghỉ Tết Âm lịch'
    if 1 <= distance <= 7:
        return 'Tuần cao điểm giáp Tết'
    if 8 <= distance <= 14:
        return '2 tuần trước Tết'
    if day.day in (10, 20):
        return 'Ngày khuyến mãi định kỳ (10/20)'
    if day.month == 12 and day.day >= 24:
        return 'Cuối năm / Giáng sinh'
    return None

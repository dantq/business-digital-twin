"""Known calendar signals used by the V4 retail simulator and forecast features."""
from datetime import date

TET_DATES = {
    2022: date(2022, 2, 1),
    2023: date(2023, 1, 22),
    2024: date(2024, 2, 10),
    2025: date(2025, 1, 29),
    2026: date(2026, 2, 17),
}


def holiday_phase(day):
    """Return three mutually exclusive indicators around the simulated Tet."""
    tet = TET_DATES.get(day.year)
    distance = (tet-day).days if tet else 999
    return (int(1 <= distance <= 7), int(8 <= distance <= 14),
            int(-3 <= distance <= 0))

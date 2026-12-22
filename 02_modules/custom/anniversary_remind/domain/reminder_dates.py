from calendar import isleap
from datetime import date, timedelta


def occurrence_for_year(event_date: date, year: int) -> date:
    if event_date.month == 2 and event_date.day == 29 and not isleap(year):
        return date(year, 2, 28)
    return date(year, event_date.month, event_date.day)


def active_occurrences(
    event_date: date, today: date, lead_days: int
) -> tuple[tuple[int, date, date], ...]:
    candidates = []
    for year in (today.year, today.year + 1):
        occurrence = occurrence_for_year(event_date, year)
        if occurrence < event_date:
            continue
        reminder = occurrence - timedelta(days=lead_days)
        if reminder <= today <= occurrence:
            candidates.append((year, occurrence, reminder))
    return tuple(candidates)

"""Pure annual date rules from the anniversary reminder contract."""

import sys
import unittest
from datetime import date
from pathlib import Path


def _load_reminder_dates():
    domain_dir = str(Path(__file__).resolve().parents[1] / "domain")
    added = domain_dir not in sys.path
    if added:
        sys.path.insert(0, domain_dir)
    try:
        import reminder_dates

        return reminder_dates
    finally:
        if added:
            sys.path.remove(domain_dir)


REMINDER_DATES = _load_reminder_dates()


class TestReminderDatesPure(unittest.TestCase):
    def test_leap_day_uses_february_28_in_non_leap_year(self):
        """AC-09: A 29 February event uses 28 February in other years."""
        self.assertEqual(
            REMINDER_DATES.occurrence_for_year(date(2020, 2, 29), 2025),
            date(2025, 2, 28),
        )
        self.assertEqual(
            list(
                REMINDER_DATES.active_occurrences(
                    date(2020, 2, 29), date(2025, 2, 14), 14
                )
            ),
            [(2025, date(2025, 2, 28), date(2025, 2, 14))],
        )

    def test_late_run_stops_after_occurrence(self):
        """AC-10: A missed run is valid through the event date only."""
        event = date(2020, 3, 2)
        self.assertEqual(
            list(REMINDER_DATES.active_occurrences(event, date(2025, 3, 1), 14)),
            [(2025, date(2025, 3, 2), date(2025, 2, 16))],
        )
        self.assertFalse(
            list(REMINDER_DATES.active_occurrences(event, date(2025, 3, 3), 14))
        )

    def test_new_year_window_selects_next_occurrence(self):
        """AC-15 AC-21: A December reminder targets next year's event."""
        self.assertEqual(
            list(
                REMINDER_DATES.active_occurrences(
                    date(2020, 1, 5), date(2024, 12, 25), 14
                )
            ),
            [(2025, date(2025, 1, 5), date(2024, 12, 22))],
        )

    def test_future_original_date_blocks_early_reminder(self):
        """AC-21: The first occurrence starts at its lead date, not earlier."""
        self.assertFalse(
            list(
                REMINDER_DATES.active_occurrences(
                    date(2027, 1, 5), date(2026, 12, 20), 14
                )
            )
        )

    def test_first_occurrence_starts_on_reminder_date(self):
        """AC-04 AC-21: First annual event is eligible at its lead date."""
        self.assertEqual(
            list(
                REMINDER_DATES.active_occurrences(
                    date(2026, 12, 25), date(2026, 12, 11), 14
                )
            ),
            [(2026, date(2026, 12, 25), date(2026, 12, 11))],
        )

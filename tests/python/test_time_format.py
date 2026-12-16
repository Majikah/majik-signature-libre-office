"""Tests for localized relative timestamps used by native UNO panels."""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.time_format import format_relative_datetime


class RelativeDateTimeTests(unittest.TestCase):
    def setUp(self):
        self.manila = timezone(timedelta(hours=8))

    def test_recent_timestamp_uses_relative_label_and_local_absolute_tooltip(self):
        now = datetime(2026, 12, 12, 21, 9, tzinfo=self.manila)
        with patch("majik_signature.time_format._uses_24_hour_clock", return_value=False):
            rendered = format_relative_datetime("2026-12-12T13:00:00.000Z", now=now)

        self.assertEqual(
            rendered,
            ("9 mins ago", "December 12, 2026 | 9:00 PM"),
        )

    def test_future_timestamp_uses_in_prefix(self):
        now = datetime(2026, 12, 12, 21, 0, tzinfo=self.manila)
        with patch("majik_signature.time_format._uses_24_hour_clock", return_value=False):
            rendered = format_relative_datetime("2026-12-12T13:05:00Z", now=now)
        self.assertEqual(rendered[0], "in 5 mins")

    def test_single_minute_and_hour_use_singular_units(self):
        now = datetime(2026, 12, 12, 21, 0, tzinfo=self.manila)
        with patch("majik_signature.time_format._uses_24_hour_clock", return_value=False):
            one_minute = format_relative_datetime("2026-12-12T12:59:00Z", now=now)
            one_hour = format_relative_datetime("2026-12-12T12:00:00Z", now=now)
        self.assertEqual(one_minute[0], "1 min ago")
        self.assertEqual(one_hour[0], "1 hour ago")

    def test_non_datetime_values_are_left_for_the_caller_to_render(self):
        for value in (None, "", "—", "Timestamp recorded in the envelope", "not-a-date"):
            with self.subTest(value=value):
                self.assertIsNone(format_relative_datetime(value))

    def test_naive_iso_values_are_interpreted_as_utc(self):
        now = datetime(2026, 12, 12, 21, 9, tzinfo=self.manila)
        with patch("majik_signature.time_format._uses_24_hour_clock", return_value=False):
            rendered = format_relative_datetime("2026-12-12T13:00:00", now=now)
        self.assertEqual(rendered[1], "December 12, 2026 | 9:00 PM")

    def test_active_locale_can_select_twenty_four_hour_display(self):
        now = datetime(2026, 12, 12, 21, 9, tzinfo=self.manila)
        with patch("majik_signature.time_format._uses_24_hour_clock", return_value=True):
            rendered = format_relative_datetime("2026-12-12T13:00:00Z", now=now)
        self.assertEqual(rendered[1], "December 12, 2026 | 21:00")


if __name__ == "__main__":
    unittest.main()

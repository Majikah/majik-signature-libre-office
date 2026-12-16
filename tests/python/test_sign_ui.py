"""Tests for Writer signing wizard expiry presets and expected signer filtering."""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.sign_ui import (
    eligible_expected_signer_contacts,
    expiration_to_utc,
)


class SignWizardConfigurationTests(unittest.TestCase):
    def test_expiration_can_be_disabled(self):
        self.assertIsNone(expiration_to_utc(False, "7d"))

    def test_quick_hour_and_day_presets_convert_to_utc(self):
        now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(
            expiration_to_utc(True, "24h", now=now),
            "2026-12-17T04:00:00.000Z",
        )
        self.assertEqual(
            expiration_to_utc(True, "7d", now=now),
            "2026-12-23T04:00:00.000Z",
        )

    def test_calendar_month_preset_clamps_to_last_day_of_target_month(self):
        now = datetime(2026, 1, 31, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(
            expiration_to_utc(True, "1y", now=now),
            "2027-01-31T04:00:00.000Z",
        )
        self.assertEqual(
            expiration_to_utc(True, "6mo", now=now),
            "2026-07-31T04:00:00.000Z",
        )
        self.assertEqual(
            expiration_to_utc(
                True,
                "custom",
                "2026-02-28 12:00",
                now=now,
            ),
            "2026-02-28T04:00:00.000Z",
        )

    def test_calendar_month_and_year_presets_match_desktop_date_rollover(self):
        august_end = datetime(2026, 8, 31, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(
            expiration_to_utc(True, "6mo", now=august_end),
            "2027-03-03T04:00:00.000Z",
        )

        leap_day = datetime(2024, 2, 29, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(
            expiration_to_utc(True, "1y", now=leap_day),
            "2025-03-01T04:00:00.000Z",
        )

    def test_custom_expiration_requires_local_datetime_and_future_time(self):
        now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
            expiration_to_utc(True, "custom", "not a date", now=now)
        with self.assertRaisesRegex(ValueError, "future"):
            expiration_to_utc(True, "custom", "2026-12-16 11:00", now=now)

    def test_unknown_expiration_preset_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "preset"):
            expiration_to_utc(True, "tomorrow", now=datetime.now(timezone.utc))

    def test_expected_signers_require_both_default_hybrid_public_keys(self):
        contacts = [
            {"id": "alice", "algorithms": ["classic:ed25519", "pq:ml-dsa-87"]},
            {"id": "bob", "algorithms": ["classic:ed25519"]},
            {"id": "charlie", "algorithms": ["pq:ml-dsa-87"]},
            {"id": "dana", "algorithms": ["classic:ed25519", "pq:ml-dsa-87", "classic:x25519"]},
        ]
        self.assertEqual(
            [contact["id"] for contact in eligible_expected_signer_contacts(contacts)],
            ["alice", "dana"],
        )


if __name__ == "__main__":
    unittest.main()

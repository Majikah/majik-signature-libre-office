"""Tests for Writer signing wizard expiry presets and expected signer filtering."""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.sign_ui import (
    _execute_with_disposal,
    _wizard_action_callbacks,
    eligible_expected_signer_contacts,
    expiration_to_utc,
    search_expected_signer_contacts,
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

    def test_custom_date_and_time_fields_convert_to_sdk_utc_timestamp(self):
        now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(
            expiration_to_utc(
                True,
                "custom",
                {"year": 2027, "month": 1, "day": 15, "hour": 8, "minute": 30},
                now=now,
            ),
            "2027-01-15T08:30:00.000Z",
        )

    def test_custom_date_and_time_fields_reject_invalid_calendar_values(self):
        with self.assertRaisesRegex(ValueError, "valid custom expiration"):
            expiration_to_utc(
                True,
                "custom",
                {"year": 2027, "month": 2, "day": 30, "hour": 8, "minute": 30},
                now=datetime(2026, 12, 16, tzinfo=timezone.utc),
            )

    def test_fuzzy_contact_search_ranks_typo_matches_and_excludes_selected_contacts(self):
        contacts = [
            {"id": "alice", "label": "Alice Fabian", "fingerprint": "fingerprint-alice"},
            {"id": "bob", "label": "Bob Smith", "fingerprint": "fingerprint-bob"},
            {"id": "carol", "label": "Carol Jones", "fingerprint": "fingerprint-carol"},
        ]
        results = search_expected_signer_contacts(contacts, "Alcie", selected_ids=["bob"])
        self.assertEqual([item["id"] for item in results], ["alice"])

    def test_fingerprint_search_preserves_case_sensitive_base64_identity(self):
        contacts = [
            {"id": "alice", "label": "Alice", "fingerprint": "AbCdEfGh12345678"},
        ]
        self.assertEqual(
            [item["id"] for item in search_expected_signer_contacts(contacts, "AbCdEfGh")],
            ["alice"],
        )
        self.assertEqual(
            search_expected_signer_contacts(contacts, "abcdefgh"),
            [],
        )

    def test_contact_search_matches_fingerprint_substrings_and_public_key_hits(self):
        contacts = [
            {"id": "alice", "label": "Alice", "fingerprint": "abc123456789"},
            {"id": "bob", "label": "Bob", "fingerprint": "def987654321"},
        ]
        fingerprint_results = search_expected_signer_contacts(contacts, "123456")
        self.assertEqual([item["id"] for item in fingerprint_results], ["alice"])
        public_key_results = search_expected_signer_contacts(
            contacts, "AQIDBAUGCA", public_key_matches=["bob"]
        )
        self.assertEqual([item["id"] for item in public_key_results], ["bob"])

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



class SignWizardCallbackTests(unittest.TestCase):
    def test_all_registered_button_callbacks_exist_and_set_expected_actions(self):
        state = {"action": "cancel"}
        callbacks = _wizard_action_callbacks(
            state,
            go_back=lambda: None,
            go_next=lambda: None,
            update_expiry_controls=lambda: None,
        )

        self.assertTrue(
            {"back", "next", "sign", "cancel", "manage_contacts",
             "seal_existing", "expiry_enabled", "expiry_preset"}.issubset(callbacks)
        )

        expected_actions = {
            "sign": "sign",
            "cancel": "cancel",
            "manage_contacts": "manage_contacts",
            "seal_existing": "seal_existing",
        }
        for callback_name, expected_action in expected_actions.items():
            with self.subTest(callback=callback_name):
                state["action"] = "unchanged"
                callbacks[callback_name]()
                self.assertEqual(state["action"], expected_action)


class SignWizardDialogLifecycleTests(unittest.TestCase):
    def test_dialog_is_disposed_when_listener_registration_fails(self):
        class FakeDialog:
            def __init__(self):
                self.disposed = False

            def dispose(self):
                self.disposed = True

        dialog = FakeDialog()

        def fail_during_listener_registration():
            raise RuntimeError("UNO listener registration failed")

        with self.assertRaisesRegex(RuntimeError, "listener registration failed"):
            _execute_with_disposal(dialog, fail_during_listener_registration)

        self.assertTrue(dialog.disposed)


if __name__ == "__main__":
    unittest.main()

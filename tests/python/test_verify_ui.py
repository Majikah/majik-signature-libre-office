"""Unit tests for verification mode readiness and explicit identity selection."""

import sys
import unittest
from pathlib import Path

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.verify_ui import (
    verification_identity_selection,
    verification_mode_ready,
    verification_mode_visibility,
)


class VerifyUiReadinessTests(unittest.TestCase):
    def test_tofu_needs_no_account_or_contact(self):
        self.assertTrue(verification_mode_ready("tofu", [], [], -1, -1))

    def test_self_mode_requires_a_loaded_account_selection(self):
        accounts = [{"fingerprint": "account-one"}, {"fingerprint": "account-two"}]
        self.assertFalse(verification_mode_ready("account", [], [], -1, -1))
        self.assertFalse(verification_mode_ready("account", accounts, [], -1, -1))
        self.assertTrue(verification_mode_ready("account", accounts, [], 0, -1))
        self.assertTrue(verification_mode_ready("account", accounts, [], 1, -1))
        self.assertFalse(verification_mode_ready("account", accounts, [], 2, -1))

    def test_contact_mode_requires_an_explicit_saved_contact_selection(self):
        contacts = [{"id": "alice"}, {"id": "bob"}]
        self.assertFalse(verification_mode_ready("contact", [], [], -1, -1))
        self.assertFalse(verification_mode_ready("contact", [], contacts, -1, -1))
        self.assertTrue(verification_mode_ready("contact", [], contacts, -1, 0))
        self.assertTrue(verification_mode_ready("contact", [], contacts, -1, 1))
        self.assertFalse(verification_mode_ready("contact", [], contacts, -1, 2))


    def test_account_mode_shows_account_picker_and_hides_other_identity_controls(self):
        visible = verification_mode_visibility(
            "account", [{"fingerprint": "account-one"}], [{"id": "contact-one"}]
        )
        self.assertTrue(visible["account_label"])
        self.assertTrue(visible["accounts"])
        self.assertFalse(visible["contact_label"])
        self.assertFalse(visible["contacts"])
        self.assertFalse(visible["tofu_note"])

    def test_filtered_identity_modes_show_search_and_no_result_states(self):
        accounts = [{"fingerprint": "account-one"}]
        contacts = [{"id": "alice"}]
        account_visible = verification_mode_visibility(
            "account", accounts, contacts, filtered_accounts=[], filtered_contacts=contacts
        )
        self.assertTrue(account_visible["account_search"])
        self.assertTrue(account_visible["account_no_results"])
        self.assertFalse(account_visible["accounts"])
        self.assertFalse(account_visible["contact_search"])

        contact_visible = verification_mode_visibility(
            "contact", accounts, contacts, filtered_accounts=accounts, filtered_contacts=[]
        )
        self.assertTrue(contact_visible["contact_search"])
        self.assertTrue(contact_visible["contact_no_results"])
        self.assertFalse(contact_visible["contacts"])
        self.assertFalse(contact_visible["account_search"])

    def test_empty_account_mode_exposes_manage_keys_action(self):
        visible = verification_mode_visibility("account", [], [])
        self.assertTrue(visible["account_empty"])
        self.assertTrue(visible["manage_keys"])
        self.assertFalse(visible["accounts"])

    def test_selected_account_is_forwarded_to_verification(self):
        accounts = [{"fingerprint": "account-one"}, {"fingerprint": "account-two"}]
        self.assertEqual(
            verification_identity_selection("account", accounts, [], 1, -1),
            {"mode": "account", "account_fingerprint": "account-two"},
        )
        self.assertIsNone(verification_identity_selection("account", accounts, [], -1, -1))
        self.assertIsNone(
            verification_identity_selection("account", [{"fingerprint": ""}], [], 0, -1)
        )

    def test_contact_mode_shows_picker_and_forwards_contact_id(self):
        contacts = [{"id": "alice"}, {"id": "bob"}]
        visible = verification_mode_visibility("contact", [], contacts)
        self.assertTrue(visible["contact_label"])
        self.assertTrue(visible["contacts"])
        self.assertFalse(visible["accounts"])
        self.assertEqual(
            verification_identity_selection("contact", [], contacts, -1, 1),
            {"mode": "contact", "contact_id": "bob"},
        )
        self.assertIsNone(verification_identity_selection("contact", [], contacts, -1, -1))

    def test_tofu_mode_has_no_identity_picker_and_needs_no_selection(self):
        visible = verification_mode_visibility("tofu", [], [])
        self.assertTrue(visible["tofu_note"])
        self.assertFalse(visible["accounts"])
        self.assertFalse(visible["contacts"])
        self.assertEqual(
            verification_identity_selection("tofu", [], [], -1, -1),
            {"mode": "tofu"},
        )

    def test_unknown_mode_never_enables_verification(self):
        self.assertFalse(verification_mode_ready("other", [], [], 0, 0))


if __name__ == "__main__":
    unittest.main()

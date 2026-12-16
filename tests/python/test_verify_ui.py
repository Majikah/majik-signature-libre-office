"""Unit tests for verification mode readiness and explicit identity selection."""

import sys
import unittest
from pathlib import Path

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.verify_ui import verification_mode_ready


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

    def test_unknown_mode_never_enables_verification(self):
        self.assertFalse(verification_mode_ready("other", [], [], 0, 0))


if __name__ == "__main__":
    unittest.main()

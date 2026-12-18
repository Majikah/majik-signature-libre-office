"""Regression tests for the Home panel's local account selector and product copy."""

import pathlib
import unittest

from majik_signature.ui import (
    _home_account_label,
    _home_account_status,
    _home_selected_index,
    about_message,
)


UI_SOURCE = (
    pathlib.Path(__file__).resolve().parents[2]
    / "extension/python/majik_signature/ui.py"
).read_text(encoding="utf-8")


class HomeOnboardingUxTests(unittest.TestCase):
    def test_empty_home_offers_account_setup_instead_of_empty_key_warning(self):
        self.assertIn("Click here to setup your account", UI_SOURCE)
        self.assertIn('callbacks["setup_account"]()', UI_SOURCE)
        self.assertNotIn("No local keys yet.", UI_SOURCE)
        self.assertIn("show_setup = not accounts and bool(account_setup_available)", UI_SOURCE)

    def test_file_menu_sign_and_seal_share_account_onboarding(self):
        component_source = (
            pathlib.Path(__file__).resolve().parents[2]
            / "extension/python/majik_signature/component.py"
        ).read_text(encoding="utf-8")
        self.assertEqual(
            component_source.count("select_account_for_document_action("),
            2,
        )


class HomeAccountSelectorTests(unittest.TestCase):
    def setUp(self):
        self.accounts = [
            {
                "label": "Personal Signing Key",
                "fingerprint": "personal-fingerprint",
                "locked": True,
                "can_sign_with_default_hybrid_profile": False,
                "missing_hybrid_signing_keys": [],
            },
            {
                "label": "Business Signing Key",
                "fingerprint": "business-fingerprint",
                "locked": False,
                "can_sign_with_default_hybrid_profile": True,
                "missing_hybrid_signing_keys": [],
            },
        ]

    def test_active_account_is_highlighted(self):
        self.assertEqual(
            _home_selected_index(self.accounts, "business-fingerprint"),
            1,
        )

    def test_first_account_is_highlighted_without_an_active_selection(self):
        self.assertEqual(_home_selected_index(self.accounts, None), 0)

    def test_first_account_is_fallback_when_active_selection_is_missing(self):
        self.assertEqual(_home_selected_index(self.accounts, "missing"), 0)

    def test_empty_account_list_has_no_selection(self):
        self.assertEqual(_home_selected_index([], None), -1)

    def test_account_rows_expose_name_and_locked_state(self):
        label = _home_account_label(self.accounts[0])
        self.assertIn("Personal Signing Key", label)
        self.assertIn("LOCKED", label)

    def test_status_explains_that_locked_key_is_unlocked_when_signing(self):
        status = _home_account_status(self.accounts[0])
        self.assertIn("LOCKED", status)
        self.assertIn("passphrase will be requested", status)

    def test_ready_account_status_is_descriptive(self):
        status = _home_account_status(self.accounts[1])
        self.assertIn("Business Signing Key", status)
        self.assertIn("READY TO SIGN", status)

    def test_about_copy_uses_product_and_brand_taglines_and_company_identity(self):
        copy = about_message()
        for required in (
            "Powered by the Majikah SDK.",
            "ML-DSA-87 (NIST FIPS 204)",
            "local",
            "Majikah Solutions OPC",
            "Apache 2.0",
            "1.0.0",
        ):
            with self.subTest(required=required):
                self.assertIn(required, copy)


if __name__ == "__main__":
    unittest.main()

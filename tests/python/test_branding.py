"""Regression checks for the native UNO shell's brand tokens."""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
UI_SOURCE = (ROOT / "extension/python/majik_signature/ui.py").read_text(encoding="utf-8")
ACCOUNT_UI_SOURCE = (ROOT / "extension/python/majik_signature/account_ui.py").read_text(encoding="utf-8")
TRUSTED_UI_SOURCE = (ROOT / "extension/python/majik_signature/trusted_signer_ui.py").read_text(encoding="utf-8")


class BrandingTests(unittest.TestCase):
    def test_desktop_palette_is_reused(self):
        for token in ("0xEA7F05", "0xF8EEE2", "0xF2E0CB", "0x272525"):
            with self.subTest(token=token):
                self.assertIn(token, UI_SOURCE)

    def test_fira_sans_is_requested_with_host_fallback(self):
        self.assertIn('FONT_NAME = "Fira Sans"', UI_SOURCE)
        self.assertIn("best-effort", UI_SOURCE)
        self.assertIn("installed font", UI_SOURCE)

    def test_control_geometry_uses_appfont_units(self):
        self.assertIn('("PositionX", x)', UI_SOURCE)
        self.assertIn('("Width", width)', UI_SOURCE)
        self.assertIn("MeasureUnit.APPFONT", UI_SOURCE)
        self.assertNotIn("x * 100", UI_SOURCE)
        self.assertNotIn("width * 100", UI_SOURCE)

    def test_listener_owned_form_buttons_do_not_use_builtin_ok_cancel(self):
        for source in (UI_SOURCE, ACCOUNT_UI_SOURCE, TRUSTED_UI_SOURCE):
            self.assertNotIn("PushButtonType=", source)

    def test_main_and_about_panels_load_optional_packaged_brand_logo(self):
        self.assertIn('_add_brand_logo(model, context, "brand_logo"', UI_SOURCE)
        self.assertIn('os.path.join(package_root, "assets", "icon.png")', UI_SOURCE)
        self.assertIn('Align=1', UI_SOURCE)

    def test_home_panel_has_a_quick_key_selector_with_soft_orange_highlight(self):
        self.assertIn('model.insertByName("accounts", list_model)', UI_SOURCE)
        self.assertIn('HighlightColor', UI_SOURCE)
        self.assertIn('HighlightTextColor', UI_SOURCE)
        self.assertIn('0xA25718', UI_SOURCE)
        self.assertIn('0xFFF5E8', UI_SOURCE)
        self.assertIn('addMouseListener(account_activation_listener)', UI_SOURCE)
        self.assertIn('ClickCount', UI_SOURCE)

    def test_brand_and_product_taglines_are_distinct_and_present(self):
        self.assertIn('Sign. Verify. Trust the Chain.', UI_SOURCE)
        self.assertIn('Just like Majik.', UI_SOURCE)
        self.assertIn('"Just like Majik."', UI_SOURCE)

    def test_signing_action_uses_highlighted_account_and_is_available_when_locked(self):
        self.assertIn('sign_document_callback(account.get("fingerprint"))', UI_SOURCE)
        component = (ROOT / "extension/python/majik_signature/component.py").read_text(encoding="utf-8")
        self.assertIn('can_sign_document = bool(accounts)', component)
        self.assertIn('unlock_account_for_signing(', component)
        self.assertIn('client.request("account_select", fingerprint=fingerprint)', component)

    def test_home_footer_is_user_facing_not_internal_release_status(self):
        self.assertIn('YOUR KEYS STAY LOCAL', UI_SOURCE)
        self.assertNotIn('MAJIKAH  ·  LOCAL-FIRST  ·  PRE-ALPHA', UI_SOURCE)


if __name__ == "__main__":
    unittest.main()

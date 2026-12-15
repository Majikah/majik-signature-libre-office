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

    def test_signing_actions_are_disabled_in_dashboard(self):
        self.assertIn('("sign_document", "Sign Document"', UI_SOURCE)
        self.assertIn('("verify_document", "Verify Document"', UI_SOURCE)
        self.assertIn("Enabled=enabled", UI_SOURCE)


if __name__ == "__main__":
    unittest.main()

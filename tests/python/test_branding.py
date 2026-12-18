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

    def test_shared_field_value_component_is_reused_by_sign_review_and_results(self):
        field_ui = (ROOT / "extension/python/majik_signature/field_ui.py").read_text(encoding="utf-8")
        sign_ui = (ROOT / "extension/python/majik_signature/sign_ui.py").read_text(encoding="utf-8")
        result_ui = (ROOT / "extension/python/majik_signature/result_ui.py").read_text(encoding="utf-8")
        self.assertIn("def add_field_value_pair(", field_ui)
        self.assertIn("horizontal_padding=10", field_ui)
        self.assertIn("add_field_value_pair(", sign_ui)
        self.assertIn("add_field_value_pair(", result_ui)

    def test_native_display_values_use_one_filled_text_control_with_inline_padding(self):
        field_ui = (ROOT / "extension/python/majik_signature/field_ui.py").read_text(encoding="utf-8")
        self.assertIn("BackgroundColor=surface_color", field_ui)
        self.assertIn("format_field_value(value, horizontal_padding)", field_ui)
        self.assertIn("return label_name, value_name", field_ui)
        self.assertNotIn("surface_name", field_ui)
        self.assertIn("\\u00a0", field_ui)


    def test_verification_technical_payload_uses_edit_control_text_property(self):
        result_ui = (ROOT / "extension/python/majik_signature/result_ui.py").read_text(encoding="utf-8")
        self.assertIn('"technical_table_heading"', result_ui)
        self.assertIn('"technical_field_header"', result_ui)
        self.assertIn('"technical_value_header"', result_ui)
        self.assertIn("def _technical_table_rows(", result_ui)

    def test_extension_descriptor_declares_a_localized_description_file(self):
        descriptor = (ROOT / "extension/description.xml").read_text(encoding="utf-8")
        self.assertIn('xlink:href="description/desc_en.txt"', descriptor)
        description = ROOT / "extension/description/desc_en.txt"
        self.assertTrue(description.is_file())
        content = description.read_text(encoding="utf-8")
        self.assertIn("Ed25519 with ML-DSA-87", content)
        self.assertIn("saved local Writer, Calc, Impress, and Draw documents", content)
        manifest = (ROOT / "extension/META-INF/manifest.xml").read_text(encoding="utf-8")
        self.assertIn('manifest:full-path="description/desc_en.txt"', manifest)
        self.assertIn('manifest:media-type="text/plain"', manifest)

    def test_extension_descriptor_declares_the_packaged_png_icon(self):
        descriptor = (ROOT / "extension/description.xml").read_text(encoding="utf-8")
        self.assertIn('<icon>', descriptor)
        self.assertIn('xlink:href="assets/icon.png"', descriptor)

    def test_startup_splash_does_not_cover_its_content_with_a_background_control(self):
        startup_ui = (ROOT / "extension/python/majik_signature/startup_ui.py").read_text(encoding="utf-8")
        self.assertNotIn('"background", "com.sun.star.awt.UnoControlFixedTextModel"', startup_ui)
        self.assertIn('_add_brand_logo(model, context, "brand_logo"', startup_ui)
        self.assertIn('"spinner", "com.sun.star.awt.SpinningProgressControlModel"', startup_ui)

    def test_shared_dialog_activation_centers_native_windows(self):
        self.assertIn("def centered_dialog_position(", UI_SOURCE)
        self.assertIn("_center_dialog(dialog, toolkit, parent)", UI_SOURCE)

    def test_home_panel_has_a_quick_key_selector_with_soft_orange_highlight(self):
        self.assertIn('add_list_item_selector(\n        model, "accounts"', UI_SOURCE)
        self.assertIn('HighlightColor', UI_SOURCE)
        self.assertIn('HighlightTextColor', UI_SOURCE)
        self.assertIn('0xD9944D', UI_SOURCE)
        self.assertIn('0xFFF5E8', UI_SOURCE)
        self.assertIn('"SELECT AN ACCOUNT"', UI_SOURCE)
        self.assertIn('account_select_callback(fingerprint)', UI_SOURCE)
        self.assertNotIn('XMouseListener', UI_SOURCE)
        self.assertNotIn('ClickCount', UI_SOURCE)
        self.assertNotIn('DOUBLE-CLICK', UI_SOURCE)

    def test_home_primary_actions_use_sign_verify_seal_in_one_row(self):
        for label in ('"sign_document", "Sign"', '"verify_document", "Verify"', '"seal_document", "Seal"'):
            self.assertIn(label, UI_SOURCE)
        self.assertIn('"manage_keys", "Manage Keys"', UI_SOURCE)
        self.assertIn('"manage_trust", "Manage Contacts"', UI_SOURCE)
        self.assertIn('"about", "About"', UI_SOURCE)
        self.assertIn('def _seal_signature(', (ROOT / "extension/python/majik_signature/component.py").read_text(encoding="utf-8"))

    def test_brand_and_product_taglines_are_distinct_and_present(self):
        self.assertIn('Sign. Verify. Trust the Chain.', UI_SOURCE)
        self.assertIn('Just like Majik', UI_SOURCE)
        self.assertIn('"Just like Majik"', UI_SOURCE)

    def test_signing_action_uses_highlighted_account_and_is_available_when_locked(self):
        self.assertIn('callbacks["sign_document"](fingerprint)', UI_SOURCE)
        component = (ROOT / "extension/python/majik_signature/component.py").read_text(encoding="utf-8")
        self.assertIn('can_sign_document = bool(accounts)', component)
        self.assertIn('unlock_account_for_signing(', component)
        self.assertIn('client.request("account_select", fingerprint=fingerprint)', component)

    def test_about_includes_desktop_download_button(self):
        self.assertIn('Get Majik Signature for Desktop', UI_SOURCE)
        self.assertIn('https://majikah.solutions/products/majik-signature/download', UI_SOURCE)
        self.assertIn('open_url(DESKTOP_DOWNLOAD_URL)', UI_SOURCE)

    def test_signed_output_conflict_offers_explicit_sidecar_or_folder_choice(self):
        self.assertIn('def choose_signed_output_conflict(', UI_SOURCE)
        self.assertIn('Overwrite .mjksig', UI_SOURCE)
        self.assertIn('Choose Different Folder', UI_SOURCE)
        self.assertIn('the new signature will cover its current bytes', UI_SOURCE)

    def test_home_footer_is_user_facing_not_internal_release_status(self):
        self.assertIn('YOUR KEYS STAY LOCAL', UI_SOURCE)
        self.assertNotIn('MAJIKAH  ·  LOCAL-FIRST  ·  PRE-ALPHA', UI_SOURCE)


if __name__ == "__main__":
    unittest.main()

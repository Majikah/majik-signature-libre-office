"""Tests for small UNO UI integration helpers."""

import sys
import types
import unittest
from unittest.mock import patch

from majik_signature.ui import (
    _copy_diagnostic_log_to_clipboard,
    centered_dialog_position,
    dialog_layout_scale,
    dialog_theme_from_style_settings,
    contrast_ratio,
    _themed_control_properties,
    apply_dialog_theme,
    _DIALOG_THEMES,
    _DIALOG_FONT_SCALES,
    _scaled_font_descriptor,
    BRAND_ORANGE,
    HOME_HIGHLIGHT_COLOR,
    HOME_HIGHLIGHT_TEXT_COLOR,
    INK,
    WHITE,
    WARM_BACKGROUND,
    WARM_SURFACE,
)


class ClipboardUiTests(unittest.TestCase):
    def test_copy_log_uses_libreoffice_system_clipboard(self):
        clipboard_state = {}

        class Clipboard:
            def setContents(self, transferable, owner):
                clipboard_state["transferable"] = transferable
                clipboard_state["owner"] = owner

        clipboard = Clipboard()
        context = types.SimpleNamespace(
            ServiceManager=types.SimpleNamespace(
                createInstanceWithContext=lambda service, _context: (
                    self.assertEqual(
                        service,
                        "com.sun.star.datatransfer.clipboard.SystemClipboard",
                    )
                    or clipboard
                )
            )
        )

        uno = types.ModuleType("uno")
        uno.createUnoStruct = lambda _name: types.SimpleNamespace(
            MimeType="", HumanPresentableName="", DataType=None
        )
        uno.getTypeByName = lambda name: "type:" + name

        unohelper = types.ModuleType("unohelper")
        unohelper.Base = type("UnoBase", (), {})

        com = types.ModuleType("com")
        com.__path__ = []
        sun = types.ModuleType("com.sun")
        sun.__path__ = []
        star = types.ModuleType("com.sun.star")
        star.__path__ = []
        transfer = types.ModuleType("com.sun.star.datatransfer")
        transfer.XTransferable = type("XTransferable", (), {})

        modules = {
            "uno": uno,
            "unohelper": unohelper,
            "com": com,
            "com.sun": sun,
            "com.sun.star": star,
            "com.sun.star.datatransfer": transfer,
        }
        with (
            patch.dict(sys.modules, modules),
            patch("majik_signature.ui.diagnostic_log_text", return_value="support log"),
        ):
            _copy_diagnostic_log_to_clipboard(context)

        transferable = clipboard_state["transferable"]
        flavors = transferable.getTransferDataFlavors()
        self.assertEqual(len(flavors), 1)
        self.assertEqual(flavors[0].MimeType, "text/plain;charset=utf-16")
        self.assertEqual(transferable.getTransferData(flavors[0]), "support log")
        self.assertIsNone(clipboard_state["owner"])


class DialogLayoutTests(unittest.TestCase):
    def test_large_dialog_is_scaled_to_leave_twenty_percent_work_area_margin(self):
        work_area = types.SimpleNamespace(X=0, Y=0, Width=1600, Height=900)
        scale = dialog_layout_scale(work_area, 1200, 1000)
        self.assertAlmostEqual(scale, 0.72)
        self.assertLessEqual(1200 * scale, 1600 * 0.80)
        self.assertLessEqual(1000 * scale, 900 * 0.80)

    def test_dialog_that_already_fits_is_not_enlarged_or_shrunk(self):
        work_area = types.SimpleNamespace(X=0, Y=0, Width=1920, Height=1080)
        self.assertEqual(dialog_layout_scale(work_area, 800, 600), 1.0)

    def test_unavailable_work_area_keeps_original_layout_scale(self):
        self.assertEqual(dialog_layout_scale(None, 800, 600), 1.0)
        invalid_area = types.SimpleNamespace(X=0, Y=0, Width=0, Height=0)
        self.assertEqual(dialog_layout_scale(invalid_area, 800, 600), 1.0)

    def test_centered_dialog_position_uses_work_area_origin(self):
        work_area = types.SimpleNamespace(X=100, Y=40, Width=1200, Height=800)
        self.assertEqual(centered_dialog_position(work_area, 600, 400), (400, 240))


class AdaptiveThemeTests(unittest.TestCase):
    @staticmethod
    def _settings(**overrides):
        values = {
            "DialogColor": 0x202020,
            "DialogTextColor": 0xF2F2F2,
            "LabelTextColor": 0xB0B0B0,
            "FaceColor": 0x2B2B2B,
            "FieldColor": 0x111111,
            "FieldTextColor": 0xEEEEEE,
            "HighlightColor": 0x174EA6,
            "HighlightTextColor": 0xFFFFFF,
            "HighContrastMode": False,
            "ApplicationFont": types.SimpleNamespace(Height=12),
        }
        values.update(overrides)
        return types.SimpleNamespace(**values)

    def test_reads_dark_libreoffice_palette_and_larger_application_font(self):
        theme = dialog_theme_from_style_settings(self._settings())
        self.assertEqual(theme["dialog_background"], 0x202020)
        self.assertEqual(theme["dialog_text"], 0xF2F2F2)
        self.assertEqual(theme["field_background"], 0x111111)
        self.assertEqual(theme["surface_background"], 0x2B2B2B)
        self.assertEqual(theme["font_scale"], 1.2)
        self.assertTrue(theme["host_theme"])
        self.assertFalse(theme["high_contrast"])

    def test_uses_host_high_contrast_selection_colors_for_primary_actions(self):
        theme = dialog_theme_from_style_settings(self._settings(
            HighContrastMode=True,
            HighlightColor=0xFFFF00,
            HighlightTextColor=0x000000,
        ))
        self.assertTrue(theme["high_contrast"])
        self.assertEqual(theme["accent_background"], 0xFFFF00)
        self.assertEqual(theme["accent_text"], 0x000000)
        self.assertEqual(theme["accent_label_text"], theme["dialog_text"])

    def test_missing_style_settings_keeps_the_brand_fallback(self):
        theme = dialog_theme_from_style_settings(None)
        self.assertFalse(theme["host_theme"])
        self.assertEqual(theme["dialog_background"], WARM_BACKGROUND)
        self.assertEqual(theme["accent_background"], BRAND_ORANGE)

    def test_primary_button_text_meets_wcag_aa_contrast(self):
        theme = dialog_theme_from_style_settings(self._settings())
        self.assertGreaterEqual(contrast_ratio(theme["accent_text"], theme["accent_background"]), 4.5)

    def test_orange_brand_heading_is_adjusted_for_light_and_dark_surfaces(self):
        light = dialog_theme_from_style_settings(self._settings(
            DialogColor=0xF8EEE2,
            DialogTextColor=0x272525,
            LabelTextColor=0x514F4F,
            FaceColor=0xF2E0CB,
            FieldColor=0xFFFFFF,
            FieldTextColor=0x272525,
            ApplicationFont=types.SimpleNamespace(Height=10),
        ))
        dark = dialog_theme_from_style_settings(self._settings())
        self.assertGreaterEqual(contrast_ratio(light["accent_label_text"], light["dialog_background"]), 4.5)
        self.assertGreaterEqual(contrast_ratio(dark["accent_label_text"], dark["dialog_background"]), 4.5)

    def test_control_palette_maps_surfaces_and_text_semantically(self):
        theme = dialog_theme_from_style_settings(self._settings())
        controls = _themed_control_properties(theme, {
            "BackgroundColor": BRAND_ORANGE,
            "TextColor": WHITE,
        })
        self.assertEqual(controls["BackgroundColor"], BRAND_ORANGE)
        self.assertGreaterEqual(contrast_ratio(controls["TextColor"], controls["BackgroundColor"]), 4.5)

    def test_apply_dialog_theme_updates_a_separately_created_list_model(self):
        dialog_model = object()
        theme = dialog_theme_from_style_settings(self._settings())
        _DIALOG_THEMES[id(dialog_model)] = theme

        class Model:
            def __init__(self):
                self.values = {
                    "BackgroundColor": WARM_SURFACE,
                    "TextColor": INK,
                    "HighlightColor": HOME_HIGHLIGHT_COLOR,
                    "HighlightTextColor": HOME_HIGHLIGHT_TEXT_COLOR,
                }

            def getPropertyValue(self, name):
                return self.values[name]

            def setPropertyValue(self, name, value):
                self.values[name] = value

        control_model = Model()
        try:
            apply_dialog_theme(dialog_model, control_model)
        finally:
            _DIALOG_THEMES.pop(id(dialog_model), None)
        self.assertEqual(control_model.values["BackgroundColor"], theme["surface_background"])
        self.assertEqual(control_model.values["HighlightColor"], theme["selection_background"])
        self.assertEqual(control_model.values["HighlightTextColor"], theme["selection_text"])



class DialogFontScalingTests(unittest.TestCase):
    def test_per_dialog_font_scale_increases_text_after_responsive_layout_scale(self):
        descriptor = types.SimpleNamespace(Height=10)
        scaled = _scaled_font_descriptor(descriptor, 0.8, 1.0, 1.6)
        self.assertEqual(scaled.Height, 13)

    def test_dialog_font_scale_defaults_to_one_and_can_be_removed(self):
        model = object()
        self.assertEqual(_DIALOG_FONT_SCALES.get(id(model), 1.0), 1.0)
        _DIALOG_FONT_SCALES[id(model)] = 1.6
        self.assertEqual(_DIALOG_FONT_SCALES[id(model)], 1.6)
        _DIALOG_FONT_SCALES.pop(id(model), None)



if __name__ == "__main__":
    unittest.main()

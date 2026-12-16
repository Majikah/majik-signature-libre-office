"""Tests for small UNO UI integration helpers."""

import sys
import types
import unittest
from unittest.mock import patch

from majik_signature.ui import (
    _copy_diagnostic_log_to_clipboard,
    centered_dialog_position,
    dialog_layout_scale,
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


if __name__ == "__main__":
    unittest.main()

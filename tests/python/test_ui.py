"""Tests for small UNO UI integration helpers."""

import sys
import types
import unittest
from unittest.mock import patch

from majik_signature.ui import _copy_diagnostic_log_to_clipboard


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


if __name__ == "__main__":
    unittest.main()

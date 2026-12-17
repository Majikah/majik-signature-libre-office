"""Release metadata and LibreOffice menu registration regression tests."""

import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON_ROOT = ROOT / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature import __version__
from majik_signature.ui import EXTENSION_VERSION


NS = {
    "oor": "http://openoffice.org/2001/registry",
    "xs": "http://www.w3.org/2001/XMLSchema",
}


def _node(parent, name):
    result = parent.find('node[@oor:name="{}"]'.format(name), NS)
    if result is None:
        raise AssertionError("Missing Addons.xcu node {!r}".format(name))
    return result


def _property(node, name):
    prop = node.find('prop[@oor:name="{}"]'.format(name), NS)
    if prop is None:
        raise AssertionError("Missing Addons.xcu property {!r}".format(name))
    value = prop.find("value")
    if value is None:
        raise AssertionError("Missing value for Addons.xcu property {!r}".format(name))
    return value.text or ""


class ReleaseMetadataTests(unittest.TestCase):
    def test_all_extension_version_surfaces_are_1_0_0(self):
        descriptor = ET.parse(str(ROOT / "extension" / "description.xml")).getroot()
        version = descriptor.find("{%s}version" % (
            "http://openoffice.org/extensions/description/2006"
        ))
        self.assertIsNotNone(version)
        self.assertEqual(version.get("value"), "1.0.0")
        self.assertEqual(__version__, "1.0.0")
        self.assertEqual(EXTENSION_VERSION, "1.0.0")


class ProtocolHandlerCommandTests(unittest.TestCase):
    def test_sign_preflight_runs_before_the_wizard(self):
        source = (
            ROOT / "extension" / "python" / "majik_signature" / "component.py"
        ).read_text(encoding="utf-8")
        method_start = source.index("    def _sign_active_document(")
        method_end = source.index("    def _seal_sidecar_with_conflict(", method_start)
        method = source[method_start:method_end]
        self.assertLess(
            method.index("account_readiness"),
            method.index("ensure_local_document_saved_for_signing"),
        )
        self.assertLess(
            method.index("ensure_local_document_saved_for_signing"),
            method.index("open_sign_wizard("),
        )
        self.assertIn('command.Complete = ".uno:SaveAs"', source)
        self.assertIn("confirm_save_before_signing(", method)

    def test_seal_quick_action_is_registered_and_dispatched(self):
        source = (
            ROOT / "extension" / "python" / "majik_signature" / "component.py"
        ).read_text(encoding="utf-8")
        self.assertIn('"SealDocument",', source)
        self.assertIn('elif command == "SealDocument":', source)
        self.assertIn("self._seal_signature()", source)
        self.assertIn("def _menu_command_enabled(self, command):", source)
        self.assertIn('if command == "VerifyDocument":', source)
        self.assertIn('if command == "SealDocument":', source)


class LibreOfficeMenuRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.root = ET.parse(str(ROOT / "extension" / "Addons.xcu")).getroot()
        addon_ui = _node(self.root, "AddonUI")
        self.office_menu = _node(addon_ui, "OfficeMenuBar")
        self.merging = _node(addon_ui, "OfficeMenuBarMerging")

    def test_existing_top_level_majik_signature_menu_is_preserved(self):
        existing = _node(self.office_menu, "org.majikah.signature")
        self.assertEqual(_property(existing, "Title"), "Majik Signature")
        submenu = _node(existing, "Submenu")
        expected = {
            "home": ("Open Majik Signature", "org.majikah.majiksignature:Home"),
            "keys": ("Manage Keys…", "org.majikah.majiksignature:ManageKeys"),
            "about": ("About Majik Signature", "org.majikah.majiksignature:About"),
        }
        for item_name, (title, url) in expected.items():
            item = _node(submenu, item_name)
            self.assertEqual(_property(item, "Title"), title)
            self.assertEqual(_property(item, "URL"), url)

    def test_nested_menu_merges_into_file_digital_signatures(self):
        registration = _node(self.merging, "org.majikah.signature.digital-signatures")
        merge = _node(registration, "merge-file-signatures")
        self.assertEqual(
            _property(merge, "MergePoint"),
            r".uno:PickList\.uno:SignaturesMenu\.uno:SignPDF",
        )
        self.assertEqual(_property(merge, "MergeCommand"), "AddAfter")
        self.assertEqual(_property(merge, "MergeFallback"), "AddPath")

        menu_items = _node(merge, "MenuItems")
        majik = _node(menu_items, "majik-signature")
        self.assertEqual(_property(majik, "Title"), "Majik Signature")
        submenu = _node(majik, "Submenu")
        entries = list(submenu.findall("node"))
        names = [entry.get("{%s}name" % NS["oor"]) for entry in entries]
        expected_order = ["m01", "m02", "m03", "m04", "m05", "m06", "m07"]
        # LibreOffice configmgr orders set members by name length first,
        # then lexicographically. Equal-length IDs make this order deterministic.
        self.assertEqual({len(name) for name in names}, {3})
        self.assertEqual(sorted(names, key=lambda name: (len(name), name)), expected_order)

        expected = {
            "m01": ("Sign", "org.majikah.majiksignature:SignDocument"),
            "m02": ("Verify", "org.majikah.majiksignature:VerifyDocument"),
            "m03": ("Seal", "org.majikah.majiksignature:SealDocument"),
            "m05": ("Open Majik Signature", "org.majikah.majiksignature:Home"),
            "m06": ("Manage Keys", "org.majikah.majiksignature:ManageKeys"),
            "m07": ("About", "org.majikah.majiksignature:About"),
        }
        for name, (title, url) in expected.items():
            item = _node(submenu, name)
            self.assertEqual(_property(item, "Title"), title)
            self.assertEqual(_property(item, "URL"), url)
            self.assertEqual(_property(item, "Target"), "_self")

        separator = _node(submenu, "m04")
        self.assertEqual(_property(separator, "URL"), "private:separator")

    def test_nested_menu_context_includes_all_supported_modules(self):
        registration = _node(self.merging, "org.majikah.signature.digital-signatures")
        merge = _node(registration, "merge-file-signatures")
        contexts = set(_property(merge, "MergeContext").split(","))
        self.assertEqual(
            contexts,
            {
                "com.sun.star.text.TextDocument",
                "com.sun.star.sheet.SpreadsheetDocument",
                "com.sun.star.presentation.PresentationDocument",
                "com.sun.star.drawing.DrawingDocument",
            },
        )


if __name__ == "__main__":
    unittest.main()

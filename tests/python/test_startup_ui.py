"""Tests for the asynchronous native startup overlay lifecycle."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature import startup_ui, ui_components


class FakeDialog:
    def __init__(self):
        self.visibility = []
        self.disposed = False

    def setVisible(self, visible):
        self.visibility.append(bool(visible))

    def dispose(self):
        self.disposed = True


class FakeModel:
    def setPropertyValue(self, name, value):
        setattr(self, name, value)


class ImmediateThread:
    def __init__(self, target, **kwargs):
        self.target = target

    def start(self):
        self.target()


class StartupOverlayTests(unittest.TestCase):
    def run_overlay(self, initializer):
        dialog = FakeDialog()
        model = FakeModel()
        controls = []
        completed = []

        with (
            patch.object(
                startup_ui,
                "_create_dialog",
                return_value=(dialog, model, object(), None),
            ),
            patch.object(startup_ui, "_add_control", side_effect=lambda *args, **kwargs: controls.append((args, kwargs))),
            patch.object(ui_components, "_add_control", side_effect=lambda *args, **kwargs: controls.append((args, kwargs))),
            patch.object(startup_ui, "_add_brand_logo"),
            patch.object(ui_components, "_font_descriptor", return_value=None),
            patch.object(startup_ui, "_activate_dialog"),
            patch.object(startup_ui.threading, "Thread", ImmediateThread),
            patch.object(
                startup_ui,
                "post_to_main_thread",
                side_effect=lambda _context, callback: callback(),
            ),
        ):
            startup_ui.start_startup_overlay(
                object(),
                None,
                initializer,
                lambda result, error: completed.append((result, error)),
            )

        return dialog, controls, completed

    def test_overlay_closes_and_returns_initializer_result(self):
        dialog, controls, completed = self.run_overlay(lambda: {"accounts": []})
        self.assertEqual(completed, [({"accounts": []}, None)])
        self.assertEqual(dialog.visibility, [True, False])
        self.assertTrue(dialog.disposed)
        control_names = [item[0][1] for item in controls]
        self.assertIn("brand", control_names)
        self.assertIn("headline", control_names)
        self.assertIn("detail", control_names)
        self.assertIn("spinner", control_names)
        self.assertNotIn("background", control_names)
        spinner = [item for item in controls if item[0][1] == "spinner"]
        self.assertEqual(len(spinner), 1)
        self.assertEqual(
            spinner[0][0][2],
            "com.sun.star.awt.SpinningProgressControlModel",
        )

    def test_overlay_closes_and_returns_initializer_error(self):
        def fail():
            raise RuntimeError("bridge startup failed")

        dialog, _, completed = self.run_overlay(fail)
        self.assertEqual(len(completed), 1)
        self.assertIsNone(completed[0][0])
        self.assertIsInstance(completed[0][1], RuntimeError)
        self.assertEqual(str(completed[0][1]), "bridge startup failed")
        self.assertEqual(dialog.visibility, [True, False])
        self.assertTrue(dialog.disposed)


if __name__ == "__main__":
    unittest.main()

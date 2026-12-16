"""Regression tests for shared native dialog placement."""

import sys
import types
import unittest
from pathlib import Path

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.ui import centered_dialog_position


class CenteredDialogPositionTests(unittest.TestCase):
    def test_centers_within_the_owner_work_area(self):
        area = types.SimpleNamespace(X=100, Y=80, Width=1000, Height=800)
        self.assertEqual(centered_dialog_position(area, 400, 200), (400, 380))

    def test_anchors_to_the_work_area_when_the_dialog_is_larger(self):
        area = types.SimpleNamespace(X=50, Y=25, Width=200, Height=100)
        self.assertEqual(centered_dialog_position(area, 300, 250), (50, 25))

    def test_missing_work_area_falls_back_to_desktop_origin(self):
        self.assertEqual(centered_dialog_position(None, 300, 200), (0, 0))


if __name__ == "__main__":
    unittest.main()

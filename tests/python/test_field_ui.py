"""Shared display formatters and native field-pair helpers."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.field_ui import (
    add_field_value_pair,
    clamp_numeric_text,
    format_field_value,
    format_file_size,
    format_technical_value,
    format_timestamp_source,
    pad_list_item,
    set_field_value,
)


class FileSizeFormattingTests(unittest.TestCase):
    def test_formats_bytes_using_closest_binary_unit(self):
        self.assertEqual(format_file_size(0), "0 KB")
        self.assertEqual(format_file_size(1), "<0.01 KB")
        self.assertEqual(format_file_size(1024), "1 KB")
        self.assertEqual(format_file_size(1536), "1.5 KB")
        self.assertEqual(format_file_size(1024 ** 2), "1 MB")
        self.assertEqual(format_file_size(1024 ** 3), "1 GB")

    def test_limits_decimal_precision_to_two_places(self):
        self.assertEqual(format_file_size(123456), "120.56 KB")
        self.assertEqual(format_file_size(123456789), "117.74 MB")

    def test_caps_display_unit_at_gigabytes(self):
        self.assertEqual(format_file_size(1024 ** 4), "1024 GB")

    def test_invalid_values_are_reported_without_raising(self):
        for value in (None, "unknown", -1, True, 1.5):
            with self.subTest(value=value):
                self.assertEqual(format_file_size(value), "Size unavailable")


class NativeChoiceFormattingTests(unittest.TestCase):
    def test_adds_visible_nonbreaking_side_padding(self):
        self.assertEqual(pad_list_item("7 days"), "\u00a0\u00a07 days\u00a0\u00a0")

    def test_clamps_committed_hour_and_minute_values(self):
        self.assertEqual(clamp_numeric_text("99", 1, 12), "12")
        self.assertEqual(clamp_numeric_text("-2", 1, 12), "1")
        self.assertEqual(clamp_numeric_text("99", 0, 59, zero_pad=2), "59")
        self.assertEqual(clamp_numeric_text("-5", 0, 59, zero_pad=2), "00")
        self.assertEqual(clamp_numeric_text("5", 0, 59, zero_pad=2), "05")

    def test_preserves_blank_and_non_numeric_edits_until_corrected(self):
        self.assertIsNone(clamp_numeric_text("", 0, 59))
        self.assertIsNone(clamp_numeric_text("x", 0, 59))


class TechnicalValueFormattingTests(unittest.TestCase):
    def test_formats_record_lists_with_identity_and_status(self):
        records = [
            {"label": "Alice", "status": "PENDING"},
            {"label": "Bob", "status": "SIGNED"},
        ]
        self.assertEqual(format_technical_value(records), "Alice · PENDING, Bob · SIGNED")

    def test_formats_primitive_lists_without_count_only_placeholders(self):
        self.assertEqual(format_technical_value(["TOFU", "Account"]), "TOFU, Account")
        self.assertEqual(format_technical_value([]), "None")

    def test_limits_long_arrays_and_reports_remaining_count(self):
        self.assertEqual(
            format_technical_value(["A", "B", "C", "D", "E"], maximum_items=3),
            "A, B, C + 2 more",
        )

    def test_booleans_are_human_readable(self):
        self.assertEqual(format_technical_value(True), "Yes")
        self.assertEqual(format_technical_value(False), "No")


class SharedFieldValueComponentTests(unittest.TestCase):
    def test_value_uses_one_filled_control_with_text_inset_and_no_overlapping_surface(self):
        created = []

        def capture(_model, name, service, x, y, width, height, label="", **properties):
            created.append((name, service, x, y, width, height, label, properties))

        with patch("majik_signature.field_ui._add_control", side_effect=capture):
            names = add_field_value_pair(
                object(), "document", "DOCUMENT", "draft.odt",
                10, 20, 400, 32,
                label_width=100,
                label_font=object(),
                value_font=object(),
                horizontal_padding=10,
            )

        self.assertEqual(names, ("document_label", "document_value"))
        self.assertEqual(len(created), 2)
        by_name = {control[0]: control for control in created}
        self.assertEqual(by_name["document_value"][2:6], (110, 20, 300, 32))
        self.assertEqual(
            by_name["document_value"][6],
            "\u00a0\u00a0draft.odt\u00a0\u00a0",
        )
        self.assertEqual(by_name["document_value"][7]["BackgroundColor"], 0xF2E0CB)
        self.assertEqual(by_name["document_value"][7]["Border"], 0)

    def test_empty_value_is_still_a_filled_native_value_control(self):
        created = []

        def capture(_model, name, service, x, y, width, height, label="", **properties):
            created.append((name, label, properties))

        with patch("majik_signature.field_ui._add_control", side_effect=capture):
            add_field_value_pair(
                object(), "expiration", "EXPIRATION", "",
                10, 20, 400, 32,
                label_font=object(),
                value_font=object(),
            )

        value = next(item for item in created if item[0] == "expiration_value")
        self.assertEqual(value[1], "")
        self.assertIn("BackgroundColor", value[2])

    def test_dynamic_value_updates_keep_the_same_horizontal_inset(self):
        class Control:
            value = None

            def setText(self, value):
                self.value = value

        control = Control()
        set_field_value(control, "Ed25519 + ML-DSA-87", horizontal_padding=10)
        self.assertEqual(
            control.value,
            format_field_value("Ed25519 + ML-DSA-87", horizontal_padding=10),
        )
        self.assertTrue(control.value.startswith("\u00a0"))
        self.assertTrue(control.value.endswith("\u00a0"))


class TimestampSourceFormattingTests(unittest.TestCase):
    def test_local_clock_labels_collapse_to_one_short_name(self):
        for raw in (
            "Local clock (UTC; offset +08:00)",
            "local system clock",
            "Local clock (system time; high resolution)",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(format_timestamp_source(raw), "Local Clock")

    def test_majikah_timestamp_labels_collapse_to_one_short_name(self):
        for raw in (
            "Majikah Timestamp (signed authority metadata)",
            "Trusted timestamp from Majikah",
            "timestamp-service",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(format_timestamp_source(raw), "Majikah Timestamp")

    def test_missing_timestamp_source_uses_an_em_dash(self):
        self.assertEqual(format_timestamp_source(None), "—")
        self.assertEqual(format_timestamp_source(""), "—")


if __name__ == "__main__":
    unittest.main()

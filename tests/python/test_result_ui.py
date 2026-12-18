"""Tests for responsive native result-dialog geometry."""

import os
import sys
import unittest
from pathlib import Path

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.field_ui import format_timestamp_source, format_technical_value
from majik_signature.result_ui import (
    _technical_table_rows,
    open_sealing_result,
    result_dialog_geometry,
    signature_output_directory,
    signature_summary_label,
    signing_algorithm_summary,
)


class ResultDialogGeometryTests(unittest.TestCase):
    def test_empty_result_uses_a_compact_dialog(self):
        footer_y, height = result_dialog_geometry(7, 0, 12, False)
        self.assertEqual(footer_y, 200)
        self.assertEqual(height, 256)

    def test_one_signer_row_keeps_footer_close_to_the_result_table(self):
        footer_y, height = result_dialog_geometry(7, 1, 12, False)
        self.assertEqual(footer_y, 266)
        self.assertEqual(height, 322)

    def test_expanded_technical_details_grow_to_fit_visible_rows(self):
        compact_footer, compact_height = result_dialog_geometry(7, 1, 18, False)
        expanded_footer, expanded_height = result_dialog_geometry(7, 1, 8, True)
        self.assertGreater(expanded_footer, compact_footer)
        self.assertGreater(expanded_height, compact_height)

    def test_large_tables_remain_within_the_existing_dialog_cap(self):
        footer_y, height = result_dialog_geometry(7, 14, 100, True)
        self.assertLessEqual(footer_y, 548)
        self.assertLessEqual(height, 590)

    def test_enlarged_signing_success_summary_moves_footer_below_values(self):
        footer_y, height = result_dialog_geometry(7, 0, 16, False, 1.6)
        self.assertGreater(footer_y, 200)
        self.assertLessEqual(height, 590)

    def test_enlarged_success_technical_details_use_the_replacement_region(self):
        footer_y, height = result_dialog_geometry(7, 0, 16, True, 1.6)
        self.assertGreaterEqual(footer_y, 400)
        self.assertLessEqual(height, 590)

    def test_enlarged_summary_reserves_space_for_signer_status_rows(self):
        footer_y, height = result_dialog_geometry(7, 7, 16, False, 1.6)
        self.assertGreaterEqual(footer_y, 480)
        self.assertLessEqual(height, 640)

    def test_seal_and_verification_results_use_the_shared_enlarged_style(self):
        source = (PYTHON_ROOT / "majik_signature" / "result_ui.py").read_text(encoding="utf-8")
        self.assertIn('"Signature sealed"', source)
        self.assertIn('folder_path=signature_output_directory(result)', source)
        self.assertIn('signer_rows=signer_rows,\n        folder_path=signature_output_directory(result),\n        typography_scale=1.6', source)
        self.assertIn('"ENVELOPE SEALED",\n        rows,\n        result.get("technical") or result,\n        folder_path=signature_output_directory(result),\n        typography_scale=1.6', source)

    def test_technical_rows_remove_root_signing_prefix_and_format_arrays(self):
        rows = _technical_table_rows({
            "signing_result": {
                "state": "signed",
                "document_bytes": 2048,
                "expected_signers": [
                    {"label": "Alice", "status": "PENDING"},
                    {"label": "Bob", "status": "SIGNED"},
                ],
            },
        })
        row_map = dict(rows)
        self.assertIn("State", row_map)
        self.assertNotIn("Signing Result · State", row_map)
        self.assertEqual(row_map["Document Bytes"], "2 KB")
        self.assertEqual(row_map["Expected Signers"], "Alice · PENDING, Bob · SIGNED")
        self.assertNotIn("item(s)", " ".join(row_map.values()))

    def test_technical_detail_lists_handle_empty_and_primitive_values(self):
        self.assertEqual(dict(_technical_table_rows({"signing_result": {"notes": []}}))["Notes"], "None")
        self.assertEqual(dict(_technical_table_rows({"verification_result": {"modes": ["TOFU", "Account"]}}))["Modes"], "TOFU, Account")

    def test_signing_success_profile_uses_actual_envelope_algorithms_with_friendly_names(self):
        result = {
            "algorithms": [
                "classic:ed25519",
                "pq:ml-dsa-65",
                "pq:slh-dsa-sha2-192f",
            ],
        }
        capabilities = {
            "supported_signing_algorithms": [
                {"id": "classic:ed25519", "name": "Ed25519"},
                {"id": "pq:ml-dsa-65", "name": "ML-DSA-65"},
                {"id": "pq:slh-dsa-sha2-192f", "name": "SLH-DSA-SHA2-192f"},
            ],
        }

        summary = signing_algorithm_summary(result, capabilities)

        self.assertEqual(
            summary,
            "Ed25519 + ML-DSA-65 + SLH-DSA-SHA2-192f",
        )
        self.assertNotIn("classic:", summary)


    def test_seal_success_panel_displays_the_digest_from_the_typed_hash(self):
        from unittest.mock import patch

        result = {
            "seal_hash": {
                "alg": "hash:sha3-512",
                "hash": "a" * 128,
            },
        }
        with patch("majik_signature.result_ui._result_dialog") as show_dialog:
            open_sealing_result(None, None, result)

        rows = show_dialog.call_args.args[4]
        self.assertEqual(dict(rows)["Seal hash"], "a" * 70)

    def test_signing_success_profile_friendly_fallback_never_displays_namespace_ids(self):
        summary = signing_algorithm_summary({
            "algorithms": ["classic:ed25519", "pq:ml-dsa-87"],
        })

        self.assertEqual(summary, "Ed25519 + ML-DSA-87")
        self.assertNotIn("classic:", summary)
        self.assertNotIn("pq:", summary)

    def test_signing_success_panel_uses_envelope_algorithms_instead_of_a_default_profile(self):
        source = (PYTHON_ROOT / "majik_signature" / "result_ui.py").read_text(encoding="utf-8")
        self.assertIn('("Profile", signing_algorithm_summary(result, signing_capabilities))', source)
        self.assertNotIn('("Profile", "Ed25519 + ML-DSA-87")', source)

        component = (PYTHON_ROOT / "majik_signature" / "component.py").read_text(encoding="utf-8")
        self.assertIn("signing_capabilities=signing_capabilities", component)


    def test_signature_summary_uses_all_valid_when_every_signature_passes(self):
        self.assertEqual(
            signature_summary_label([{"valid": True}, {"valid": True}]),
            "ALL VALID",
        )

    def test_signature_summary_keeps_all_valid_and_pending_state_visible(self):
        self.assertEqual(
            signature_summary_label(
                [{"valid": True}, {"valid": True}],
                [{"status": "PENDING"}],
            ),
            "ALL VALID · 1 pending signature",
        )

    def test_signature_summary_reports_invalid_and_pending_only(self):
        self.assertEqual(
            signature_summary_label(
                [{"valid": True}, {"valid": False}, {"valid": False}],
                [{"status": "PENDING"}],
            ),
            "2 invalid signatures · 1 pending signature",
        )

    def test_signature_summary_handles_singular_pending_and_incomplete_states(self):
        self.assertEqual(
            signature_summary_label([], [{"status": "PENDING"}]),
            "1 pending signature",
        )
        self.assertEqual(signature_summary_label([]), "No signatures found")
        self.assertEqual(
            signature_summary_label([{"valid": None}]),
            "Verification incomplete",
        )

    def test_collapsible_result_layout_does_not_resize_live_native_window(self):
        source = (PYTHON_ROOT / "majik_signature" / "result_ui.py").read_text(encoding="utf-8")
        self.assertIn("stable_footer_y = max(compact_footer_y, expanded_footer_y)", source)
        self.assertIn("resize_window=False", source)
        self.assertNotIn("apply_result_layout(True)", source)
        self.assertNotIn("apply_result_layout(False)", source)

    def test_verification_technical_time_source_values_are_short_and_human_friendly(self):
        rows = dict(_technical_table_rows({
            "verification_result": {
                "timestamp_source": "Local clock (UTC; system clock precision)",
            },
        }))
        self.assertEqual(rows["Timestamp Source"], "Local Clock")
        self.assertEqual(
            format_timestamp_source("Majikah Timestamp (signed envelope record)"),
            "Majikah Timestamp",
        )

    def test_verification_signer_records_summarize_time_source_readably(self):
        self.assertEqual(
            format_technical_value([{
                "label": "Alice",
                "status": "SIGNED",
                "timestamp_source": "Local clock (UTC; system clock precision)",
            }]),
            "Alice · SIGNED · Local Clock",
        )

    def test_signing_and_verification_result_buttons_use_larger_shared_type(self):
        source = (PYTHON_ROOT / "majik_signature" / "result_ui.py").read_text(encoding="utf-8")
        self.assertIn(
            "result_button_font = _result_font_descriptor(12, typography_scale, 100.0)",
            source,
        )
        components = (PYTHON_ROOT / "majik_signature" / "ui_components.py").read_text(encoding="utf-8")
        self.assertIn("_font_descriptor(11, False)", components)

    def test_signing_success_panel_offers_the_signature_folder(self):
        source = (PYTHON_ROOT / "majik_signature" / "result_ui.py").read_text(encoding="utf-8")
        self.assertIn('"open_signature_folder"', source)
        self.assertIn('folder_path=folder_path', source)
        self.assertIn('open_directory(folder_path)', source)
        self.assertIn('typography_scale=1.6', source)

    def test_signature_folder_prefers_a_separately_stored_sidecar(self):
        from majik_signature.result_ui import signature_output_directory
        self.assertEqual(
            signature_output_directory({
                "sidecar_path": "/signatures/document.mjksig",
                "signed_output_path": "/documents/Signed_document.odt",
            }),
            os.path.dirname(os.path.abspath("/signatures/document.mjksig")),
        )

    def test_signature_folder_falls_back_to_signed_document_directory(self):
        from majik_signature.result_ui import signature_output_directory
        self.assertEqual(
            signature_output_directory({"signed_output_path": "/documents/Signed_document.odt"}),
            os.path.dirname(os.path.abspath("/documents/Signed_document.odt")),
        )


if __name__ == "__main__":
    unittest.main()

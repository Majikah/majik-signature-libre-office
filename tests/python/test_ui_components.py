"""Tests for shared native UNO component factories and identity search."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature import ui, ui_components


class WizardShellResizeTests(unittest.TestCase):
    class FakeDialog:
        def __init__(self, x=100, y=80, width=600, height=350):
            self.bounds = SimpleNamespace(X=x, Y=y, Width=width, Height=height)
            self.resize_calls = []

        def getPosSize(self):
            return self.bounds

        def setPosSize(self, x, y, width, height, flags):
            self.resize_calls.append((x, y, width, height, flags))
            if flags & 1:
                self.bounds.X = x
            if flags & 2:
                self.bounds.Y = y
            if flags & 4:
                self.bounds.Width = width
            if flags & 8:
                self.bounds.Height = height

    def test_initial_page_size_does_not_trigger_redundant_native_resize(self):
        dialog = self.FakeDialog(width=600, height=350)
        with (
            mock.patch.object(ui_components, "_resize_dialog") as resize,
            mock.patch.object(
                ui_components, "_appfont_size_to_pixels",
                side_effect=lambda _toolkit, width, height: (width, height),
            ),
            mock.patch.object(ui_components, "_center_dialog") as center,
        ):
            shell = ui_components.WizardShell(dialog, object(), None, 1.0)
            shell.set_page_geometry(600, 350, {"back": (12, 310, 78, 22)})

        self.assertEqual(dialog.resize_calls, [])
        self.assertFalse(resize.call_args.kwargs["resize_window"])
        center.assert_not_called()

    def test_dynamic_resize_uses_one_live_peer_call_without_model_relayout(self):
        dialog = self.FakeDialog(width=600, height=350)
        with (
            mock.patch.object(ui_components, "_resize_dialog") as resize,
            mock.patch.object(
                ui_components, "_appfont_size_to_pixels",
                side_effect=lambda _toolkit, width, height: (width, height),
            ),
            mock.patch.object(ui_components, "_center_dialog") as center,
        ):
            shell = ui_components.WizardShell(dialog, object(), None, 1.0)
            shell.set_page_geometry(600, 266, {"back": (12, 226, 78, 22)})
            shell.set_page_geometry(600, 266, {"back": (12, 226, 78, 22)})

        self.assertEqual(len(dialog.resize_calls), 1)
        self.assertEqual(dialog.resize_calls[0], (100, 122, 600, 266, 15))
        self.assertFalse(resize.call_args.kwargs["resize_window"])
        center.assert_not_called()


    def test_footer_controls_are_inset_from_wizard_shell_edges(self):
        shell = ui_components.WizardShell(
            self.FakeDialog(), object(), None, 1.0, padding=8
        )
        bounds = shell._padded_control_bounds(
            600,
            {
                "back": (12, 100, 78, 22),
                "next": (426, 100, 88, 22),
                "cancel": (526, 100, 62, 22),
                "wizard_error": (12, 70, 576, 26),
            },
        )

        self.assertEqual(bounds["back"], (20, 100, 78, 22))
        self.assertEqual(bounds["next"], (418, 100, 88, 22))
        self.assertEqual(bounds["cancel"], (518, 100, 62, 22))
        self.assertEqual(bounds["wizard_error"], (20, 70, 560, 26))


class SharedUiComponentTests(unittest.TestCase):
    def test_list_selector_caps_its_viewport_and_keeps_all_rows(self):
        model = mock.Mock()
        records = ["Account {}".format(index) for index in range(30)]
        with (
            mock.patch.object(ui_components, "_add_control", return_value=model) as add,
            mock.patch.object(ui_components, "_insert_list_items") as insert,
        ):
            ui_components.add_list_item_selector(
                object(), "accounts", records, 10, 20, 300,
                max_height=96, max_visible_items=5, row_height=18,
                padded=False,
            )

        args, kwargs = add.call_args
        self.assertEqual(args[1:3], ("accounts", ui_components.LIST_BOX))
        self.assertLessEqual(args[6], 96)
        self.assertEqual(kwargs["LineCount"], 5)
        self.assertEqual(kwargs["MultiSelection"], False)
        self.assertEqual(insert.call_args.args[1], tuple(records))

    def test_empty_list_selector_keeps_a_small_usable_viewport(self):
        model = mock.Mock()
        with (
            mock.patch.object(ui_components, "_add_control", return_value=model) as add,
            mock.patch.object(ui_components, "_insert_list_items"),
        ):
            ui_components.add_list_item_selector(
                object(), "contacts", [], 0, 0, 250,
                max_height=100, max_visible_items=6,
            )

        args, kwargs = add.call_args
        self.assertEqual(args[6], 24)
        self.assertEqual(kwargs["LineCount"], 6)

    def test_selection_dropdowns_are_not_made_read_only(self):
        model = mock.Mock()
        with (
            mock.patch.object(ui_components, "_add_control", return_value=model) as add,
            mock.patch.object(ui_components, "_insert_list_items"),
        ):
            ui_components.add_dropdown(
                object(), "mode", ["TOFU", "Account", "Contact"],
                0, 0, 300, 24, max_visible_items=3,
            )

        args, kwargs = add.call_args
        self.assertEqual(args[2], ui_components.LIST_BOX)
        self.assertFalse(kwargs["ReadOnly"])
        self.assertTrue(kwargs["Enabled"])
        self.assertTrue(kwargs["Dropdown"])
        self.assertEqual(kwargs["LineCount"], 3)

    def test_combo_box_read_only_only_prevents_free_typing(self):
        for editable, expected_read_only in ((False, True), (True, False)):
            model = mock.Mock()
            with (
                mock.patch.object(ui_components, "_add_control", return_value=model) as add,
                mock.patch.object(ui_components, "_insert_list_items"),
            ):
                ui_components.add_dropdown(
                    object(), "time", ["1", "2", "3"],
                    0, 0, 120, 24,
                    service=ui_components.COMBO_BOX,
                    editable=editable,
                    max_visible_items=3,
                )

            args, kwargs = add.call_args
            self.assertEqual(args[2], ui_components.COMBO_BOX)
            self.assertEqual(kwargs["ReadOnly"], expected_read_only)
            self.assertTrue(kwargs["Enabled"])

    def test_font_scaling_does_not_mutate_a_reused_descriptor(self):
        from types import SimpleNamespace

        descriptor = SimpleNamespace(Height=20, Weight=100.0)
        first = ui._scaled_font_descriptor(descriptor, 0.5)
        second = ui._scaled_font_descriptor(descriptor, 0.5)

        self.assertIsNot(first, descriptor)
        self.assertIsNot(second, descriptor)
        self.assertIsNot(first, second)
        self.assertEqual(descriptor.Height, 20)
        self.assertEqual(first.Height, 10)
        self.assertEqual(second.Height, 10)

    def test_shared_button_uses_readable_default_font_and_allows_override(self):
        model = mock.Mock()
        with (
            mock.patch.object(ui_components, "_add_control", return_value=model) as add,
            mock.patch.object(ui_components, "_font_descriptor", return_value="default-button-font") as font,
        ):
            ui_components.add_button(
                object(), "continue", "Continue", 0, 0, 100, 30
            )

        self.assertEqual(add.call_args.kwargs["FontDescriptor"], "default-button-font")
        font.assert_called_once_with(11, False)

        custom_font = object()
        with (
            mock.patch.object(ui_components, "_add_control", return_value=model) as add,
            mock.patch.object(ui_components, "_font_descriptor") as font,
        ):
            ui_components.add_button(
                object(), "verify", "Verify", 0, 0, 100, 30, font=custom_font
            )

        self.assertIs(add.call_args.kwargs["FontDescriptor"], custom_font)
        font.assert_not_called()

    def test_fuzzy_search_indices_preserve_original_record_positions(self):
        records = [
            {"id": "first", "label": "Bob", "fingerprint": "B0B-KEY"},
            {"id": "second", "label": "Alice", "fingerprint": "AbCdEfGh123456"},
            {"id": "third", "label": "Alicia", "fingerprint": "Other"},
        ]
        self.assertEqual(
            ui_components.fuzzy_search_indices(
                records, "AbCdEf",
                name_fields=("label",),
                key_fields=("fingerprint",),
            ),
            [1],
        )
        self.assertEqual(
            ui_components.fuzzy_search_indices(
                records, "",
                name_fields=("label",),
                key_fields=("fingerprint",),
            ),
            [0, 1, 2],
        )

    def test_searchable_list_factory_builds_shared_search_list_and_empty_state(self):
        records = [{"id": "one", "label": "Personal Key"}]
        with (
            mock.patch.object(ui_components, "add_search_field") as add_search,
            mock.patch.object(ui_components, "add_list_item_selector") as add_list,
            mock.patch.object(ui_components, "add_description") as add_no_results,
        ):
            component = ui_components.add_searchable_list(
                object(),
                "keys",
                records,
                lambda item: item["label"],
                12, 50, 78, 300,
                search_name="key_search",
                no_results_name="key_no_results",
                list_height=84,
                max_visible_items=4,
                selected_index=0,
                name_fields=("label",),
                key_fields=("fingerprint",),
            )

        self.assertEqual(component.filtered_records(), records)
        self.assertEqual(component.filtered_source_indices(), [0])
        self.assertEqual(add_search.call_args.args[1], "key_search")
        self.assertEqual(add_list.call_args.args[1], "keys")
        self.assertEqual(add_list.call_args.kwargs["selected_index"], 0)
        self.assertEqual(add_no_results.call_args.args[1], "key_no_results")

    def test_management_dialogs_use_the_shared_searchable_list(self):
        account_source = (
            PYTHON_ROOT / "majik_signature" / "account_ui.py"
        ).read_text(encoding="utf-8")
        contact_source = (
            PYTHON_ROOT / "majik_signature" / "trusted_signer_ui.py"
        ).read_text(encoding="utf-8")
        verify_source = (
            PYTHON_ROOT / "majik_signature" / "verify_ui.py"
        ).read_text(encoding="utf-8")
        self.assertIn("add_searchable_list", account_source)
        self.assertIn("add_searchable_list", contact_source)
        self.assertIn("add_searchable_list", verify_source)
        self.assertIn("selected_source_index()", account_source)
        self.assertIn("selected_source_index()", contact_source)

    def test_name_search_is_case_insensitive_and_fuzzy(self):
        records = [
            {"id": "bob", "label": "Bob Smith", "fingerprint": "B0B-key"},
            {"id": "alice", "label": "Alice Fabian", "fingerprint": "A1ice-key"},
            {"id": "alicia", "label": "Alicia Jones", "fingerprint": "Alicia-key"},
        ]
        results = ui_components.fuzzy_search_records(
            records, "Alcie",
            name_fields=("label",),
            key_fields=("fingerprint",),
        )
        self.assertEqual([item["id"] for item in results][0], "alice")

    def test_key_search_preserves_case_and_supports_prefix_or_fragment(self):
        records = [
            {"id": "one", "label": "Alice", "fingerprint": "AbCdEfGh123456"},
            {"id": "two", "label": "Bob", "fingerprint": "aBcDeFgH123456"},
        ]
        self.assertEqual(
            [item["id"] for item in ui_components.fuzzy_search_records(
                records, "AbCdEf", name_fields=("label",), key_fields=("fingerprint",)
            )],
            ["one"],
        )
        self.assertEqual(
            ui_components.fuzzy_search_records(
                records, "abcdef", name_fields=("label",), key_fields=("fingerprint",)
            ),
            [],
        )

    def test_search_returns_original_order_for_equal_matches(self):
        records = [
            {"id": "first", "label": "Morgan A"},
            {"id": "second", "label": "Morgan B"},
        ]
        self.assertEqual(
            [item["id"] for item in ui_components.fuzzy_search_records(
                records, "Morgan", name_fields=("label",), key_fields=()
            )],
            ["first", "second"],
        )

    def test_empty_search_returns_all_original_records(self):
        records = [{"id": "one"}, {"id": "two"}]
        self.assertEqual(
            ui_components.fuzzy_search_records(records, "", key_fields=("id",)),
            records,
        )


if __name__ == "__main__":
    unittest.main()

"""Tests for Writer signing wizard expiry presets and expected signer filtering."""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.sign_ui import (
    EXPIRATION_PRESETS,
    _execute_with_disposal,
    normalize_12h_time,
    _replace_list_items,
    _wizard_action_callbacks,
    eligible_expected_signer_contacts,
    expiration_to_utc,
    _has_optional_signing_algorithms,
    search_expected_signer_contacts,
    sign_wizard_page_geometry,
)


class SignWizardConfigurationTests(unittest.TestCase):
    def test_expiration_can_be_disabled(self):
        self.assertIsNone(expiration_to_utc(False, "7d"))

    def test_quick_hour_and_day_presets_convert_to_utc(self):
        now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(
            expiration_to_utc(True, "24h", now=now),
            "2026-12-17T04:00:00.000Z",
        )
        self.assertEqual(
            expiration_to_utc(True, "7d", now=now),
            "2026-12-23T04:00:00.000Z",
        )

    def test_every_quick_preset_is_available_and_resolves(self):
        preset_ids = [preset_id for preset_id, _label in EXPIRATION_PRESETS]
        self.assertEqual(
            preset_ids,
            ["24h", "3d", "7d", "14d", "30d", "90d", "6mo", "1y", "3y", "5y", "custom"],
        )
        self.assertEqual(len(preset_ids), len(set(preset_ids)))
        now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        for preset_id in preset_ids:
            with self.subTest(preset=preset_id):
                custom = (
                    {"year": 2027, "month": 1, "day": 15, "hour": 8, "minute": 30}
                    if preset_id == "custom" else ""
                )
                result = expiration_to_utc(True, preset_id, custom, now=now)
                self.assertTrue(result.endswith("Z"))

    def test_expiration_and_signer_controls_use_shared_native_components(self):
        source = (PYTHON_ROOT / "majik_signature" / "sign_ui.py").read_text(encoding="utf-8")
        self.assertIn('add_dropdown(\n        model, "expiry_preset"', source)
        self.assertIn('service="com.sun.star.awt.UnoControlComboBoxModel"', source)
        self.assertIn('add_search_field(\n        model, "contact_search"', source)
        self.assertIn('add_list_item_selector(\n        model, "available_contacts"', source)
        self.assertIn('add_list_item_selector(\n        model, "selected_contacts"', source)
        self.assertIn("add_button(", source)
        self.assertIn("WizardShell(", source)
        self.assertIn("normalize_12h_time(", source)
        self.assertIn("commit_custom_time_fields", source)
        self.assertIn("control.addActionListener(action_listener)", source)
        self.assertIn("control.addFocusListener(focus_listener)", source)
        self.assertIn('range(0, 60, 5)', source)
        self.assertNotIn("custom_expiry_time", source)

    def test_step_two_preset_profile_uses_compact_expected_signer_geometry(self):
        geometry = sign_wizard_page_geometry(
            1,
            configure_state={
                "expiration_enabled": False,
                "custom_expiry": False,
                "custom_profile": False,
            },
        )
        bounds = geometry["content_bounds"]
        self.assertEqual(geometry["contacts_top"], 187)
        self.assertEqual(bounds["available_contacts"][1], 259)
        self.assertNotIn("classical_algorithms", bounds)
        self.assertNotIn("post_quantum_algorithms", bounds)
        self.assertEqual(geometry["height"], 477)
        self.assertGreater(
            bounds["contact_label"][1],
            bounds["expiry_hint"][1] + bounds["expiry_hint"][3],
        )
        source = (PYTHON_ROOT / "majik_signature" / "sign_ui.py").read_text(encoding="utf-8")
        components_source = (PYTHON_ROOT / "majik_signature" / "ui_components.py").read_text(encoding="utf-8")
        self.assertIn("wizard_shell.set_page_geometry(", source)
        self.assertIn("resize_window=False", components_source)
        self.assertIn('"Sign document", width=620, height=620', source)

    def test_custom_profile_expands_only_for_optional_algorithm_controls(self):
        preset = sign_wizard_page_geometry(
            1,
            configure_state={"expiration_enabled": False, "custom_profile": False},
        )
        custom = sign_wizard_page_geometry(
            1,
            configure_state={"expiration_enabled": False, "custom_profile": True},
        )
        bounds = custom["content_bounds"]
        self.assertNotIn("profile_label", bounds)
        self.assertNotIn("signature_profile", bounds)
        self.assertEqual(bounds["custom_profile"], (14, 52, 286, 22))
        self.assertEqual(bounds["profile_description"][1], 80)
        self.assertEqual(bounds["classical_algorithms_label"][1], 112)
        self.assertEqual(custom["contacts_top"], 309)
        self.assertEqual(bounds["available_contacts"][1], 381)
        self.assertGreater(custom["height"], preset["height"])

    def test_custom_profile_is_unavailable_when_account_has_only_core_keys(self):
        self.assertFalse(_has_optional_signing_algorithms([
            "classic:ed25519", "pq:ml-dsa-87",
        ]))
        self.assertTrue(_has_optional_signing_algorithms([
            "classic:ed25519", "pq:ml-dsa-87", "pq:slh-dsa-sha2-128s",
        ]))
        source = (PYTHON_ROOT / "majik_signature" / "sign_ui.py").read_text(encoding="utf-8")
        self.assertIn("Enabled=custom_profile_available", source)
        self.assertIn("Custom profiles are unavailable because this Majik Key has only the core signing algorithms.", source)

    def test_custom_expiration_picker_uses_space_only_when_enabled_and_custom(self):
        without_picker = sign_wizard_page_geometry(
            1,
            configure_state={"expiration_enabled": True, "custom_expiry": False},
        )
        with_picker = sign_wizard_page_geometry(
            1,
            configure_state={"expiration_enabled": True, "custom_expiry": True},
        )
        disabled_but_custom_preset = sign_wizard_page_geometry(
            1,
            configure_state={"expiration_enabled": False, "custom_expiry": True},
        )
        self.assertNotIn("custom_expiry_date", without_picker["content_bounds"])
        self.assertIn("custom_expiry_date", with_picker["content_bounds"])
        self.assertNotIn("custom_expiry_date", disabled_but_custom_preset["content_bounds"])
        self.assertEqual(without_picker["contacts_top"], 187)
        self.assertEqual(with_picker["contacts_top"], 226)
        self.assertEqual(without_picker["height"], 477)
        self.assertEqual(with_picker["height"], 516)
        self.assertEqual(disabled_but_custom_preset["height"], without_picker["height"])

    def test_custom_12_hour_time_normalizes_am_and_pm_boundaries(self):
        self.assertEqual(normalize_12h_time("12", "05", "AM"), (0, 5))
        self.assertEqual(normalize_12h_time("12", "05", "PM"), (12, 5))
        self.assertEqual(normalize_12h_time("1", "09", "PM"), (13, 9))
        self.assertEqual(normalize_12h_time("11", "59", "AM"), (11, 59))
        self.assertEqual(normalize_12h_time("7", "5", "pm"), (19, 5))

    def test_custom_12_hour_time_clamps_values_to_valid_bounds(self):
        self.assertEqual(normalize_12h_time("13", "00", "PM"), (12, 0))
        self.assertEqual(normalize_12h_time("99", "99", "AM"), (0, 59))
        self.assertEqual(normalize_12h_time("0", "-3", "AM"), (1, 0))
        self.assertEqual(normalize_12h_time("-4", "60", "PM"), (13, 59))

    def test_custom_12_hour_time_still_rejects_non_numeric_fields_and_invalid_periods(self):
        for hour, minute, period in (
            ("x", "15", "PM"),
            ("8", "x", "PM"),
            ("8", "15", "late"),
        ):
            with self.subTest(hour=hour, minute=minute, period=period):
                with self.assertRaises(ValueError):
                    normalize_12h_time(hour, minute, period)

    def test_loaded_sidecar_status_survives_choose_page_refresh(self):
        source = (PYTHON_ROOT / "majik_signature" / "sign_ui.py").read_text(encoding="utf-8")
        self.assertIn('"sidecar_status_message": ""', source)
        self.assertIn('state["sidecar_status_message"] = message', source)
        self.assertIn('dialog.getControl("load_info").setText(state["sidecar_status_message"][:420])', source)

    def test_calendar_month_preset_clamps_to_last_day_of_target_month(self):
        now = datetime(2026, 1, 31, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(
            expiration_to_utc(True, "1y", now=now),
            "2027-01-31T04:00:00.000Z",
        )
        self.assertEqual(
            expiration_to_utc(True, "6mo", now=now),
            "2026-07-31T04:00:00.000Z",
        )
        self.assertEqual(
            expiration_to_utc(
                True,
                "custom",
                "2026-02-28 12:00",
                now=now,
            ),
            "2026-02-28T04:00:00.000Z",
        )

    def test_calendar_month_and_year_presets_match_desktop_date_rollover(self):
        august_end = datetime(2026, 8, 31, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(
            expiration_to_utc(True, "6mo", now=august_end),
            "2027-03-03T04:00:00.000Z",
        )

        leap_day = datetime(2024, 2, 29, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(
            expiration_to_utc(True, "1y", now=leap_day),
            "2025-03-01T04:00:00.000Z",
        )

    def test_custom_date_and_time_fields_convert_to_sdk_utc_timestamp(self):
        now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(
            expiration_to_utc(
                True,
                "custom",
                {"year": 2027, "month": 1, "day": 15, "hour": 8, "minute": 30},
                now=now,
            ),
            "2027-01-15T08:30:00.000Z",
        )

    def test_custom_date_and_time_fields_reject_invalid_calendar_values(self):
        with self.assertRaisesRegex(ValueError, "valid custom expiration"):
            expiration_to_utc(
                True,
                "custom",
                {"year": 2027, "month": 2, "day": 30, "hour": 8, "minute": 30},
                now=datetime(2026, 12, 16, tzinfo=timezone.utc),
            )

    def test_fuzzy_contact_search_ranks_typo_matches_and_excludes_selected_contacts(self):
        contacts = [
            {"id": "alice", "label": "Alice Fabian", "fingerprint": "fingerprint-alice"},
            {"id": "bob", "label": "Bob Smith", "fingerprint": "fingerprint-bob"},
            {"id": "carol", "label": "Carol Jones", "fingerprint": "fingerprint-carol"},
        ]
        results = search_expected_signer_contacts(contacts, "Alcie", selected_ids=["bob"])
        self.assertEqual([item["id"] for item in results], ["alice"])

    def test_fingerprint_search_preserves_case_sensitive_base64_identity(self):
        contacts = [
            {"id": "alice", "label": "Alice", "fingerprint": "AbCdEfGh12345678"},
        ]
        self.assertEqual(
            [item["id"] for item in search_expected_signer_contacts(contacts, "AbCdEfGh")],
            ["alice"],
        )
        self.assertEqual(
            search_expected_signer_contacts(contacts, "abcdefgh"),
            [],
        )

    def test_contact_search_matches_fingerprint_substrings_and_public_key_hits(self):
        contacts = [
            {"id": "alice", "label": "Alice", "fingerprint": "abc123456789"},
            {"id": "bob", "label": "Bob", "fingerprint": "def987654321"},
        ]
        fingerprint_results = search_expected_signer_contacts(contacts, "123456")
        self.assertEqual([item["id"] for item in fingerprint_results], ["alice"])
        public_key_results = search_expected_signer_contacts(
            contacts, "AQIDBAUGCA", public_key_matches=["bob"]
        )
        self.assertEqual([item["id"] for item in public_key_results], ["bob"])

    def test_custom_expiration_requires_local_datetime_and_future_time(self):
        now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
            expiration_to_utc(True, "custom", "not a date", now=now)
        with self.assertRaisesRegex(ValueError, "future"):
            expiration_to_utc(True, "custom", "2026-12-16 11:00", now=now)

    def test_unknown_expiration_preset_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "preset"):
            expiration_to_utc(True, "tomorrow", now=datetime.now(timezone.utc))

    def test_expected_signers_deduplicate_by_contact_id_and_fingerprint(self):
        contacts = [
            {
                "id": "alice",
                "label": "Alice",
                "fingerprint": "fingerprint-alice",
                "algorithms": ["classic:ed25519", "pq:ml-dsa-87"],
            },
            {
                "id": "alice",
                "label": "Alice duplicate",
                "fingerprint": "fingerprint-alice-duplicate",
                "algorithms": ["classic:ed25519", "pq:ml-dsa-87"],
            },
            {
                "id": "alice-copy",
                "label": "Alice copy",
                "fingerprint": "fingerprint-alice",
                "algorithms": ["classic:ed25519", "pq:ml-dsa-87"],
            },
            {
                "id": "bob",
                "label": "Bob",
                "fingerprint": "fingerprint-bob",
                "algorithms": ["classic:ed25519", "pq:ml-dsa-87"],
            },
        ]
        self.assertEqual(
            [contact["id"] for contact in eligible_expected_signer_contacts(contacts)],
            ["alice", "bob"],
        )
        self.assertEqual(
            [contact["id"] for contact in search_expected_signer_contacts(contacts, "")],
            ["alice", "bob"],
        )

    def test_expected_signers_require_both_default_hybrid_public_keys(self):
        contacts = [
            {"id": "alice", "algorithms": ["classic:ed25519", "pq:ml-dsa-87"]},
            {"id": "bob", "algorithms": ["classic:ed25519"]},
            {"id": "charlie", "algorithms": ["pq:ml-dsa-87"]},
            {"id": "dana", "algorithms": ["classic:ed25519", "pq:ml-dsa-87", "classic:x25519"]},
        ]
        self.assertEqual(
            [contact["id"] for contact in eligible_expected_signer_contacts(contacts)],
            ["alice", "dana"],
        )


    def test_expected_signers_are_filtered_for_a_custom_profile(self):
        contacts = [
            {
                "id": "alice",
                "algorithms": ["classic:ed25519", "pq:slh-dsa-sha2-192f", "pq:ml-dsa-87"],
            },
            {
                "id": "bob",
                "algorithms": ["classic:ed25519", "pq:ml-dsa-87"],
            },
            {
                "id": "carol",
                "algorithms": ["pq:slh-dsa-sha2-192f"],
            },
        ]
        required = ["classic:ed25519", "pq:slh-dsa-sha2-192f"]
        self.assertEqual(
            [item["id"] for item in eligible_expected_signer_contacts(contacts, required)],
            ["alice"],
        )


class SignWizardListReplacementTests(unittest.TestCase):
    def test_refresh_replaces_existing_list_items_instead_of_appending(self):
        class FakeModel:
            def __init__(self):
                self.items = ["stale", "duplicate"]

            def removeAllItems(self):
                self.items.clear()

            def insertItemText(self, index, value):
                self.items.insert(index, value)

        class FakeControl:
            def __init__(self):
                self.model = FakeModel()
                self.selected = None

            def getModel(self):
                return self.model

            def selectItemPos(self, index, select):
                self.selected = (index, select)

        control = FakeControl()
        _replace_list_items(control, ["Alice", "Bob"])
        self.assertEqual(control.model.items, ["Alice", "Bob"])
        _replace_list_items(control, ["Bob", "Carol"])
        self.assertEqual(control.model.items, ["Bob", "Carol"])
        self.assertEqual(control.selected, (-1, True))


class SignWizardCallbackTests(unittest.TestCase):
    def test_all_registered_button_callbacks_exist_and_set_expected_actions(self):
        state = {"action": "cancel"}
        callbacks = _wizard_action_callbacks(
            state,
            go_back=lambda: None,
            go_next=lambda: None,
            update_expiry_controls=lambda: None,
        )

        self.assertTrue(
            {"back", "next", "sign", "cancel",
             "seal_existing", "expiry_enabled", "expiry_preset"}.issubset(callbacks)
        )
        self.assertNotIn("manage_contacts", callbacks)

        expected_actions = {
            "sign": "sign",
            "cancel": "cancel",
            "seal_existing": "seal_existing",
        }
        for callback_name, expected_action in expected_actions.items():
            with self.subTest(callback=callback_name):
                state["action"] = "unchanged"
                callbacks[callback_name]()
                self.assertEqual(state["action"], expected_action)


class SignWizardDialogLifecycleTests(unittest.TestCase):
    def test_dialog_is_disposed_when_listener_registration_fails(self):
        class FakeDialog:
            def __init__(self):
                self.disposed = False

            def dispose(self):
                self.disposed = True

        dialog = FakeDialog()

        def fail_during_listener_registration():
            raise RuntimeError("UNO listener registration failed")

        with self.assertRaisesRegex(RuntimeError, "listener registration failed"):
            _execute_with_disposal(dialog, fail_during_listener_registration)

        self.assertTrue(dialog.disposed)


class SignWizardResponsiveGeometryTests(unittest.TestCase):
    def test_choose_step_uses_separated_label_value_rows_and_only_present_actions(self):
        geometry = sign_wizard_page_geometry(
            0,
            choose_state={
                "document": "test.odt",
                "location": "C:/docs/test.odt",
                "size": "9236 bytes",
                "note": "A Signed_ copy and detached .mjksig sidecar will be created.",
                "load_existing": True,
            },
        )
        bounds = geometry["content_bounds"]
        self.assertLess(geometry["height"], 390)
        self.assertIn("choose_document_label", bounds)
        self.assertIn("choose_document_value", bounds)
        self.assertIn("choose_location_value", bounds)
        self.assertIn("choose_size_value", bounds)
        self.assertGreater(bounds["choose_location_value"][1], bounds["choose_document_value"][1])
        self.assertGreater(bounds["choose_size_value"][1], bounds["choose_location_value"][1])
        self.assertIn("load_existing", bounds)
        self.assertNotIn("continue_existing", bounds)
        self.assertNotIn("seal_existing", bounds)

    def test_choose_step_source_uses_secondary_fills_and_semibold_values(self):
        source = (PYTHON_ROOT / "majik_signature" / "sign_ui.py").read_text(encoding="utf-8")
        self.assertIn("BackgroundColor=WARM_SURFACE", source)
        self.assertIn("value_font=_semibold_font_descriptor(10)", source)
        self.assertIn('"choose_{}".format(field_name)', source)
        self.assertIn('bounds["choose_{}_value".format(name)]', source)
        self.assertNotIn('bounds["choose_{}_surface"', source)
        self.assertIn("format_file_size(file_size)", source)
        self.assertIn("horizontal_padding=10", source)

    def test_preset_profile_hides_optional_algorithm_controls_and_compacts_expiration_area(self):
        geometry = sign_wizard_page_geometry(1, configure_state={"expiration_enabled": False})
        bounds = geometry["content_bounds"]
        self.assertIn("signature_profile", bounds)
        self.assertIn("custom_profile", bounds)
        self.assertNotIn("classical_algorithms", bounds)
        self.assertNotIn("post_quantum_algorithms", bounds)
        self.assertNotIn("core_profile_note", bounds)
        self.assertIn("expiry_preset", bounds)
        self.assertIn("expiry_hint", bounds)
        self.assertNotIn("custom_expiry_date", bounds)
        list_bottom = bounds["available_contacts"][1] + bounds["available_contacts"][3]
        manage_top = bounds["manage_expected"][1]
        self.assertGreaterEqual(manage_top - list_bottom, 6)
        self.assertEqual(geometry["contacts_top"], 187)
        self.assertEqual(geometry["height"], 477)


    def test_custom_profile_hides_preset_selector_and_collapses_configure_layout(self):
        preset = sign_wizard_page_geometry(
            1,
            configure_state={
                "expiration_enabled": False,
                "custom_expiry": False,
                "custom_profile": False,
            },
        )
        custom = sign_wizard_page_geometry(
            1,
            configure_state={
                "expiration_enabled": False,
                "custom_expiry": False,
                "custom_profile": True,
            },
        )
        bounds = custom["content_bounds"]
        self.assertNotIn("profile_label", bounds)
        self.assertNotIn("signature_profile", bounds)
        self.assertEqual(bounds["custom_profile"], (14, 52, 286, 22))
        self.assertEqual(bounds["profile_description"][1], 80)
        self.assertEqual(bounds["classical_algorithms_label"][1], 112)
        self.assertEqual(custom["contacts_top"], 309)
        self.assertEqual(bounds["available_contacts"][1], 381)
        self.assertGreater(custom["height"], preset["height"])

    def test_custom_profile_toggle_refreshes_visibility_and_dynamic_geometry(self):
        source = (PYTHON_ROOT / "majik_signature" / "sign_ui.py").read_text(encoding="utf-8")
        self.assertIn(
            "profile_selector_visible = state[\"page\"] == 1 and not append_existing and not custom",
            source,
        )
        self.assertIn('lambda: update_page(), "custom signature profile toggle"', source)
        self.assertIn('"custom_profile": page == 1 and not append_existing', source)

    def test_configure_step_shows_only_preset_when_expiration_is_enabled(self):
        geometry = sign_wizard_page_geometry(1, configure_state={
            "expiration_enabled": True, "custom_expiry": False,
        })
        self.assertIn("signature_profile", geometry["content_bounds"])
        self.assertIn("profile_description", geometry["content_bounds"])
        self.assertIn("expiry_preset", geometry["content_bounds"])
        self.assertNotIn("custom_expiry_date", geometry["content_bounds"])
        self.assertEqual(geometry["height"], 477)

    def test_configure_step_adds_custom_date_controls_without_empty_gaps(self):
        geometry = sign_wizard_page_geometry(1, configure_state={
            "expiration_enabled": True, "custom_expiry": True,
        })
        bounds = geometry["content_bounds"]
        self.assertIn("custom_expiry_date", bounds)
        self.assertIn("custom_expiry_hour", bounds)
        self.assertIn("expiry_hint", bounds)
        self.assertEqual(bounds["contact_label"][1], bounds["expiry_hint"][1] + bounds["expiry_hint"][3] + 10)
        self.assertEqual(bounds["custom_expiry_date"][1], 175)
        self.assertEqual(geometry["contacts_top"], 226)
        self.assertEqual(geometry["height"], 516)

    def test_review_expiration_tooltip_uses_its_own_value_control(self):
        source = (PYTHON_ROOT / "majik_signature" / "sign_ui.py").read_text(encoding="utf-8")
        self.assertIn('"review_{}_value".format(field_name)', source)
        self.assertIn('field_name == "expiration" else ""', source)
        self.assertIn("review_field_controls.extend(add_field_value_pair(", source)
        self.assertIn("set_field_value(value_control, field_value, horizontal_padding=10)", source)
        self.assertNotIn('"review_summary_top"', source)

    def test_review_step_grows_for_long_expected_signer_lists_but_stays_bounded(self):
        short = sign_wizard_page_geometry(2, "SIGNING ACCOUNT\nAlice\nPROFILE\nEd25519", "EXPECTED SIGNERS\nOpen signing")
        long = sign_wizard_page_geometry(2, "SIGNING ACCOUNT\nAlice\nPROFILE\nEd25519", "\n".join(["Expected signer"] * 30))
        self.assertGreaterEqual(short["height"], 300)
        self.assertGreater(long["height"], short["height"])
        self.assertLessEqual(long["height"], 550)
        self.assertIn("review_expiration_value", short["content_bounds"])

    def test_sign_step_uses_content_height_instead_of_a_full_wizard_canvas(self):
        geometry = sign_wizard_page_geometry(3, sign_text="READY TO SIGN\nThe original remains unchanged.")
        self.assertLess(geometry["height"], 300)
        self.assertIn("sign_summary", geometry["content_bounds"])

    def test_unknown_page_geometry_is_rejected(self):
        with self.assertRaises(ValueError):
            sign_wizard_page_geometry(4)

    def test_removed_manage_contacts_control_is_not_registered_as_a_listener(self):
        source = (PYTHON_ROOT / "majik_signature" / "sign_ui.py").read_text(encoding="utf-8")
        self.assertIn('for name in ("sign", "cancel", "seal_existing"):', source)
        self.assertNotIn('("sign", "cancel", "manage_contacts", "seal_existing")', source)
        self.assertIn('state["action"] = "manage_contacts"', source)
        self.assertIn('dialog.endExecute()', source)

    def test_signer_list_uses_one_contextual_action_instead_of_three_adjacent_buttons(self):
        source = (PYTHON_ROOT / "majik_signature" / "sign_ui.py").read_text(encoding="utf-8")
        self.assertIn('"manage_expected"', source)
        self.assertIn('setLabel("Add signer")', source)
        self.assertIn('setLabel("Remove signer")', source)
        self.assertIn('setLabel("Manage contacts")', source)
        self.assertNotIn('"clear_expected"', source)
        self.assertNotIn('"add_expected"', source)
        self.assertNotIn('"remove_expected"', source)



if __name__ == "__main__":
    unittest.main()

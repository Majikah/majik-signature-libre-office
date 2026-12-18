"""Tests for recovery phrase confirmation logic."""

import base64
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from majik_signature.bridge_client import BridgeError

from majik_signature.account_ui import (
    _account_label,
    _custom_profile_controls_visible,
    _has_optional_signing_algorithms,
    _account_profile_page_geometry,
    _build_signing_algorithm_checkboxes,
    _export_data_archive,
    _export_selected_key,
    _write_new_binary,
    confirmation_phrase_matches,
    choose_confirmation_positions,
    uppercase_confirmation_text,
    _attach_uppercase_text_listener,
    _confirm_typed_phrase,
    select_account_for_document_action,
    unlock_account_for_signing,
    verify_word_challenge,
)


class FixedRandom:
    def sample(self, population, count):
        self.asserted = (len(population), count)
        return [1, 5, 9]


class AccountWizardFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (
            Path(__file__).resolve().parents[2]
            / "extension" / "python" / "majik_signature" / "account_ui.py"
        ).read_text(encoding="utf-8")

    def test_create_wizard_restricts_recovery_length_and_uses_mnemonic_language_dropdown(self):
        self.assertIn('word_counts = ["12 words", "24 words"]', self.source)
        self.assertIn('model, "word_count", word_counts', self.source)
        self.assertIn('model, "language", language_labels', self.source)
        self.assertIn("supported_mnemonic_languages", self.source)
        self.assertNotIn('("word_count", "Recovery phrase length (12 or 24)', self.source)

    def test_create_wizard_reuses_wizard_shell_and_supports_repeated_seed_generation(self):
        self.assertIn("WizardShell(dialog, toolkit, parent, layout_scale)", self.source)
        self.assertIn('"regenerate": regenerate', self.source)
        self.assertIn("Generate another phrase", self.source)
        self.assertIn('client.request(\n            "mnemonic_generate"', self.source)

    def test_import_wizard_supports_backup_and_manual_recovery_sources(self):
        self.assertIn('modes = ["Backup file", "Recovery phrase"]', self.source)
        self.assertIn("def _import_account(context, frame, client, force_manual=False):", self.source)
        self.assertIn('model, "source_mode", modes', self.source)
        self.assertIn('model, "mnemonic"', self.source)
        self.assertIn("keys=selected_keys", self.source)

    def test_custom_algorithm_headings_are_scoped_to_custom_signing_step(self):
        self.assertEqual(
            self.source.count(
                "algorithm_controls, algorithm_heading_controls, algorithms_bottom ="
            ),
            2,
        )
        self.assertIn("heading_controls.append(heading_name)", self.source)
        self.assertEqual(
            self.source.count(
                "tuple(algorithm_controls.values()) + algorithm_heading_controls"
            ),
            2,
        )
        self.assertEqual(
            self.source.count("dialog.getControl(control_name).setVisible(show_custom)"),
            2,
        )
        self.assertEqual(
            self.source.count('dialog.getControl("keys_note").setVisible(show_custom)'),
            2,
        )

    def test_account_wizard_back_buttons_are_enabled_on_revisited_steps(self):
        self.assertEqual(
            self.source.count(
                'add_button(model, "back", "Back", 12, 310, 78, 22, variant="secondary", enabled=True)'
            ),
            2,
        )
        self.assertEqual(self.source.count('dialog.getControl("back").setVisible(page > 0)'), 2)

    def test_custom_algorithm_controls_only_show_on_custom_signing_step(self):
        self.assertTrue(_custom_profile_controls_visible(1, "custom"))
        for page, profile_id in (
            (0, "custom"),
            (2, "custom"),
            (3, "custom"),
            (1, "hybrid-standard"),
            (1, "maximum-pq"),
        ):
            with self.subTest(page=page, profile=profile_id):
                self.assertFalse(_custom_profile_controls_visible(page, profile_id))

    def test_custom_profiles_require_optional_signing_algorithms(self):
        core_only = [
            {"id": "classic:ed25519"},
            {"id": "pq:ml-dsa-87"},
        ]
        self.assertFalse(_has_optional_signing_algorithms(core_only))
        self.assertFalse(_has_optional_signing_algorithms([]))
        self.assertTrue(_has_optional_signing_algorithms(
            core_only + [{"id": "pq:slh-dsa-sha2-128s"}]
        ))

    def test_preset_and_custom_profile_shells_use_compact_geometry(self):
        preset = _account_profile_page_geometry(False, 341)
        custom = _account_profile_page_geometry(True, 341)
        self.assertEqual(preset, (600, 266, 226))
        self.assertEqual(custom, (600, 427, 387))
        self.assertLess(preset[1], custom[1])
        self.assertLessEqual(custom[1], 440)

    def test_algorithm_checkbox_shows_only_presentation_name(self):
        algorithm = {
            "id": "pq:ml-dsa-44",
            "name": "ML-DSA-44",
            "standard": "FIPS 204",
        }
        with (
            mock.patch(
                "majik_signature.account_ui._add_control", return_value=object()
            ) as add_control,
            mock.patch("majik_signature.account_ui.add_heading") as add_heading,
            mock.patch(
                "majik_signature.account_ui._font_descriptor", return_value="font"
            ),
        ):
            controls, headings, bottom = _build_signing_algorithm_checkboxes(
                object(), [algorithm],
                x=12, y=190, column_width=192, row_height=12, columns=3,
            )

        self.assertEqual(add_control.call_args.args[7], "ML-DSA-44")
        self.assertIn("NIST CATEGORY 2 · STRONG", add_heading.call_args.args[2])
        self.assertEqual(set(controls), {"pq:ml-dsa-44"})
        self.assertEqual(len(headings), 1)
        self.assertEqual(bottom, 213)

    def test_create_profile_step_uses_compact_columns_and_generate_label(self):
        self.assertEqual(
            self.source.count(
                "model, algorithms, x=12, y=190, column_width=192, row_height=12, columns=3"
            ),
            2,
        )
        self.assertIn('1: "Generate"', self.source)

    def test_create_and_import_wizards_refresh_shell_after_profile_selection(self):
        self.assertEqual(
            self.source.count('profile_listener = _wizard_item_listener(update_page, "account create profile")'),
            1,
        )
        self.assertEqual(
            self.source.count('profile_listener = _wizard_item_listener(update_page, "account import profile")'),
            1,
        )
        self.assertEqual(self.source.count("if custom_profile_available:"), 2)
        self.assertEqual(self.source.count('profile_ids.append("custom")'), 2)


class AccountUiTests(unittest.TestCase):
    def test_account_list_and_selected_key_label_include_the_human_name(self):
        account = {
            "label": "Production Signing Key",
            "fingerprint": "abcdef0123456789",
            "locked": True,
            "can_sign_with_default_hybrid_profile": False,
        }
        label = _account_label(account)
        self.assertIn("Production Signing Key", label)
        self.assertIn("abcdef012345", label)
        self.assertIn("Locked", label)

    def test_binary_export_writes_mjkkey_and_never_overwrites_existing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            requested_path = str(Path(directory) / "single-key")
            saved_path = _write_new_binary(requested_path, b"MJKKEY-test")
            self.assertTrue(saved_path.endswith(".mjkkey"))
            self.assertEqual(Path(saved_path).read_bytes(), b"MJKKEY-test")
            with self.assertRaises(FileExistsError):
                _write_new_binary(saved_path, b"replacement")

    def test_single_key_export_requests_mjkkey_and_confirms_locked_state(self):
        class FakeClient:
            def __init__(self):
                self.calls = []

            def request(self, operation, **parameters):
                self.calls.append((operation, parameters))
                return {
                    "format": "application/vnd.majikah.mjkkey",
                    "data_base64": base64.b64encode(b"MJKKEY-synthetic").decode("ascii"),
                    "locked_after_export": True,
                }

        client = FakeClient()
        with tempfile.TemporaryDirectory() as directory:
            destination = str(Path(directory) / "key.mjkkey")
            with (
                mock.patch("majik_signature.account_ui._choose_export_path", return_value=destination),
                mock.patch("majik_signature.account_ui._show") as show,
            ):
                self.assertTrue(_export_selected_key(
                    object(),
                    None,
                    client,
                    {"fingerprint": "fingerprint-123456"},
                ))
            self.assertEqual(
                client.calls,
                [("account_export", {"fingerprint": "fingerprint-123456", "format": "mjkkey"})],
            )
            self.assertEqual(Path(destination).read_bytes(), b"MJKKEY-synthetic")
            self.assertIn("now locked", show.call_args.args[3])

    def test_single_key_export_rejects_bridge_that_does_not_confirm_locking(self):
        class FakeClient:
            def request(self, operation, **parameters):
                return {
                    "data_base64": base64.b64encode(b"MJKKEY-synthetic").decode("ascii"),
                    "locked_after_export": False,
                }

        with tempfile.TemporaryDirectory() as directory:
            destination = str(Path(directory) / "key.mjkkey")
            with mock.patch("majik_signature.account_ui._choose_export_path", return_value=destination):
                with self.assertRaises(BridgeError):
                    _export_selected_key(
                        object(), None, FakeClient(), {"fingerprint": "fingerprint-123456"}
                    )
            self.assertFalse(Path(destination).exists())

    def test_bulk_export_uses_selected_scope_and_destination(self):
        class FakeClient:
            def __init__(self):
                self.calls = []

            def request(self, operation, **parameters):
                self.calls.append((operation, parameters))
                return {
                    "exported": True,
                    "scope": parameters["scope"],
                    "path": parameters["output_path"],
                    "accounts_exported": 2,
                    "contacts_exported": 3,
                }

        client = FakeClient()
        with (
            mock.patch("majik_signature.account_ui._export_scope_dialog", return_value="all"),
            mock.patch(
                "majik_signature.account_ui._choose_export_path",
                return_value="/tmp/majik-signature-all-backup.zip",
            ),
            mock.patch("majik_signature.account_ui._show") as show,
        ):
            self.assertTrue(_export_data_archive(object(), None, client))

        self.assertEqual(
            client.calls,
            [(
                "data_export",
                {
                    "scope": "all",
                    "output_path": "/tmp/majik-signature-all-backup.zip",
                },
            )],
        )
        self.assertIn("Keys exported: 2", show.call_args.args[3])
        self.assertIn("Contacts exported: 3", show.call_args.args[3])

    def test_destructive_confirmation_requires_exact_uppercase_phrase(self):
        self.assertTrue(confirmation_phrase_matches("DELETE MY KEY", "DELETE MY KEY"))
        self.assertTrue(confirmation_phrase_matches("DELETE MY KEY", "  DELETE MY KEY  "))
        self.assertFalse(confirmation_phrase_matches("DELETE MY KEY", "delete my key"))
        self.assertFalse(confirmation_phrase_matches("DELETE MY KEY", "DELETE ALL MY KEYS"))
        self.assertFalse(confirmation_phrase_matches("DELETE MY KEY", None))
        self.assertTrue(
            confirmation_phrase_matches("DELETE ALL MY KEYS", "DELETE ALL MY KEYS")
        )
        self.assertFalse(
            confirmation_phrase_matches("DELETE ALL MY KEYS", "DELETE MY KEY")
        )

    def test_confirmation_input_is_normalized_to_uppercase(self):
        self.assertEqual(uppercase_confirmation_text("delete all my keys"), "DELETE ALL MY KEYS")
        self.assertEqual(uppercase_confirmation_text("Delete My Key"), "DELETE MY KEY")

    def test_typed_destructive_confirmation_requests_live_uppercase_input(self):
        with mock.patch(
            "majik_signature.account_ui._form",
            return_value={"confirmation": "DELETE ALL MY KEYS"},
        ) as form:
            result = _confirm_typed_phrase(
                object(), None, "Delete all keys", "DELETE ALL MY KEYS",
                "This permanently removes all local key records.",
            )
        self.assertTrue(result)
        self.assertTrue(form.call_args.args[3][0][4])

    def test_live_text_listener_uppercases_input_as_it_changes(self):
        unohelper = types.ModuleType("unohelper")
        unohelper.Base = type("UnoBase", (), {})
        com = types.ModuleType("com")
        com.__path__ = []
        sun = types.ModuleType("com.sun")
        sun.__path__ = []
        star = types.ModuleType("com.sun.star")
        star.__path__ = []
        awt = types.ModuleType("com.sun.star.awt")
        awt.XTextListener = type("XTextListener", (), {})

        selection = object()

        class FakeControl:
            def __init__(self):
                self.value = "delete my key"
                self.listeners = []
                self.selection = selection

            def addTextListener(self, listener):
                self.listeners.append(listener)

            def getText(self):
                return self.value

            def setText(self, value):
                self.value = value

            def getSelection(self):
                return self.selection

            def setSelection(self, selection):
                self.selection = selection

        control = FakeControl()
        with mock.patch.dict(sys.modules, {
            "unohelper": unohelper,
            "com": com,
            "com.sun": sun,
            "com.sun.star": star,
            "com.sun.star.awt": awt,
        }):
            listener = _attach_uppercase_text_listener(control)
            listener.textChanged(types.SimpleNamespace(Source=control))

        self.assertEqual(control.getText(), "DELETE MY KEY")
        self.assertIs(control.selection, selection)

    def test_challenge_uses_one_based_positions(self):
        positions = choose_confirmation_positions(["w{}".format(i) for i in range(12)], FixedRandom())
        self.assertEqual(positions, [1, 5, 9])

    def test_challenge_verification_is_case_and_whitespace_insensitive(self):
        words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot",
                 "golf", "hotel", "india", "juliet", "kilo", "lima"]
        self.assertTrue(verify_word_challenge(words, [1, 5, 9], ["ALPHA", " echo ", "India"]))
        self.assertFalse(verify_word_challenge(words, [1, 5, 9], ["alpha", "wrong", "india"]))

    def test_challenge_requires_exactly_three_positions_and_answers(self):
        words = ["word"] * 12
        self.assertFalse(verify_word_challenge(words, [1, 2], ["word", "word"]))
        self.assertFalse(verify_word_challenge(words, [1, 2, 3], ["word", "word"]))

    def test_rejects_unsupported_phrase_lengths(self):
        with self.assertRaises(ValueError):
            choose_confirmation_positions(["word"] * 15, FixedRandom())


class SignUnlockTests(unittest.TestCase):
    class FakeClient:
        def __init__(self, account):
            self.account = account
            self.calls = []

        def request(self, operation, **parameters):
            self.calls.append((operation, parameters))
            return {"account": self.account}

    def test_locked_selected_key_is_unlocked_with_its_own_passphrase(self):
        client = self.FakeClient({
            "locked": False,
            "can_sign_with_default_hybrid_profile": True,
            "missing_hybrid_signing_keys": [],
        })
        with (
            mock.patch(
                "majik_signature.account_ui._form",
                return_value={"passphrase": "correct horse"},
            ),
            mock.patch("majik_signature.account_ui._show") as show,
        ):
            result = unlock_account_for_signing(
                object(), None, client, "fingerprint-2", "Work Key"
            )

        self.assertTrue(result)
        self.assertEqual(
            client.calls,
            [(
                "account_unlock",
                {"fingerprint": "fingerprint-2", "passphrase": "correct horse"},
            )],
        )
        show.assert_not_called()

    def test_wrong_passphrase_uses_concise_feedback_and_displays_attempt_counter(self):
        client = self.FakeClient({})
        client.request = lambda operation, **parameters: (_ for _ in ()).throw(
            BridgeError("unlock_failed", "Wrong passphrase. Attempt 4 of 25; 21 attempts remaining.")
        )
        with (
            mock.patch(
                "majik_signature.account_ui._form",
                return_value={"passphrase": "wrong"},
            ),
            mock.patch("majik_signature.account_ui._show") as show,
        ):
            result = unlock_account_for_signing(
                object(), None, client, "fingerprint-1", "Personal Key"
            )

        self.assertFalse(result)
        self.assertEqual(show.call_args.args[2], "Wrong passphrase")
        self.assertIn("Attempt 4 of 25", show.call_args.args[3])
        self.assertIn("21 attempts remaining", show.call_args.args[3])

    def test_session_unlock_limit_uses_a_distinct_lockout_message(self):
        client = self.FakeClient({})
        client.request = lambda operation, **parameters: (_ for _ in ()).throw(
            BridgeError(
                "unlock_attempts_exhausted",
                "This key has reached 25 incorrect passphrase attempts and is locked for the remainder of this LibreOffice session.",
            )
        )
        with (
            mock.patch(
                "majik_signature.account_ui._form",
                return_value={"passphrase": "any"},
            ),
            mock.patch("majik_signature.account_ui._show") as show,
        ):
            result = unlock_account_for_signing(
                object(), None, client, "fingerprint-1", "Personal Key"
            )

        self.assertFalse(result)
        self.assertEqual(show.call_args.args[2], "Key unlock locked for this session")
        self.assertIn("25 incorrect passphrase attempts", show.call_args.args[3])

    def test_cancelled_unlock_does_not_call_the_bridge(self):
        client = self.FakeClient({})
        with mock.patch(
            "majik_signature.account_ui._form", return_value=None
        ):
            result = unlock_account_for_signing(
                object(), None, client, "fingerprint-1", "Personal Key"
            )
        self.assertFalse(result)
        self.assertEqual(client.calls, [])

    def test_empty_passphrase_does_not_attempt_unlock(self):
        client = self.FakeClient({})
        with (
            mock.patch(
                "majik_signature.account_ui._form",
                return_value={"passphrase": ""},
            ),
            mock.patch("majik_signature.account_ui._show") as show,
        ):
            result = unlock_account_for_signing(
                object(), None, client, "fingerprint-1", "Personal Key"
            )
        self.assertFalse(result)
        self.assertEqual(client.calls, [])
        self.assertEqual(show.call_args.args[2], "Passphrase required")

    def test_unlocked_but_incomplete_key_does_not_proceed_to_signing(self):
        client = self.FakeClient({
            "locked": False,
            "can_sign_with_default_hybrid_profile": False,
            "missing_hybrid_signing_keys": ["ML-DSA-87"],
        })
        with (
            mock.patch(
                "majik_signature.account_ui._form",
                return_value={"passphrase": "correct horse"},
            ),
            mock.patch("majik_signature.account_ui._show") as show,
        ):
            result = unlock_account_for_signing(
                object(), None, client, "fingerprint-1", "Personal Key"
            )
        self.assertFalse(result)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(show.call_args.args[2], "Key not ready for signing")




class DocumentActionAccountOnboardingTests(unittest.TestCase):
    class FakeClient:
        def __init__(self, accounts=None, selected=None):
            self.accounts = list(accounts or [])
            self.selected = selected
            self.calls = []

        def request(self, operation, **parameters):
            self.calls.append((operation, parameters))
            if operation == "account_list":
                return {
                    "accounts": list(self.accounts),
                    "selected_fingerprint": self.selected,
                }
            if operation == "account_select":
                self.selected = parameters["fingerprint"]
                return {"selected_fingerprint": self.selected}
            raise AssertionError("Unexpected bridge operation: {}".format(operation))

    def test_no_local_keys_opens_manager_then_uses_newly_created_account(self):
        client = self.FakeClient()

        def onboard(_context, _frame, _client):
            _client.accounts = [{
                "label": "New Key",
                "fingerprint": "new-fingerprint",
            }]
            _client.selected = "new-fingerprint"

        with mock.patch(
            "majik_signature.account_ui.open_account_manager",
            side_effect=onboard,
        ) as manager:
            fingerprint, account = select_account_for_document_action(
                object(), None, client
            )

        manager.assert_called_once()
        self.assertEqual(fingerprint, "new-fingerprint")
        self.assertEqual(account["label"], "New Key")
        self.assertIn(("account_select", {"fingerprint": "new-fingerprint"}), client.calls)

    def test_cancelled_onboarding_returns_without_selecting_an_account(self):
        client = self.FakeClient()
        with mock.patch("majik_signature.account_ui.open_account_manager"):
            fingerprint, account = select_account_for_document_action(
                object(), None, client
            )
        self.assertIsNone(fingerprint)
        self.assertIsNone(account)
        self.assertFalse(any(operation == "account_select" for operation, _ in client.calls))

    def test_existing_selected_account_does_not_reopen_manager(self):
        client = self.FakeClient(
            accounts=[{"label": "Existing Key", "fingerprint": "existing"}],
            selected="existing",
        )
        with mock.patch(
            "majik_signature.account_ui.open_account_manager"
        ) as manager:
            fingerprint, account = select_account_for_document_action(
                object(), None, client
            )
        manager.assert_not_called()
        self.assertEqual(fingerprint, "existing")
        self.assertEqual(account["label"], "Existing Key")


if __name__ == "__main__":
    unittest.main()

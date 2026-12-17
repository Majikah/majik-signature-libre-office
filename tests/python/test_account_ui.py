"""Tests for recovery phrase confirmation logic."""

import sys
import types
import unittest
from unittest import mock

from majik_signature.bridge_client import BridgeError

from majik_signature.account_ui import (
    _account_label,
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

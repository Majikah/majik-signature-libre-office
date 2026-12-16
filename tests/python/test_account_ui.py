"""Tests for recovery phrase confirmation logic."""

import unittest
from unittest import mock

from majik_signature.bridge_client import BridgeError

from majik_signature.account_ui import (
    _account_label,
    confirmation_phrase_matches,
    choose_confirmation_positions,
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


if __name__ == "__main__":
    unittest.main()

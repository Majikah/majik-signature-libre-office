"""Tests for recovery phrase confirmation logic."""

import unittest

from majik_signature.account_ui import (
    confirmation_phrase_matches,
    choose_confirmation_positions,
    verify_word_challenge,
)


class FixedRandom:
    def sample(self, population, count):
        self.asserted = (len(population), count)
        return [1, 5, 9]


class AccountUiTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()

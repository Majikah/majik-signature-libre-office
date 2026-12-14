"""Tests for the persistent local JSONL bridge client."""

import pathlib
import subprocess
import sys
import unittest

from majik_signature.bridge_client import (
    BridgeClient,
    BridgeRemoteError,
    BridgeUnavailable,
)


ROOT = pathlib.Path(__file__).resolve().parents[2]
FAKE_BRIDGE = ROOT / "tests" / "fixtures" / "fake_bridge.py"


class BridgeClientTests(unittest.TestCase):
    def make_client(self, timeout=3.0):
        return BridgeClient([sys.executable, str(FAKE_BRIDGE)], timeout=timeout)

    def test_performs_capability_handshake_and_lists_accounts(self):
        client = self.make_client()
        try:
            result = client.request("account_list")
            self.assertEqual(client.capabilities["protocol_version"], 1)
            self.assertEqual(result["accounts"], [])
            self.assertIsNone(result["selected_fingerprint"])
        finally:
            client.close()

    def test_translates_structured_remote_errors(self):
        client = self.make_client()
        try:
            with self.assertRaises(BridgeRemoteError) as caught:
                client.request("fail")
            self.assertEqual(caught.exception.code, "test_error")
            self.assertEqual(caught.exception.message, "Test operation failed.")
        finally:
            client.close()

    def test_uses_fixed_arguments_without_a_shell(self):
        calls = []

        def factory(command, **kwargs):
            calls.append((command, kwargs.get("shell")))
            return subprocess.Popen(command, **kwargs)

        client = BridgeClient(
            [sys.executable, str(FAKE_BRIDGE)],
            timeout=3.0,
            popen_factory=factory,
        )
        try:
            client.request("account_list")
            self.assertEqual(len(calls), 1)
            self.assertIs(calls[0][1], False)
            self.assertEqual(calls[0][0][0], sys.executable)
        finally:
            client.close()

    def test_reports_missing_executable_without_falling_back_to_path(self):
        client = BridgeClient(["/definitely/not/a/majik-bridge"])
        with self.assertRaises(BridgeUnavailable) as caught:
            client.request("account_list")
        self.assertEqual(caught.exception.code, "bridge_start_failed")


if __name__ == "__main__":
    unittest.main()

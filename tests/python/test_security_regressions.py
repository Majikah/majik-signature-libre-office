"""Adversarial regression tests for bounded UI and bridge inputs."""

import sys
import tempfile
import unittest
from unittest.mock import patch

from majik_signature.bridge_client import BridgeClient, BridgeProtocolError
from majik_signature.ui import MAX_TEXT_INPUT_LENGTH, _add_control
from majik_signature.uno_helpers import log_exception


class _RecordingStream:
    def __init__(self):
        self.writes = []

    def write(self, value):
        self.writes.append(bytes(value))
        return len(value)

    def flush(self):
        return None


class _LiveProcess:
    def __init__(self):
        self.stdin = _RecordingStream()

    def poll(self):
        return None


class _Control:
    def __init__(self):
        self.properties = {}

    def setPropertyValue(self, name, value):
        self.properties[name] = value


class _DialogModel:
    def __init__(self):
        self.control = _Control()
        self.inserted = {}

    def createInstance(self, service):
        self.service = service
        return self.control

    def insertByName(self, name, control):
        self.inserted[name] = control


class SecurityRegressionTests(unittest.TestCase):
    def test_oversized_bridge_request_is_rejected_before_writing_to_stdin(self):
        secret = "TEST_ONLY_SECRET_INPUT_MUST_NOT_BE_ECHOED"
        process = _LiveProcess()
        client = BridgeClient([sys.executable])
        client._process = process

        try:
            with patch("majik_signature.bridge_client.MAX_REQUEST_BYTES", 128):
                with self.assertRaises(BridgeProtocolError) as caught:
                    client.request("account_create", mnemonic=secret * 8, passphrase=secret)

            self.assertEqual(caught.exception.code, "request_too_large")
            self.assertNotIn(secret, caught.exception.message)
            self.assertEqual(process.stdin.writes, [])
        finally:
            # The fake process is deliberately not started or owned by BridgeClient.
            client._process = None

    def test_bridge_transport_wipe_clears_mutable_secret_buffer(self):
        encoded = bytearray(b"synthetic-passphrase-payload")
        BridgeClient._wipe(encoded)
        self.assertEqual(encoded, bytearray())

    def test_all_edit_controls_receive_a_bounded_maximum_text_length(self):
        model = _DialogModel()
        # _add_control normally creates a UNO FontDescriptor; this unit test only
        # exercises text limits, so keep LibreOffice's runtime-only module out of scope.
        with patch("majik_signature.ui._font_descriptor", return_value=None):
            _add_control(
                model,
                "passphrase",
                "com.sun.star.awt.UnoControlEditModel",
                0, 0, 100, 20,
                MaxTextLen=MAX_TEXT_INPUT_LENGTH * 100,
            )
        self.assertEqual(model.control.properties["MaxTextLen"], MAX_TEXT_INPUT_LENGTH)

    def test_stricter_per_control_text_limit_is_preserved(self):
        model = _DialogModel()
        with patch("majik_signature.ui._font_descriptor", return_value=None):
            _add_control(
                model,
                "recovery_word",
                "com.sun.star.awt.UnoControlEditModel",
                0, 0, 100, 20,
                MaxTextLen=32,
            )
        self.assertEqual(model.control.properties["MaxTextLen"], 32)

    def test_diagnostic_logging_never_persists_sensitive_exception_text(self):
        sentinel = "DO_NOT_LOG_THIS_RECOVERY_PHRASE_OR_PASSPHRASE"
        with tempfile.TemporaryDirectory() as directory:
            log_path = directory + "/diagnostics.log"
            with patch(
                "majik_signature.uno_helpers.diagnostic_log_path",
                return_value=log_path,
            ):
                try:
                    raise RuntimeError("synthetic failure containing " + sentinel)
                except RuntimeError as error:
                    log_exception("test.sensitive_failure", error)

            with open(log_path, encoding="utf-8") as log:
                diagnostic_text = log.read()

        self.assertIn("test.sensitive_failure", diagnostic_text)
        self.assertIn("RuntimeError", diagnostic_text)
        self.assertNotIn(sentinel, diagnostic_text)


if __name__ == "__main__":
    unittest.main()

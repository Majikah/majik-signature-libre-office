"""Tests for the persistent local JSONL bridge client."""

import pathlib
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from majik_signature.bridge_client import (
    BridgeClient,
    BridgeRemoteError,
    BridgeUnavailable,
    _bridge_process_creation_flags,
    resolve_bridge_command,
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

    def test_data_export_request_sends_scope_and_destination_through_jsonl(self):
        client = self.make_client()
        try:
            result = client.request(
                "data_export",
                scope="contacts",
                output_path="/tmp/majik-contacts.zip",
            )
            self.assertEqual(result["operation"], "data_export")
        finally:
            client.close()

    def test_readiness_tracks_the_live_initialized_process(self):
        client = self.make_client()
        self.assertFalse(client.is_ready)
        try:
            client.request("account_list")
            self.assertTrue(client.is_ready)
        finally:
            client.close()
        self.assertFalse(client.is_ready)

    def test_windows_bridge_launch_suppresses_console_window(self):
        with patch(
            "majik_signature.bridge_client.platform.system",
            return_value="Windows",
        ), patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            self.assertEqual(_bridge_process_creation_flags(), 0x08000000)

    def test_non_windows_bridge_launch_keeps_default_creation_flags(self):
        with patch(
            "majik_signature.bridge_client.platform.system",
            return_value="Linux",
        ):
            self.assertEqual(_bridge_process_creation_flags(), 0)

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

    def test_resolves_package_location_from_component_context_singleton(self):
        with tempfile.TemporaryDirectory() as temporary:
            package_root = pathlib.Path(temporary)
            binary = package_root / "bridge" / "bin" / "linux-x86_64" / "majik-signature-office-bridge"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"synthetic bridge")
            binary.chmod(0o755)

            provider = types.SimpleNamespace(
                getPackageLocation=lambda extension_id: (
                    self.assertEqual(extension_id, "org.majikah.signature.libreoffice")
                    or "file:///installed/majik-signature-libreoffice.oxt"
                )
            )
            singleton_path = "/singletons/com.sun.star.deployment.PackageInformationProvider"
            calls = []

            def get_value(name):
                calls.append(name)
                self.assertEqual(name, singleton_path)
                return provider

            context = types.SimpleNamespace(getValueByName=get_value)
            uno_module = types.ModuleType("uno")
            uno_module.fileUrlToSystemPath = lambda url: (
                self.assertEqual(url, "file:///installed/majik-signature-libreoffice.oxt")
                or str(package_root)
            )

            with patch.dict(sys.modules, {"uno": uno_module}), patch(
                "majik_signature.bridge_client._platform_bundle_key",
                return_value=("linux-x86_64", False),
            ):
                command = resolve_bridge_command(context)

            self.assertEqual(command, [str(binary.resolve())])
            self.assertEqual(calls, [singleton_path])

    def test_reports_unavailable_package_provider_singleton(self):
        context = types.SimpleNamespace(getValueByName=lambda name: None)
        uno_module = types.ModuleType("uno")
        with patch.dict(sys.modules, {"uno": uno_module}):
            with self.assertRaises(BridgeUnavailable) as caught:
                resolve_bridge_command(context)
        self.assertEqual(caught.exception.code, "package_provider_unavailable")

    def test_reports_missing_executable_without_falling_back_to_path(self):
        client = BridgeClient(["/definitely/not/a/majik-bridge"])
        with self.assertRaises(BridgeUnavailable) as caught:
            client.request("account_list")
        self.assertEqual(caught.exception.code, "bridge_start_failed")


if __name__ == "__main__":
    unittest.main()

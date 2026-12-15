"""Tests for UNO frame initialization and window-peer handling."""

import os
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from majik_signature.uno_helpers import (
    diagnostic_log_path,
    frame_from_initialization_arguments,
    log_exception,
    open_diagnostic_log_directory,
    stable_error_code,
    window_peer_from_frame,
)


class UnoFrameHelpersTests(unittest.TestCase):
    def test_extracts_frame_directly_from_protocol_handler_arguments(self):
        frame = types.SimpleNamespace(getContainerWindow=lambda: object())

        self.assertIs(frame_from_initialization_arguments((frame,)), frame)

    def test_extracts_legacy_named_frame_property(self):
        frame = types.SimpleNamespace(getContainerWindow=lambda: object())
        property_value = types.SimpleNamespace(Name="Frame", Value=frame)

        self.assertIs(frame_from_initialization_arguments((property_value,)), frame)

    def test_returns_none_when_no_frame_is_supplied(self):
        self.assertIsNone(frame_from_initialization_arguments(()))
        self.assertIsNone(frame_from_initialization_arguments((object(),)))

    def test_queries_window_peer_from_container_window(self):
        peer_type = type("XWindowPeer", (), {})
        peer = object()
        container_window = object()
        frame = types.SimpleNamespace(getContainerWindow=lambda: container_window)
        uno_module = types.ModuleType("uno")
        uno_module.queryInterface = lambda interface, window: peer if (
            interface is peer_type and window is container_window
        ) else None
        awt_module = types.ModuleType("com.sun.star.awt")
        awt_module.XWindowPeer = peer_type
        modules = {
            "uno": uno_module,
            "com": types.ModuleType("com"),
            "com.sun": types.ModuleType("com.sun"),
            "com.sun.star": types.ModuleType("com.sun.star"),
            "com.sun.star.awt": awt_module,
        }
        for name in ("com", "com.sun", "com.sun.star"):
            modules[name].__path__ = []

        with patch.dict(sys.modules, modules):
            self.assertIs(window_peer_from_frame(frame), peer)

    def test_falls_back_to_toolkit_desktop_peer_when_frame_peer_is_unavailable(self):
        peer_type = type("XWindowPeer", (), {})
        desktop_peer = object()
        container_window = object()
        frame = types.SimpleNamespace(getContainerWindow=lambda: container_window)
        uno_module = types.ModuleType("uno")
        uno_module.queryInterface = lambda interface, window: None
        awt_module = types.ModuleType("com.sun.star.awt")
        awt_module.XWindowPeer = peer_type
        modules = {
            "uno": uno_module,
            "com": types.ModuleType("com"),
            "com.sun": types.ModuleType("com.sun"),
            "com.sun.star": types.ModuleType("com.sun.star"),
            "com.sun.star.awt": awt_module,
        }
        for name in ("com", "com.sun", "com.sun.star"):
            modules[name].__path__ = []
        toolkit = types.SimpleNamespace(getDesktopWindow=lambda: desktop_peer)

        with patch.dict(sys.modules, modules):
            self.assertIs(window_peer_from_frame(frame, toolkit), desktop_peer)

    def test_prefers_frame_peer_over_toolkit_desktop_peer(self):
        peer_type = type("XWindowPeer", (), {})
        frame_peer = object()
        desktop_peer = object()
        container_window = object()
        frame = types.SimpleNamespace(getContainerWindow=lambda: container_window)
        uno_module = types.ModuleType("uno")
        uno_module.queryInterface = lambda interface, window: frame_peer
        awt_module = types.ModuleType("com.sun.star.awt")
        awt_module.XWindowPeer = peer_type
        modules = {
            "uno": uno_module,
            "com": types.ModuleType("com"),
            "com.sun": types.ModuleType("com.sun"),
            "com.sun.star": types.ModuleType("com.sun.star"),
            "com.sun.star.awt": awt_module,
        }
        for name in ("com", "com.sun", "com.sun.star"):
            modules[name].__path__ = []
        toolkit = types.SimpleNamespace(
            getDesktopWindow=lambda: self.fail("desktop fallback should not be used")
        )

        with patch.dict(sys.modules, modules):
            self.assertIs(window_peer_from_frame(frame, toolkit), frame_peer)

    def test_uses_toolkit_desktop_peer_when_frame_is_unavailable(self):
        desktop_peer = object()
        toolkit = types.SimpleNamespace(getDesktopWindow=lambda: desktop_peer)
        self.assertIs(window_peer_from_frame(None, toolkit), desktop_peer)

    def test_error_codes_are_stable_and_namespaced(self):
        self.assertEqual(
            stable_error_code("bridge", "bridge_timeout"),
            "MSLO-BRIDGE-BRIDGE_TIMEOUT",
        )
        self.assertEqual(
            stable_error_code("document", "unsaved_document"),
            "MSLO-DOC-UNSAVED_DOCUMENT",
        )
        self.assertEqual(stable_error_code("ui"), "MSLO-UI-0001")
        self.assertEqual(
            stable_error_code("bridge", "bad code / value"),
            "MSLO-BRIDGE-BAD_CODE_VALUE",
        )

    def test_diagnostic_log_path_uses_the_system_temporary_directory(self):
        self.assertEqual(
            diagnostic_log_path(),
            os.path.join(tempfile.gettempdir(), "majik-signature-libreoffice.log"),
        )

    def test_log_exception_writes_type_and_traceback_without_raising(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch(
                "majik_signature.uno_helpers.diagnostic_log_path",
                return_value=os.path.join(directory, "diagnostics.log"),
            ):
                try:
                    raise RuntimeError("synthetic diagnostic failure")
                except RuntimeError as error:
                    log_exception("test.failure", error)
            with open(os.path.join(directory, "diagnostics.log"), encoding="utf-8") as log:
                content = log.read()
            self.assertIn("test.failure", content)
            self.assertIn("RuntimeError", content)
            self.assertIn("Stack frames (source lines and exception message omitted)", content)
            self.assertNotIn("synthetic diagnostic failure", content)

    def test_posix_log_folder_opener_uses_an_argument_array_without_a_shell(self):
        expected_directory = tempfile.gettempdir()
        with (
            patch("majik_signature.uno_helpers.os.name", "posix"),
            patch("majik_signature.uno_helpers.sys.platform", "linux"),
            patch("majik_signature.uno_helpers.shutil.which", return_value="/usr/bin/xdg-open"),
            patch("majik_signature.uno_helpers.subprocess.Popen") as popen,
        ):
            opened = open_diagnostic_log_directory()

        self.assertEqual(opened, expected_directory)
        popen.assert_called_once()
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["/usr/bin/xdg-open", expected_directory])
        self.assertTrue(kwargs["close_fds"])
        self.assertNotIn("shell", kwargs)

    def test_windows_log_folder_opener_uses_os_startfile(self):
        expected_directory = tempfile.gettempdir()
        with (
            patch("majik_signature.uno_helpers.os.name", "nt"),
            patch("majik_signature.uno_helpers.os.startfile", create=True) as startfile,
        ):
            opened = open_diagnostic_log_directory()

        self.assertEqual(opened, expected_directory)
        startfile.assert_called_once_with(expected_directory)

    def test_returns_none_when_headless_toolkit_has_no_desktop_peer(self):
        toolkit = types.SimpleNamespace(getDesktopWindow=lambda: None)
        self.assertIsNone(window_peer_from_frame(None, toolkit))

    def test_returns_none_when_frame_or_container_is_unavailable(self):
        self.assertIsNone(window_peer_from_frame(None))
        frame = types.SimpleNamespace(getContainerWindow=lambda: None)
        self.assertIsNone(window_peer_from_frame(frame))


if __name__ == "__main__":
    unittest.main()

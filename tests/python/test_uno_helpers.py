"""Tests for UNO frame initialization and window-peer handling."""

import os
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from majik_signature.ui import (
    _activate_dialog,
    _add_brand_logo,
    _brand_logo_url,
    _add_control,
    _listener,
    _appfont_size_to_pixels,
    _insert_list_items,
)
from majik_signature.uno_helpers import (
    diagnostic_log_path,
    diagnostic_log_text,
    frame_from_initialization_arguments,
    log_exception,
    open_diagnostic_log_directory,
    open_directory,
    open_file,
    open_url,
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

    def test_returns_frame_container_when_it_exposes_window_peer_toolkit(self):
        peer_toolkit = object()
        container_window = types.SimpleNamespace(getToolkit=lambda: peer_toolkit)
        frame = types.SimpleNamespace(getContainerWindow=lambda: container_window)

        self.assertIs(window_peer_from_frame(frame), container_window)

    def test_uses_none_parent_fallback_when_frame_container_is_only_xwindow(self):
        # The XWindow returned by getContainerWindow does not expose the
        # XWindowPeer.getToolkit method. The dialog caller then passes None to
        # createPeer, which is documented to use the toolkit desktop window.
        container_window = object()
        frame = types.SimpleNamespace(getContainerWindow=lambda: container_window)
        toolkit = types.SimpleNamespace(
            getDesktopWindow=lambda: self.fail("helper should not query desktop window")
        )

        self.assertIsNone(window_peer_from_frame(frame, toolkit))

    def test_returns_none_when_headless_frame_has_no_native_container(self):
        frame = types.SimpleNamespace(getContainerWindow=lambda: None)
        self.assertIsNone(window_peer_from_frame(frame))

    def test_returns_none_when_frame_is_unavailable(self):
        self.assertIsNone(window_peer_from_frame(None))

    def _fake_toolkit(self, calls=None):
        calls = calls if calls is not None else []

        class Device:
            def convertSizeToPixel(self, size, unit):
                calls.append(("convertSizeToPixel", size.Width, size.Height, unit))
                return types.SimpleNamespace(
                    Width=size.Width * 2,
                    Height=size.Height * 2,
                )

            def dispose(self):
                calls.append("device.dispose")

        return types.SimpleNamespace(
            createScreenCompatibleDevice=lambda width, height: Device()
        )

    def _fake_uno_module(self):
        def create_struct(name):
            self.assertEqual(name, "com.sun.star.awt.Size")
            return types.SimpleNamespace(Width=0, Height=0)

        return types.SimpleNamespace(
            createUnoStruct=create_struct,
            getConstantByName=lambda name: 17,
        )

    def test_appfont_size_uses_libreoffice_device_conversion(self):
        toolkit = self._fake_toolkit()
        with patch.dict(sys.modules, {"uno": self._fake_uno_module()}):
            self.assertEqual(_appfont_size_to_pixels(toolkit, 178, 104), (356, 208))

    def test_dialog_bounds_are_converted_to_pixels_before_peer_creation(self):
        toolkit = self._fake_toolkit()
        model_width = 178
        model_height = 104
        model = types.SimpleNamespace(
            getPropertyValue=lambda name: {
                "Width": model_width,
                "Height": model_height,
            }[name]
        )
        peer = object()
        state = {"width": 32767, "height": 32767}
        calls = []

        def set_model(value):
            calls.append("setModel")
            return True

        def set_pos_size(x, y, width, height, flags):
            calls.append(("setPosSize", width, height, flags))
            state["width"] = width
            state["height"] = height

        def create_peer(actual_toolkit, parent):
            calls.append(("createPeer", actual_toolkit, parent))
            self.assertEqual(state, {"width": 356, "height": 208})

        dialog = types.SimpleNamespace(
            setModel=set_model,
            setPosSize=set_pos_size,
            createPeer=create_peer,
            getPeer=lambda: peer,
            getPosSize=lambda: types.SimpleNamespace(
                Width=state["width"], Height=state["height"]
            ),
        )

        with (
            patch("majik_signature.ui.log_diagnostic"),
            patch.dict(sys.modules, {"uno": self._fake_uno_module()}),
        ):
            _activate_dialog(dialog, model, toolkit, None)

        self.assertEqual(
            calls,
            [
                "setModel",
                ("setPosSize", 356, 208, 15),
                ("createPeer", toolkit, None),
            ],
        )
        self.assertEqual(state, {"width": 356, "height": 208})

    def test_dialog_activation_repairs_native_bounds_after_peer_creation(self):
        toolkit = self._fake_toolkit()
        model_width = 206
        model_height = 194
        model = types.SimpleNamespace(
            getPropertyValue=lambda name: {
                "Width": model_width,
                "Height": model_height,
            }[name]
        )
        state = {"width": 32767, "height": 32767}
        peer = object()
        calls = []

        def create_peer(actual_toolkit, parent):
            calls.append("createPeer")
            state["width"] = 32767
            state["height"] = 32767

        def set_pos_size(x, y, width, height, flags):
            calls.append(("setPosSize", width, height, flags))
            state["width"] = width
            state["height"] = height

        dialog = types.SimpleNamespace(
            setModel=lambda value: True,
            setPosSize=set_pos_size,
            createPeer=create_peer,
            getPeer=lambda: peer,
            getPosSize=lambda: types.SimpleNamespace(
                Width=state["width"], Height=state["height"]
            ),
        )

        with (
            patch("majik_signature.ui.log_diagnostic"),
            patch.dict(sys.modules, {"uno": self._fake_uno_module()}),
        ):
            _activate_dialog(dialog, model, toolkit, object())

        self.assertEqual(state, {"width": 412, "height": 388})
        self.assertEqual(
            calls,
            [
                ("setPosSize", 412, 388, 15),
                "createPeer",
                ("setPosSize", 412, 388, 15),
            ],
        )

    def test_add_control_keeps_dialog_geometry_in_appfont_units(self):
        values = {}
        control = types.SimpleNamespace(
            setPropertyValue=lambda name, value: values.__setitem__(name, value)
        )
        inserted = {}
        dialog_model = types.SimpleNamespace(
            createInstance=lambda service: control,
            insertByName=lambda name, value: inserted.__setitem__(name, value),
        )

        _add_control(
            dialog_model,
            "probe",
            "com.sun.star.awt.UnoControlFixedTextModel",
            12,
            10,
            150,
            13,
            "Probe",
            FontDescriptor=object(),
        )

        self.assertEqual(
            {key: values[key] for key in ("PositionX", "PositionY", "Width", "Height")},
            {"PositionX": 12, "PositionY": 10, "Width": 150, "Height": 13},
        )
        self.assertIs(inserted["probe"], control)

    def test_list_items_are_inserted_through_xitemlist(self):
        calls = []
        list_model = types.SimpleNamespace(
            insertItemText=lambda position, label: calls.append((position, label))
        )
        _insert_list_items(list_model, ("Account A", "Account B"))
        self.assertEqual(calls, [(0, "Account A"), (1, "Account B")])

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

    def test_open_directory_uses_windows_folder_opener_without_a_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            calls = []
            with (
                patch("majik_signature.uno_helpers.os.name", "nt"),
                patch.object(os, "startfile", lambda path: calls.append(path), create=True),
            ):
                self.assertEqual(open_directory(directory), directory)
            self.assertEqual(calls, [directory])

    def test_open_directory_rejects_missing_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = os.path.join(directory, "missing")
            with self.assertRaises(NotADirectoryError):
                open_directory(missing)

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

    def test_open_file_uses_windows_registered_file_opener(self):
        with tempfile.NamedTemporaryFile() as file:
            calls = []
            with (
                patch("majik_signature.uno_helpers.os.name", "nt"),
                patch.object(os, "startfile", lambda path: calls.append(path), create=True),
            ):
                self.assertEqual(open_file(file.name), os.path.abspath(file.name))
            self.assertEqual(calls, [os.path.abspath(file.name)])

    def test_open_file_uses_posix_opener_without_a_shell(self):
        with tempfile.NamedTemporaryFile() as file:
            with (
                patch("majik_signature.uno_helpers.os.name", "posix"),
                patch("majik_signature.uno_helpers.sys.platform", "linux"),
                patch("majik_signature.uno_helpers.shutil.which", return_value="/usr/bin/xdg-open"),
                patch("majik_signature.uno_helpers.subprocess.Popen") as popen,
            ):
                opened = open_file(file.name)
            self.assertEqual(opened, os.path.abspath(file.name))
            args, kwargs = popen.call_args
            self.assertEqual(args[0], ["/usr/bin/xdg-open", os.path.abspath(file.name)])
            self.assertNotIn("shell", kwargs)
            self.assertTrue(kwargs["close_fds"])

    def test_open_file_rejects_missing_paths_and_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                open_file(os.path.join(directory, "missing.txt"))
            with self.assertRaises(FileNotFoundError):
                open_file(directory)

    def test_open_url_uses_trusted_majikah_https_host(self):
        url = "https://majikah.solutions/products/majik-signature/download"
        with patch("majik_signature.uno_helpers.os.name", "nt"):
            with patch("majik_signature.uno_helpers.os.startfile", create=True) as startfile:
                self.assertEqual(open_url(url), url)
        startfile.assert_called_once_with(url)

    def test_open_url_rejects_non_majikah_hosts_and_non_https_schemes(self):
        for url in (
            "http://majikah.solutions/products/majik-signature/download",
            "https://example.invalid/",
            "https://majikah.solutions@evil.invalid/",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    open_url(url)

    def test_diagnostic_log_text_reads_a_bounded_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "diagnostics.log")
            with open(path, "wb") as log:
                log.write(b"0123456789")
            with patch(
                "majik_signature.uno_helpers.diagnostic_log_path",
                return_value=path,
            ):
                content = diagnostic_log_text(max_bytes=4)
            self.assertTrue(content.startswith("[Earlier log content omitted"))
            self.assertTrue(content.endswith("6789"))

    def test_diagnostic_log_text_handles_a_missing_log(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "missing.log")
            with patch(
                "majik_signature.uno_helpers.diagnostic_log_path",
                return_value=path,
            ):
                self.assertEqual(
                    diagnostic_log_text(),
                    "No diagnostic log has been written yet.",
                )

    def test_brand_logo_url_resolves_from_installed_extension_location(self):
        with tempfile.TemporaryDirectory() as directory:
            logo_path = os.path.join(directory, "assets", "icon.png")
            os.makedirs(os.path.dirname(logo_path), exist_ok=True)
            with open(logo_path, "wb") as logo:
                logo.write(bytes.fromhex("89504e470d0a1a0a"))

            provider = types.SimpleNamespace(
                getPackageLocation=lambda extension_id: "package-url"
            )
            context = types.SimpleNamespace(getValueByName=lambda name: provider)
            uno_module = types.SimpleNamespace(
                fileUrlToSystemPath=lambda url: directory,
                systemPathToFileUrl=lambda path: "file-url:" + path,
            )

            with patch.dict(sys.modules, {"uno": uno_module}):
                resolved = _brand_logo_url(context)

            self.assertEqual(resolved, "file-url:" + os.path.realpath(logo_path))

    def test_listener_ends_standard_dialog_once_then_runs_callback(self):
        events = []
        dialog = types.SimpleNamespace(endExecute=lambda: events.append("endExecute"))
        callback = lambda: events.append("callback")

        unohelper = types.ModuleType("unohelper")
        unohelper.Base = type("UnoBase", (), {})
        com = types.ModuleType("com")
        com.__path__ = []
        sun = types.ModuleType("com.sun")
        sun.__path__ = []
        star = types.ModuleType("com.sun.star")
        star.__path__ = []
        awt = types.ModuleType("com.sun.star.awt")
        awt.XActionListener = type("XActionListener", (), {})

        with (
            patch.dict(sys.modules, {
                "unohelper": unohelper,
                "com": com,
                "com.sun": sun,
                "com.sun.star": star,
                "com.sun.star.awt": awt,
            }),
            patch("majik_signature.ui.log_diagnostic"),
        ):
            listener = _listener(dialog, callback, operation="form submit")
            listener.actionPerformed(None)

        self.assertEqual(events, ["endExecute", "callback"])

    def test_returns_none_when_frame_or_container_is_unavailable(self):
        self.assertIsNone(window_peer_from_frame(None))
        frame = types.SimpleNamespace(getContainerWindow=lambda: None)
        self.assertIsNone(window_peer_from_frame(frame))


if __name__ == "__main__":
    unittest.main()

"""Verify the registered Majik Signature protocol handler through a live UNO session."""

import os
import sys
import tempfile
import time

import uno


EXTENSION_PYTHON = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "extension", "python")
)
if EXTENSION_PYTHON not in sys.path:
    sys.path.insert(0, EXTENSION_PYTHON)

from majik_signature.uno_helpers import window_peer_from_frame


UNO_URL = "uno:socket,host=127.0.0.1,port=2002;urp;StarOffice.ComponentContext"
COMMAND_URL = "org.majikah.majiksignature:Home"
DIAGNOSTIC_URL = "org.majikah.majiksignature:DiagnosticProbe"
DIAGNOSTIC_LOG = os.path.join(tempfile.gettempdir(), "majik-signature-libreoffice.log")


def connect():
    local_context = uno.getComponentContext()
    resolver = local_context.ServiceManager.createInstanceWithContext(
        "com.sun.star.bridge.UnoUrlResolver", local_context
    )
    deadline = time.monotonic() + 30
    last_error = None
    while time.monotonic() < deadline:
        try:
            return resolver.resolve(UNO_URL)
        except Exception as error:
            last_error = error
            time.sleep(0.5)
    raise RuntimeError("LibreOffice UNO listener did not become available: {}".format(last_error))


def main():
    context = connect()
    service_manager = context.ServiceManager
    desktop = service_manager.createInstanceWithContext(
        "com.sun.star.frame.Desktop", context
    )
    document = desktop.loadComponentFromURL(
        "private:factory/swriter", "_blank", 0, tuple()
    )
    if document is None:
        raise RuntimeError("LibreOffice did not create a Writer document")

    try:
        frame = document.getCurrentController().getFrame()
        if os.path.exists(DIAGNOSTIC_LOG):
            os.remove(DIAGNOSTIC_LOG)

        toolkit = service_manager.createInstanceWithContext(
            "com.sun.star.awt.Toolkit", context
        )
        dialog_parent = window_peer_from_frame(frame, toolkit)
        if dialog_parent is None:
            # This workflow deliberately starts LibreOffice with --headless.
            # Headless VCL has no native desktop window to parent a visible
            # dialog to; that is not a failure of the non-visual dispatch test.
            print(
                "No native XWindowPeer is exposed in headless mode; "
                "interactive dialog peer validation is a desktop-only test."
            )
        else:
            print("UNO dialog parent peer resolved from frame or toolkit desktop.")
        transformer = service_manager.createInstanceWithContext(
            "com.sun.star.util.URLTransformer", context
        )
        command = uno.createUnoStruct("com.sun.star.util.URL")
        command.Complete = COMMAND_URL
        # PyUNO returns updated inout parameters as tuple values; assigning the
        # return is required to retain the parsed URL fields.
        _, command = transformer.parseStrict(command)
        expected_protocol = "org.majikah.majiksignature:"
        if command.Protocol != expected_protocol:
            raise RuntimeError(
                "URLTransformer parsed an unexpected protocol: {!r}".format(command.Protocol)
            )
        dispatch = frame.queryDispatch(command, "_self", 0)
        if dispatch is None:
            raise RuntimeError(
                "Majik Signature protocol handler was not registered for {}".format(COMMAND_URL)
            )
        if dispatch.getImplementationName() != "org.majikah.majiksignature.ProtocolHandler":
            raise RuntimeError("The resolved dispatch object is not the Majik Signature component")
        print("UNO protocol handler resolved:", dispatch.getImplementationName())

        # Resolve and execute a non-visual command to exercise the actual
        # AsyncCallback message queue and handler initialization on LibreOffice.
        probe_url = uno.createUnoStruct("com.sun.star.util.URL")
        probe_url.Complete = DIAGNOSTIC_URL
        _, probe_url = transformer.parseStrict(probe_url)
        probe_dispatch = frame.queryDispatch(probe_url, "_self", 0)
        if probe_dispatch is None:
            raise RuntimeError("The diagnostic protocol URL was not resolved")
        probe_dispatch.dispatch(probe_url, tuple())

        deadline = time.monotonic() + 10
        diagnostic_text = ""
        while time.monotonic() < deadline:
            try:
                with open(DIAGNOSTIC_LOG, "r", encoding="utf-8") as log:
                    diagnostic_text = log.read()
            except FileNotFoundError:
                pass
            if "command.diagnostic_probe.executed" in diagnostic_text:
                break
            time.sleep(0.1)

        if "handler.initialize frame_available=True" not in diagnostic_text:
            raise RuntimeError(
                "ProtocolHandler.XInitialization did not retain the active XFrame. "
                "Diagnostic log: {}".format(diagnostic_text[-2000:])
            )
        if "command.diagnostic_probe.executed" not in diagnostic_text:
            raise RuntimeError(
                "The AsyncCallback did not execute the diagnostic command. "
                "Diagnostic log: {}".format(diagnostic_text[-2000:])
            )
        print("UNO frame initialization and asynchronous dispatch probe passed.")
    finally:
        document.close(True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("UNO extension smoke test failed:", error, file=sys.stderr)
        raise

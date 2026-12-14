"""Small, testable helpers for LibreOffice's UNO frame lifecycle."""

import os
import tempfile
import threading
import time


def frame_from_initialization_arguments(arguments):
    """Return the XFrame supplied by ProtocolHandler.XInitialization.

    LibreOffice supplies the frame directly as the first sequence element.
    PropertyValue("Frame", ...) is also accepted for compatibility with hosts
    that wrap initialization arguments.
    """
    for argument in arguments or ():
        if getattr(argument, "Name", None) == "Frame":
            return getattr(argument, "Value", None)
        if callable(getattr(argument, "getContainerWindow", None)):
            return argument
    return None


def window_peer_from_frame(frame):
    """Query the XWindowPeer interface from an XFrame's container XWindow."""
    if frame is None:
        return None
    container_window = frame.getContainerWindow()
    if container_window is None:
        return None

    try:
        import uno
        from com.sun.star.awt import XWindowPeer
        return uno.queryInterface(XWindowPeer, container_window)
    except Exception:
        # A null parent is valid for XControl.createPeer; callers creating
        # message boxes must provide their toolkit's desktop peer as fallback.
        return None


def log_diagnostic(stage):
    """Append a non-sensitive lifecycle checkpoint to the local diagnostic log."""
    try:
        path = os.path.join(tempfile.gettempdir(), "majik-signature-libreoffice.log")
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
        with open(path, "a", encoding="utf-8") as log:
            log.write("{} thread={} {}\\n".format(timestamp, threading.get_ident(), stage))
    except Exception:
        # Logging must never interfere with LibreOffice's UI lifecycle.
        pass

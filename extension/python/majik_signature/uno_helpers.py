"""Small, testable helpers for LibreOffice's UNO frame lifecycle."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback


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


def diagnostic_log_path():
    """Return the absolute path of the local LibreOffice diagnostic log."""
    return os.path.join(tempfile.gettempdir(), "majik-signature-libreoffice.log")


def stable_error_code(category, reason=None):
    """Build a stable, namespaced error code suitable for support requests."""
    categories = {"bridge": "BRIDGE", "document": "DOC", "ui": "UI"}
    prefix = categories.get(str(category).lower(), "UI")
    value = str(reason or "0001").strip().upper()
    value = re.sub(r"[^A-Z0-9]+", "_", value).strip("_") or "0001"
    return "MSLO-{}-{}".format(prefix, value[:48])


def open_diagnostic_log_directory():
    """Open the directory containing the diagnostic log without invoking a shell."""
    directory = os.path.dirname(diagnostic_log_path())
    if os.name == "nt":
        startfile = getattr(os, "startfile", None)
        if not callable(startfile):
            raise OSError("Windows folder opener is unavailable")
        startfile(directory)
        return directory

    opener = "open" if sys.platform == "darwin" else "xdg-open"
    executable = shutil.which(opener)
    if not executable:
        raise OSError("{} is not available on this system".format(opener))
    subprocess.Popen(
        [executable, directory],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    return directory


def log_exception(stage, error):
    """Append exception type and traceback without allowing logging to raise."""
    try:
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
        frames = traceback.extract_tb(error.__traceback__)
        stack = "\n".join(
            "  File {!r}, line {}, in {}".format(
                frame.filename, frame.lineno, frame.name
            )
            for frame in frames
        )
        with open(diagnostic_log_path(), "a", encoding="utf-8") as log:
            log.write("\n{} thread={} {}\n".format(
                timestamp, threading.get_ident(), stage
            ))
            log.write("Exception type: {}\n".format(type(error).__name__))
            log.write("Stack frames (source lines and exception message omitted):\n")
            log.write((stack + "\n") if stack else "No Python stack frames were available.\n")
    except Exception:
        # Diagnostics must never interfere with LibreOffice's UI lifecycle.
        pass


def log_diagnostic(stage):
    """Append a non-sensitive lifecycle checkpoint to the local diagnostic log."""
    try:
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
        with open(diagnostic_log_path(), "a", encoding="utf-8") as log:
            log.write("{} thread={} {}\n".format(timestamp, threading.get_ident(), stage))
    except Exception:
        # Logging must never interfere with LibreOffice's UI lifecycle.
        pass

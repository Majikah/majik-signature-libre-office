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
from urllib.parse import urlsplit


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


def window_peer_from_frame(frame, toolkit=None):
    """Return the frame container when it exposes the XWindowPeer interface.

    PyUNO proxies expose supported UNO interfaces as callable attributes. The
    XWindowPeer.getToolkit() method is a direct capability check; do not call
    uno.queryInterface(), which is not exposed as a Python UNO helper.

    The toolkit argument is retained for compatibility with earlier callers.
    If the frame container is not a peer, callers may pass None to
    XControl.createPeer; LibreOffice documents that this selects the toolkit's
    desktop window.
    """
    if frame is None:
        return None

    try:
        container_window = frame.getContainerWindow()
    except Exception as error:
        log_exception("dialog_parent.frame_container_failed", error)
        return None

    if container_window is None:
        log_diagnostic("dialog_parent.frame_container_unavailable")
        return None

    try:
        peer_toolkit = container_window.getToolkit()
    except AttributeError:
        # A plain XWindow does not expose XWindowPeer.getToolkit().
        log_diagnostic("dialog_parent.frame_container_not_peer")
        return None
    except Exception as error:
        log_exception("dialog_parent.frame_peer_capability_check_failed", error)
        return None

    if peer_toolkit is None:
        log_diagnostic("dialog_parent.frame_peer_toolkit_unavailable")
        return None

    log_diagnostic("dialog_parent.source=frame_container")
    return container_window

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


def open_directory(directory):
    """Open an existing local directory without shell interpolation."""
    directory = os.path.abspath(os.fspath(directory))
    if not os.path.isdir(directory):
        raise NotADirectoryError("The requested local directory is unavailable")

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


def open_file(file_path):
    """Open an existing regular local file with its registered desktop application."""
    file_path = os.path.abspath(os.fspath(file_path))
    if os.path.islink(file_path) or not os.path.isfile(file_path):
        raise FileNotFoundError("The requested local file is unavailable")

    if os.name == "nt":
        startfile = getattr(os, "startfile", None)
        if not callable(startfile):
            raise OSError("Windows file opener is unavailable")
        startfile(file_path)
        return file_path

    opener = "open" if sys.platform == "darwin" else "xdg-open"
    executable = shutil.which(opener)
    if not executable:
        raise OSError("{} is not available on this system".format(opener))
    subprocess.Popen(
        [executable, file_path],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    return file_path


def open_url(url):
    """Open the approved Majikah HTTPS product URL with the default browser."""
    parsed = urlsplit(str(url))
    if (
        parsed.scheme.lower() != "https"
        or parsed.hostname is None
        or parsed.hostname.lower() != "majikah.solutions"
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("Only trusted Majikah HTTPS links can be opened")

    if os.name == "nt":
        startfile = getattr(os, "startfile", None)
        if not callable(startfile):
            raise OSError("Windows URL opener is unavailable")
        startfile(str(url))
        return str(url)

    opener = "open" if sys.platform == "darwin" else "xdg-open"
    executable = shutil.which(opener)
    if not executable:
        raise OSError("{} is not available on this system".format(opener))
    subprocess.Popen(
        [executable, str(url)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    return str(url)


def diagnostic_log_text(max_bytes=1024 * 1024):
    """Read a bounded copy of the diagnostic log for support sharing."""
    path = diagnostic_log_path()
    try:
        with open(path, "rb") as log:
            log.seek(0, os.SEEK_END)
            size = log.tell()
            if size > max_bytes:
                log.seek(-max_bytes, os.SEEK_END)
                data = log.read(max_bytes)
                prefix = "[Earlier log content omitted; showing the latest {} bytes.]\n".format(max_bytes)
            else:
                log.seek(0)
                data = log.read(max_bytes)
                prefix = ""
    except FileNotFoundError:
        return "No diagnostic log has been written yet."
    except OSError:
        raise OSError("The diagnostic log could not be read")
    return prefix + data.decode("utf-8", errors="replace")


def open_diagnostic_log_directory():
    """Open the directory containing the diagnostic log without invoking a shell."""
    return open_directory(os.path.dirname(diagnostic_log_path()))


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

"""Persistent, local JSONL client for the bundled Majik Signature Rust bridge.

Only the resolved in-package executable is launched. No shell, user-controlled argv,
environment overrides, or secret-bearing command-line arguments are used.
"""

import atexit
import json
import os
import platform
import queue
import subprocess
import threading
import uuid


PROTOCOL_VERSION = 1
MAX_RESPONSE_BYTES = 44 * 1024 * 1024
MAX_REQUEST_BYTES = 44 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 60.0
_EXTENSION_ID = "org.majikah.signature.libreoffice"
_PROCESS_LOCK = threading.Lock()
_SHARED_CLIENT = None


class BridgeError(RuntimeError):
    """Base error raised by the local bridge client."""

    def __init__(self, code, message):
        self.code = code
        self.message = message
        super().__init__(message)


class BridgeUnavailable(BridgeError):
    """The expected native helper is not installed or could not be started."""


class BridgeProtocolError(BridgeError):
    """The helper returned a malformed, oversized, or mismatched response."""


class BridgeRemoteError(BridgeError):
    """The helper returned a structured operation error."""


def _platform_bundle_key():
    system = platform.system().lower()
    if system == "windows":
        os_name = "windows"
    elif system == "linux":
        os_name = "linux"
    elif system == "darwin":
        os_name = "macos"
    else:
        raise BridgeUnavailable(
            "unsupported_platform",
            "This Majik Signature build does not include a Rust bridge for this operating system.",
        )

    machine = platform.machine().lower()
    aliases = {
        "amd64": "x86_64",
        "x64": "x86_64",
        "x86_64": "x86_64",
        "arm64": "aarch64",
        "aarch64": "aarch64",
    }
    arch = aliases.get(machine)
    if not arch:
        raise BridgeUnavailable(
            "unsupported_architecture",
            "This Majik Signature build does not include a Rust bridge for this CPU architecture.",
        )
    return "{}-{}".format(os_name, arch), os_name == "windows"


def _bridge_process_creation_flags():
    """Hide the protocol-only bridge console on Windows while retaining stdio pipes."""
    if platform.system().lower() == "windows":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def resolve_bridge_command(context):
    """Return the absolute in-package bridge command for this host platform."""
    try:
        import uno

        # PackageInformationProvider is a component-context singleton, not a
        # regular service created by XMultiComponentFactory.
        provider = context.getValueByName(
            "/singletons/com.sun.star.deployment.PackageInformationProvider"
        )
        if provider is None:
            raise BridgeUnavailable(
                "package_provider_unavailable",
                "LibreOffice did not expose its extension package information provider.",
            )
        package_url = provider.getPackageLocation(_EXTENSION_ID)
        if not package_url:
            raise BridgeUnavailable(
                "extension_location_unavailable",
                "LibreOffice did not return an installation location for Majik Signature.",
            )
        package_root = uno.fileUrlToSystemPath(package_url)
        bundle_key, is_windows = _platform_bundle_key()
        binary_name = "majik-signature-office-bridge.exe" if is_windows else "majik-signature-office-bridge"
        candidate = os.path.join(package_root, "bridge", "bin", bundle_key, binary_name)
        root = os.path.realpath(package_root)
        resolved = os.path.realpath(candidate)
        if os.path.commonpath((root, resolved)) != root:
            raise BridgeUnavailable("invalid_install_path", "The bundled Rust bridge path is invalid.")
        if os.path.islink(candidate) or not os.path.isfile(candidate):
            raise BridgeUnavailable(
                "bridge_not_bundled",
                "The Rust bridge executable is not included in this extension package for this platform.",
            )
        if not is_windows and not os.access(candidate, os.X_OK):
            raise BridgeUnavailable(
                "bridge_not_executable",
                "The bundled Rust bridge does not have executable permissions. Reinstall the extension package.",
            )
        return [resolved]
    except BridgeError:
        raise
    except Exception:
        raise BridgeUnavailable(
            "extension_location_unavailable",
            "LibreOffice could not resolve the installed Majik Signature extension location.",
        )


class BridgeClient:
    """Own one persistent bridge process and serialize JSONL operations."""

    def __init__(self, command, timeout=DEFAULT_TIMEOUT_SECONDS, popen_factory=None):
        if not command or not isinstance(command, (list, tuple)):
            raise ValueError("command must be a non-empty argument sequence")
        self._command = tuple(command)
        self._timeout = float(timeout)
        self._popen_factory = popen_factory or subprocess.Popen
        self._process = None
        self._reader_thread = None
        self._responses = queue.Queue()
        self._lock = threading.RLock()
        self._capabilities = None

    @property
    def capabilities(self):
        """Return the cached bridge capabilities after the first successful request."""
        return self._capabilities

    @property
    def is_ready(self):
        """Whether the initialized bridge process is still alive and reusable."""
        process = self._process
        return (
            self._capabilities is not None
            and process is not None
            and process.poll() is None
        )

    def request(self, operation, **parameters):
        """Send one operation and return its result object."""
        if not isinstance(operation, str) or not operation:
            raise ValueError("operation must be a non-empty string")
        with self._lock:
            self._ensure_started()
            return self._request_locked(operation, parameters)

    def close(self):
        """Ask the bridge to lock all accounts, then reap its child process."""
        with self._lock:
            process = self._process
            if process is None:
                return
            if process.poll() is None:
                try:
                    self._request_locked("shutdown", {})
                except BridgeError:
                    pass
                try:
                    process.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    try:
                        process.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            self._discard_process()

    def _ensure_started(self):
        if self._process is not None and self._process.poll() is None:
            return
        if self._process is not None:
            self._discard_process()

        try:
            self._process = self._popen_factory(
                list(self._command),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                shell=False,
                bufsize=0,
                close_fds=True,
                creationflags=_bridge_process_creation_flags(),
            )
        except Exception:
            self._process = None
            raise BridgeUnavailable(
                "bridge_start_failed",
                "The local Majik Signature Rust bridge could not be started.",
            )

        self._responses = queue.Queue()
        self._reader_thread = threading.Thread(
            target=self._read_responses,
            name="majik-signature-bridge-reader",
            daemon=True,
        )
        self._reader_thread.start()
        result = self._request_locked("capabilities", {})
        if result.get("protocol_version") != PROTOCOL_VERSION:
            self._discard_process()
            raise BridgeProtocolError(
                "unsupported_protocol",
                "The bundled Rust bridge does not support the required protocol version.",
            )
        self._capabilities = result

    def _request_locked(self, operation, parameters):
        process = self._process
        if process is None or process.poll() is not None:
            raise BridgeUnavailable("bridge_not_running", "The local Rust bridge is not running.")

        request_id = uuid.uuid4().hex
        payload = {
            "protocol_version": PROTOCOL_VERSION,
            "request_id": request_id,
            "op": operation,
        }
        payload.update(parameters)

        # Mutable transport storage is overwritten immediately after the pipe write.
        # Python's JSON encoder may still create short-lived immutable copies.
        encoded = bytearray(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        encoded.append(10)
        if len(encoded) > MAX_REQUEST_BYTES:
            self._wipe(encoded)
            payload.clear()
            raise BridgeProtocolError(
                "request_too_large",
                "The request exceeds the local bridge input safety limit.",
            )
        try:
            process.stdin.write(memoryview(encoded))
            process.stdin.flush()
        except Exception:
            self._wipe(encoded)
            self._discard_process()
            raise BridgeUnavailable("bridge_write_failed", "The request could not be sent to the local Rust bridge.")
        self._wipe(encoded)
        payload.clear()

        try:
            line = self._responses.get(timeout=self._timeout)
        except queue.Empty:
            self._discard_process()
            raise BridgeUnavailable(
                "bridge_timeout",
                "The local Rust bridge did not respond in time and was stopped.",
            )
        if line is None:
            self._discard_process()
            raise BridgeUnavailable("bridge_exited", "The local Rust bridge exited unexpectedly.")
        if isinstance(line, BridgeProtocolError):
            self._discard_process()
            raise line

        try:
            response = json.loads(line)
        except Exception:
            self._wipe(line)
            self._discard_process()
            raise BridgeProtocolError("invalid_response", "The local Rust bridge returned invalid JSON.")
        self._wipe(line)
        if not isinstance(response, dict) or response.get("protocol_version") != PROTOCOL_VERSION:
            self._discard_process()
            raise BridgeProtocolError("invalid_response", "The local Rust bridge returned an invalid response envelope.")
        if response.get("request_id") != request_id:
            self._discard_process()
            raise BridgeProtocolError("response_mismatch", "The local Rust bridge response did not match the request.")
        if response.get("ok") is not True:
            error = response.get("error") or {}
            raise BridgeRemoteError(
                str(error.get("code", "operation_failed")),
                str(error.get("message", "The local Rust bridge operation failed.")),
            )
        result = response.get("result")
        if not isinstance(result, dict):
            raise BridgeProtocolError("invalid_response", "The local Rust bridge returned an invalid result object.")
        return result

    def _read_responses(self):
        process = self._process
        responses = self._responses
        try:
            while process is not None and process.stdout is not None:
                line = process.stdout.readline(MAX_RESPONSE_BYTES + 1)
                if not line:
                    break
                if len(line) > MAX_RESPONSE_BYTES or not line.endswith(b"\n"):
                    responses.put(
                        BridgeProtocolError("response_too_large", "The local Rust bridge response exceeded the safety limit.")
                    )
                    return
                responses.put(bytearray(line))
        except Exception:
            pass
        responses.put(None)

    def _discard_process(self):
        process = self._process
        self._process = None
        self._capabilities = None
        if process is None:
            return
        for stream in (process.stdin, process.stdout):
            try:
                if stream:
                    stream.close()
            except Exception:
                pass
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=1.0)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass

    @staticmethod
    def _wipe(buffer):
        for index in range(len(buffer)):
            buffer[index] = 0
        buffer.clear()


def get_bridge_client(context):
    """Get the shared process client for this LibreOffice extension instance."""
    global _SHARED_CLIENT
    with _PROCESS_LOCK:
        if _SHARED_CLIENT is None:
            _SHARED_CLIENT = BridgeClient(resolve_bridge_command(context))
        return _SHARED_CLIENT


def close_bridge_client():
    """Lock accounts and stop the shared child process during Python runtime shutdown."""
    global _SHARED_CLIENT
    with _PROCESS_LOCK:
        client = _SHARED_CLIENT
        _SHARED_CLIENT = None
    if client is not None:
        client.close()


atexit.register(close_bridge_client)

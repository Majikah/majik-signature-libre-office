"""UNO protocol-handler entry point for the Majik Signature menu."""

import os
import sys

import unohelper
from com.sun.star.frame import XDispatch, XDispatchProvider
from com.sun.star.lang import XInitialization, XServiceInfo

_PYTHON_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PYTHON_ROOT not in sys.path:
    sys.path.insert(0, _PYTHON_ROOT)

from majik_signature.ui import open_home, open_information
from majik_signature.bridge_client import BridgeError, get_bridge_client
from majik_signature.account_ui import open_account_manager
from majik_signature.document_actions import DocumentActionError, sign_active_writer_document

PROTOCOL = "org.majikah.majiksignature:"
IMPLEMENTATION_NAME = "org.majikah.majiksignature.ProtocolHandler"
SERVICE_NAMES = ("com.sun.star.frame.ProtocolHandler",)


class MajikSignatureProtocolHandler(unohelper.Base, XDispatchProvider, XDispatch, XInitialization, XServiceInfo):
    """Dispatches extension menu URLs to native LibreOffice dialogs."""

    def __init__(self, context):
        self._context = context
        self._frame = None

    def initialize(self, arguments):
        for argument in arguments:
            try:
                if argument.Name == "Frame":
                    self._frame = argument.Value
            except AttributeError:
                continue

    def queryDispatch(self, url, target, flags):
        return self if getattr(url, "Protocol", "") == PROTOCOL else None

    def queryDispatches(self, requests):
        return tuple(self.queryDispatch(r.FeatureURL, r.Target, r.SearchFlags) for r in requests)

    def dispatch(self, url, arguments):
        command = (getattr(url, "Path", "") or "").strip("/")
        if not command:
            command = (getattr(url, "Name", "") or "Home").strip("/")
        if command in ("Home", "Open"):
            status = "RUST BRIDGE  ·  NOT CONNECTED\nInstall the platform-matched extension package to enable local key management."
            can_sign_document = False
            try:
                client = get_bridge_client(self._context)
                listing = client.request("account_list")
                accounts = listing.get("accounts") or []
                selected = listing.get("selected_fingerprint")
                active = next((item for item in accounts if item.get("fingerprint") == selected), None)
                if not accounts:
                    status = "NO KEY ACCOUNT  ·  CREATE OR IMPORT\nThe local Rust bridge is connected and ready for account setup."
                elif active is None:
                    status = "{} LOCAL ACCOUNTS  ·  SELECT ONE".format(len(accounts))
                elif active.get("locked"):
                    status = "KEY ACCOUNT  ·  LOCKED\nUnlock the selected account before signing can be enabled."
                elif active.get("can_sign_with_default_hybrid_profile"):
                    status = "HYBRID PROFILE  ·  READY\nThe selected account has the required private keys."
                    can_sign_document = True
                else:
                    missing = ", ".join(active.get("missing_hybrid_signing_keys") or [])
                    status = "KEY ACCOUNT  ·  INCOMPLETE\nMissing required keys: {}".format(missing or "unknown")
            except BridgeError as error:
                status = "RUST BRIDGE  ·  UNAVAILABLE\n{}".format(error.message)
            open_home(
                self._context,
                self._frame,
                status_text=status,
                manage_keys_callback=self._open_account_manager,
                sign_document_callback=self._sign_active_document if can_sign_document else None,
            )
        elif command == "ManageKeys":
            self._open_account_manager()
        elif command == "SignDocument":
            self._sign_active_document()
        elif command == "VerifyDocument":
            open_information(
                self._context,
                self._frame,
                "Verification not available yet",
                "Detached signature verification is the next document workflow milestone.",
            )
        elif command == "About":
            open_information(self._context, self._frame, "About Majik Signature",
                "Majik Signature for LibreOffice\n\nLocal-first document signing and verification, "
                "powered by Majikah's Rust SDKs.\n\nPre-alpha · Apache-2.0")

    def _open_account_manager(self):
        try:
            client = get_bridge_client(self._context)
            open_account_manager(self._context, self._frame, client)
        except BridgeError as error:
            open_information(self._context, self._frame, "Rust bridge unavailable", error.message)

    def _sign_active_document(self):
        """Save and sign the active Writer document through the local Rust bridge."""
        try:
            client = get_bridge_client(self._context)
            result = sign_active_writer_document(self._frame, client)
            sidecar = result.get("sidecar_path") or "the adjacent .mjksig sidecar"
            byte_count = result.get("bytes_processed")
            size_text = "{} bytes were signed.".format(byte_count) if isinstance(byte_count, int) else (
                "The saved document bytes were signed."
            )
            open_information(
                self._context,
                self._frame,
                "Detached signature created",
                "{}\n\n{}\nThe original Writer document was not modified.".format(sidecar, size_text),
            )
        except DocumentActionError as error:
            open_information(self._context, self._frame, "Could not sign document", error.message)
        except BridgeError as error:
            open_information(self._context, self._frame, "Could not sign document", error.message)

    def addStatusListener(self, listener, url):
        return None

    def removeStatusListener(self, listener, url):
        return None

    def getImplementationName(self):
        return IMPLEMENTATION_NAME

    def supportsService(self, service_name):
        return service_name in SERVICE_NAMES

    def getSupportedServiceNames(self):
        return SERVICE_NAMES


g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(MajikSignatureProtocolHandler, IMPLEMENTATION_NAME, SERVICE_NAMES)

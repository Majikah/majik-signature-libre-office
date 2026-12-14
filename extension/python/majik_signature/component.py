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
            open_home(self._context, self._frame)
        elif command == "ManageKeys":
            open_information(self._context, self._frame, "Key management",
                "The Rust key-lifecycle bridge is available. Account-management screens will "
                "be connected in the next implementation step. This shell does not change keys.")
        elif command in ("SignDocument", "VerifyDocument"):
            action = "Signing" if command == "SignDocument" else "Verification"
            open_information(self._context, self._frame, action + " not available yet",
                "The LibreOffice document workflow is not connected yet. This menu entry is "
                "reserved for the upcoming signing and verification implementation.")
        elif command == "About":
            open_information(self._context, self._frame, "About Majik Signature",
                "Majik Signature for LibreOffice\n\nLocal-first document signing and verification, "
                "powered by Majikah's Rust SDKs.\n\nPre-alpha · Apache-2.0")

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

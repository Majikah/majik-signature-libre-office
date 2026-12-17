"""UNO protocol-handler entry point for the Majik Signature menu."""

import os
import sys

import unohelper
from com.sun.star.frame import XDispatch, XDispatchProvider
from com.sun.star.lang import XInitialization, XServiceInfo

_PYTHON_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PYTHON_ROOT not in sys.path:
    sys.path.insert(0, _PYTHON_ROOT)

from majik_signature.ui import (
    about_message,
    open_error,
    open_home,
    open_information,
    open_information_action,
    confirm_save_before_signing,
    choose_signed_output_conflict,
    choose_sealed_output_conflict,
)
from majik_signature.ui_thread import post_to_main_thread
from majik_signature.startup_ui import start_startup_overlay
from majik_signature.uno_helpers import (
    frame_from_initialization_arguments,
    log_diagnostic,
    log_exception,
    open_diagnostic_log_directory,
    open_directory,
    open_file,
    stable_error_code,
)
from majik_signature.bridge_client import BridgeError, get_bridge_client
from majik_signature.account_ui import (
    open_account_manager,
    unlock_account_for_signing,
)
from majik_signature.trusted_signer_ui import open_trusted_signer_manager
from majik_signature.verify_ui import open_verify_panel
from majik_signature.document_actions import (
    DocumentActionError,
    can_sign_active_writer_document,
    can_verify_active_writer_document,
    can_seal_active_writer_document,
    ensure_local_document_saved_for_signing,
    choose_output_directory,
    choose_signature_sidecar,
    sealed_sidecar_output_path,
    sign_active_writer_document,
    seal_detached_writer_sidecar,
    verify_active_writer_document,
)
from majik_signature.sign_ui import open_sign_wizard
from majik_signature.result_ui import (
    open_sealing_result,
    open_signing_result,
    open_verification_result,
)


def _log_dispatch_failure(command, error):
    """Write an unexpected dispatch failure without risking the host process."""
    log_exception("dispatch.failure command={!r}".format(command), error)


def _verification_signer_status_rows(inspection, verification, accounts, contacts):
    """Merge envelope pending/signed state with cryptographic verification results."""
    signatures = {
        str(item.get("signer_id") or ""): item
        for item in (verification.get("signatures") or [])
        if isinstance(item, dict)
    }
    names = {}
    for item in accounts or []:
        fingerprint = str(item.get("fingerprint") or "")
        if fingerprint:
            names[fingerprint] = str(item.get("label") or "Local Majik Key")
    for item in contacts or []:
        fingerprint = str(item.get("fingerprint") or "")
        if fingerprint:
            names[fingerprint] = str(item.get("label") or "Trusted contact")

    def source_label(value):
        value = str(value or "").casefold()
        if value in ("majikah_tsa", "tsa", "rfc3161"):
            return "Majikah TSA"
        if value in ("local_system_clock", "local_clock", ""):
            return "Local clock (UTC; not TSA)"
        return value.replace("_", " ").title()

    rows = []
    inspection = inspection or {}
    for item in inspection.get("signed_signers") or []:
        signer_id = str(item.get("signer_id") or "unknown")
        result = signatures.get(signer_id) or {}
        valid = result.get("valid")
        state = "VALID" if valid is True else ("INVALID" if valid is False else "SIGNED")
        rows.append({
            "signer_id": signer_id,
            "label": names.get(signer_id, signer_id[:24]),
            "status": state,
            "signed_at": result.get("timestamp") or item.get("signed_at") or "—",
            "timestamp_source": source_label(
                result.get("timestamp_source") or item.get("timestamp_source")
            ),
        })
    for item in inspection.get("pending_signers") or []:
        signer_id = str(item.get("signer_id") or "unknown")
        rows.append({
            "signer_id": signer_id,
            "label": names.get(signer_id, signer_id[:24]),
            "status": "PENDING",
            "signed_at": "—",
            "timestamp_source": "—",
        })

    if not rows:
        for signer_id, result in signatures.items():
            rows.append({
                "signer_id": signer_id,
                "label": names.get(signer_id, signer_id[:24]),
                "status": "VALID" if result.get("valid") is True else "INVALID",
                "signed_at": result.get("timestamp") or "—",
                "timestamp_source": source_label(result.get("timestamp_source")),
            })
    return rows


PROTOCOL = "org.majikah.majiksignature:"
IMPLEMENTATION_NAME = "org.majikah.majiksignature.ProtocolHandler"
SERVICE_NAMES = ("com.sun.star.frame.ProtocolHandler",)


class MajikSignatureProtocolHandler(unohelper.Base, XDispatchProvider, XDispatch, XInitialization, XServiceInfo):
    """Dispatches extension menu URLs to native LibreOffice dialogs."""

    def __init__(self, context):
        self._context = context
        self._frame = None
        self._startup_in_progress = False
        self._startup_command = None
        self._status_listeners = {}

    def initialize(self, arguments):
        # ProtocolHandler.XInitialization supplies the XFrame directly as
        # arguments[0]. Some wrappers provide a named PropertyValue instead.
        self._frame = frame_from_initialization_arguments(arguments)
        log_diagnostic("handler.initialize frame_available={}".format(self._frame is not None))

    def queryDispatch(self, url, target, flags):
        return self if getattr(url, "Protocol", "") == PROTOCOL else None

    def queryDispatches(self, requests):
        return tuple(self.queryDispatch(r.FeatureURL, r.Target, r.SearchFlags) for r in requests)

    def dispatch(self, url, arguments):
        """Queue menu work onto LibreOffice's VCL/UI event loop."""
        command = (getattr(url, "Path", "") or "").strip("/")
        if not command:
            command = (getattr(url, "Name", "") or "Home").strip("/")
        log_diagnostic("dispatch.enter command={}".format(command))
        try:
            post_to_main_thread(
                self._context,
                lambda: self._dispatch_safely(command),
            )
            log_diagnostic("dispatch.queued command={}".format(command))
        except Exception as error:
            log_diagnostic("dispatch.queue_failed command={}".format(command))
            _log_dispatch_failure(command, error)
            # The callback bridge itself is unavailable, so a modal UNO dialog is
            # not safe to create on this dispatch thread. Reveal the log directory.
            try:
                open_diagnostic_log_directory()
            except Exception as folder_error:
                log_exception("diagnostic_folder.queue_failure_open_failed", folder_error)

    def _dispatch_safely(self, command):
        """Initialize the local bridge asynchronously before opening bridge-backed panels."""
        log_diagnostic("callback.enter command={}".format(command))
        try:
            bridge_commands = {
                "Home", "Open", "ManageKeys", "ManageTrust",
                "SignDocument", "VerifyDocument", "SealDocument",
            }
            if command in bridge_commands:
                client = get_bridge_client(self._context)
                if not client.is_ready:
                    if self._startup_in_progress:
                        log_diagnostic("startup_splash.already_in_progress command={}".format(command))
                        return
                    self._startup_in_progress = True
                    self._startup_command = command
                    log_diagnostic("startup_splash.required command={}".format(command))
                    try:
                        start_startup_overlay(
                            self._context,
                            self._frame,
                            lambda: client.request("account_list"),
                            self._on_startup_completed,
                        )
                    except Exception:
                        self._startup_in_progress = False
                        self._startup_command = None
                        raise
                    return
            self._dispatch_command(command)
            self._notify_all_menu_statuses()
            log_diagnostic("callback.complete command={}".format(command))
        except BridgeError as error:
            log_diagnostic("callback.bridge_failed command={}".format(command))
            self._show_bridge_error("Local key service unavailable", error, command)
        except Exception as error:
            log_diagnostic("callback.failed command={}".format(command))
            self._show_unexpected_error(command, error)

    def _on_startup_completed(self, result, error):
        """Resume the pending menu command after the splash has been disposed."""
        command = self._startup_command or "Home"
        self._startup_in_progress = False
        self._startup_command = None
        if error is not None:
            log_diagnostic("startup_splash.failed command={}".format(command))
            if isinstance(error, BridgeError):
                self._show_bridge_error("Local key service unavailable", error, command)
            else:
                self._show_unexpected_error(command, error)
            return
        log_diagnostic("startup_splash.complete command={}".format(command))
        self._dispatch_safely(command)

    def _show_bridge_error(self, title, error, command):
        """Present a structured local-bridge failure with its stable support code."""
        code = stable_error_code("bridge", getattr(error, "code", None))
        log_exception("error code={} operation={}".format(code, command), error)
        open_error(
            self._context,
            self._frame,
            title,
            code,
            error.message,
            "Subsystem: local Rust bridge\n"
            "Operation: {}\n"
            "Bridge response code: {}\n"
            "The extension communicates with the bundled helper through a local "
            "request/response JSONL pipe.".format(command, error.code),
        )

    def _show_document_error(self, title, error, command):
        """Present a Writer adapter validation or document I/O failure."""
        code = stable_error_code("document", getattr(error, "code", None))
        log_exception("error code={} operation={}".format(code, command), error)
        open_error(
            self._context,
            self._frame,
            title,
            code,
            error.message,
            "Subsystem: LibreOffice document adapter\n"
            "Operation: {}\n"
            "Validation code: {}\n"
            "The adapter checks the active LibreOffice document, its save state, and its "
            "local filesystem path before or during the bridge operation.".format(
                command, error.code
            ),
        )

    def _show_unexpected_error(self, command, error):
        """Report an unhandled extension error and reveal the local diagnostics folder."""
        code = stable_error_code("ui")
        log_exception("error code={} operation={!r}".format(code, command), error)
        technical = (
            "Subsystem: LibreOffice Python/UNO integration\n"
            "Operation: {}\n"
            "Exception type: {}\n"
            "The full traceback and recent UI lifecycle checkpoints are recorded in "
            "the diagnostic log.".format(command, type(error).__name__)
        )
        try:
            open_error(
                self._context,
                self._frame,
                "Majik Signature encountered an unexpected error",
                code,
                "Majik Signature couldn't complete this action. No successful result "
                "should be assumed. Close this message to open the diagnostic folder, "
                "then share the log when reporting the problem.",
                technical,
                auto_open_log_folder=True,
            )
        except Exception as report_error:
            # The UI error dialog itself may be affected by a UNO/VCL failure. Do not
            # recurse; write that secondary failure and try opening the folder directly.
            log_exception("error_dialog.failed while reporting {}".format(code), report_error)
            try:
                open_diagnostic_log_directory()
            except Exception as folder_error:
                log_exception("diagnostic_folder.fallback_open_failed", folder_error)

    def _dispatch_command(self, command):
        """Execute a command after it has been marshalled onto the UI thread."""
        log_diagnostic("command.begin command={}".format(command))
        if command == "DiagnosticProbe":
            # Exercise the real UNO dispatch and AsyncCallback bridge in CI
            # without creating a modal dialog in the headless integration job.
            log_diagnostic("command.diagnostic_probe.executed")
            return
        if command in ("Home", "Open"):
            status = (
                "LOCAL KEY SERVICE  ·  NOT CONNECTED\n"
                "Install the platform-matched extension package to enable local signing."
            )
            accounts = []
            selected = None
            client = None
            can_verify_document = False
            can_manage_trust = False
            can_sign_document = False
            can_seal_document = False
            try:
                client = get_bridge_client(self._context)
                listing = client.request("account_list")
                accounts = listing.get("accounts") or []
                selected = listing.get("selected_fingerprint")
                can_verify_document = can_verify_active_writer_document(self._frame)
                can_manage_trust = True
                can_seal_document = bool(accounts)

                active = next(
                    (item for item in accounts if item.get("fingerprint") == selected),
                    None,
                )
                if accounts and active is None:
                    # The bridge starts with no active selection after a fresh process.
                    # Default to the first local account without unlocking it.
                    active = accounts[0]
                    selected = active.get("fingerprint")
                    if selected:
                        client.request("account_select", fingerprint=selected)
                        log_diagnostic(
                            "home.account.default_selected fingerprint={!r} locked={}".format(
                                selected, bool(active.get("locked"))
                            )
                        )

                if not accounts:
                    status = (
                        "NO SIGNING ACCOUNT  ·  CREATE OR IMPORT\n"
                        "The local key service is ready. Add a Majik Key to begin signing."
                    )
                elif active and active.get("locked"):
                    status = (
                        "SELECTED KEY  ·  LOCKED\n"
                        "Choose Sign to unlock this key when you need it."
                    )
                elif active and active.get("can_sign_with_default_hybrid_profile"):
                    status = (
                        "SELECTED KEY  ·  READY TO SIGN\n"
                        "Your private signing keys are available on this device."
                    )
                elif active:
                    missing = ", ".join(active.get("missing_hybrid_signing_keys") or [])
                    status = (
                        "SELECTED KEY  ·  SETUP NEEDED\n"
                        "Required signing keys: {}"
                    ).format(missing or "not available")
                # Keep Sign available for any selected account. The sign action performs
                # a fresh readiness check and prompts for unlock only when required.
                can_sign_document = bool(accounts)
            except BridgeError as error:
                status = "LOCAL KEY SERVICE  ·  UNAVAILABLE\n{}".format(error.message)
                bridge_error = error
            else:
                bridge_error = None

            def select_home_account(fingerprint):
                if client is None:
                    raise BridgeError(
                        "bridge_not_available",
                        "The local key service is not connected.",
                    )
                return client.request("account_select", fingerprint=fingerprint)

            open_home(
                self._context,
                self._frame,
                status_text=status,
                manage_keys_callback=self._dashboard_child(self._open_account_manager),
                sign_document_callback=(
                    self._dashboard_child(self._sign_active_document)
                    if can_sign_document else None
                ),
                verify_document_callback=(
                    self._dashboard_child(self._verify_active_document)
                    if can_verify_document else None
                ),
                seal_document_callback=(
                    self._dashboard_child(self._seal_signature)
                    if can_seal_document else None
                ),
                manage_trust_callback=(
                    self._dashboard_child(self._manage_trusted_signers)
                    if can_manage_trust else None
                ),
                about_callback=self._dashboard_child(lambda: open_information(
                    self._context, self._frame, "About Majik Signature", about_message()
                )),
                accounts=accounts,
                selected_fingerprint=selected,
                account_select_callback=select_home_account if client is not None else None,
            )
            if bridge_error is not None:
                self._show_bridge_error("Local key service unavailable", bridge_error, command)
        elif command == "ManageKeys":
            self._open_account_manager()
        elif command == "ManageTrust":
            self._manage_trusted_signers()
        elif command == "SignDocument":
            self._sign_active_document()
        elif command == "VerifyDocument":
            self._verify_active_document()
        elif command == "SealDocument":
            self._seal_signature()
        elif command == "About":
            open_information(
                self._context, self._frame, "About Majik Signature", about_message()
            )
        else:
            raise ValueError("Unsupported Majik Signature menu command: {}".format(command))

    def _dashboard_child(self, callback):
        """Run a dashboard child action, then restore the command center after it closes."""
        def run(*args, **kwargs):
            try:
                callback(*args, **kwargs)
            finally:
                # Queue the next dashboard only after the current dialog's listener
                # has returned and its owning modal has completed endExecute().
                post_to_main_thread(
                    self._context,
                    lambda: self._dispatch_command("Home"),
                )
        return run

    def _open_account_manager(self, selected_fingerprint=None):
        try:
            client = get_bridge_client(self._context)
            if selected_fingerprint:
                client.request("account_select", fingerprint=selected_fingerprint)
            open_account_manager(self._context, self._frame, client)
        except BridgeError as error:
            self._show_bridge_error("Rust bridge unavailable", error, "ManageKeys")

    def _manage_trusted_signers(self):
        """Open the explicit public-only trusted-signer manager."""
        try:
            client = get_bridge_client(self._context)
            open_trusted_signer_manager(self._context, self._frame, client)
        except BridgeError as error:
            self._show_bridge_error("Trusted signers unavailable", error, "ManageTrust")

    def _save_as_active_document(self):
        """Invoke LibreOffice's native Save As flow for a new active document."""
        import uno

        if self._frame is None:
            raise DocumentActionError(
                "save_dialog_unavailable",
                "LibreOffice could not open its Save As dialog for this document.",
            )
        transformer = self._context.ServiceManager.createInstanceWithContext(
            "com.sun.star.util.URLTransformer", self._context
        )
        command = uno.createUnoStruct("com.sun.star.util.URL")
        command.Complete = ".uno:SaveAs"
        _, command = transformer.parseStrict(command)
        dispatch = self._frame.queryDispatch(command, "_self", 0)
        if dispatch is None:
            raise DocumentActionError(
                "save_dialog_unavailable",
                "LibreOffice could not open its Save As dialog for this document.",
            )
        dispatch.dispatch(command, tuple())

    def _sign_active_document(self, selected_fingerprint=None):
        """Save a new document with explicit consent, then run the four-stage signing wizard."""
        try:
            client = get_bridge_client(self._context)
            listing = client.request("account_list")
            fingerprint = selected_fingerprint or listing.get("selected_fingerprint")
            account = next(
                (
                    item for item in (listing.get("accounts") or [])
                    if item.get("fingerprint") == fingerprint
                ),
                None,
            )
            if not fingerprint or account is None:
                open_information(
                    self._context,
                    self._frame,
                    "Select a Majik Key",
                    "Create or import a Majik Key, then select it in the home panel before signing.",
                )
                return

            client.request("account_select", fingerprint=fingerprint)
            readiness = client.request(
                "account_readiness", fingerprint=fingerprint
            ).get("account", {})
            if readiness.get("locked"):
                unlocked = unlock_account_for_signing(
                    self._context,
                    self._frame,
                    client,
                    fingerprint,
                    account.get("label"),
                )
                if not unlocked:
                    return
                readiness = client.request(
                    "account_readiness", fingerprint=fingerprint
                ).get("account", {})

            if not readiness.get("can_sign_with_default_hybrid_profile"):
                missing = ", ".join(
                    readiness.get("missing_hybrid_signing_keys") or []
                )
                open_information(
                    self._context,
                    self._frame,
                    "Majik Key not ready",
                    "The selected key does not yet have all the required hybrid signing keys. "
                    "Open Manage Keys to review the account.\n\n{}"
                    .format(missing or "Required key material is unavailable."),
                )
                return

            def confirm_save(document):
                try:
                    title = document.getTitle() or "Untitled document"
                except Exception:
                    title = "Untitled document"
                return confirm_save_before_signing(
                    self._context, self._frame, title
                )

            if not ensure_local_document_saved_for_signing(
                self._frame, confirm_save, self._save_as_active_document
            ):
                log_diagnostic("sign.pre_wizard_save.cancelled_or_not_saved")
                return

            try:
                document = self._frame.getController().getModel()
                title = document.getTitle() or "Active local document"
                document_url = document.getURL() or ""
            except Exception:
                title = "Active local document"
                document_url = ""

            document_path = ""
            document_size = None
            try:
                import uno
                document_path = uno.fileUrlToSystemPath(document_url)
                document_size = os.path.getsize(document_path)
            except Exception:
                document_path = document_url

            sidecar_path = document_path + ".mjksig" if document_path else ""
            has_sidecar = bool(sidecar_path and os.path.isfile(sidecar_path))
            envelope_inspection = None
            if has_sidecar:
                try:
                    envelope_inspection = client.request(
                        "inspect_document_detached",
                        sidecar_path=sidecar_path,
                    )
                except BridgeError as inspection_error:
                    log_diagnostic(
                        "sign.wizard.envelope_inspection_failed code={}".format(
                            getattr(inspection_error, "code", "unknown")
                        )
                    )
            can_seal_existing = bool(
                envelope_inspection
                and envelope_inspection.get("can_be_sealed") is True
                and envelope_inspection.get("issuer_signer_id") == fingerprint
            )
            can_continue_existing = bool(
                envelope_inspection
                and envelope_inspection.get("is_sealed") is not True
                and int(envelope_inspection.get("pending_signer_count") or 0) > 0
            )
            document_summary = {
                "title": title,
                "path": document_path,
                "size": document_size,
                "sidecar_path": sidecar_path,
                "has_sidecar": has_sidecar,
                "envelope_inspection": envelope_inspection,
                "can_seal_existing": can_seal_existing,
                "can_continue_existing": can_continue_existing,
            }

            while True:
                contact_result = client.request("contact_list")
                contacts = contact_result.get("contacts") or []
                def search_contact_public_keys(query):
                    response = client.request("contact_search", query=query)
                    return response.get("contact_ids") or []

                def load_existing_signature():
                    selected_sidecar = choose_signature_sidecar(
                        self._context, document_path or None
                    )
                    if not selected_sidecar:
                        return None
                    inspection = client.request(
                        "inspect_document_detached",
                        sidecar_path=selected_sidecar,
                    )
                    pending_count = int(inspection.get("pending_signer_count") or 0)
                    is_sealed = inspection.get("is_sealed") is True
                    can_continue = not is_sealed and pending_count > 0
                    can_seal = bool(
                        inspection.get("can_be_sealed") is True
                        and inspection.get("issuer_signer_id") == fingerprint
                    )
                    return {
                        "sidecar_path": selected_sidecar,
                        "envelope_inspection": inspection,
                        "can_continue_existing": can_continue,
                        "can_seal_existing": can_seal,
                    }

                selection = open_sign_wizard(
                    self._context,
                    self._frame,
                    document_summary,
                    account,
                    contacts,
                    contact_search_callback=search_contact_public_keys,
                    load_sidecar_callback=load_existing_signature,
                )
                action = selection.get("action")
                if action in ("cancel", None):
                    return
                if action == "manage_contacts":
                    self._manage_trusted_signers()
                    continue
                if action == "seal_existing":
                    try:
                        sealed = self._seal_sidecar_with_conflict(
                            client,
                            document_summary.get("sidecar_path") or sidecar_path,
                            fingerprint,
                        )
                    except DocumentActionError as error:
                        self._show_document_error("Cannot seal signature", error, "SealDocument")
                        return
                    if sealed:
                        open_sealing_result(self._context, self._frame, sealed)
                    return
                if action != "sign":
                    return
                break

            expected_contact_ids = selection.get("expected_contact_ids") or []
            valid_until = selection.get("valid_until")
            existing_sidecar_path = selection.get("existing_sidecar_path")

            try:
                result = sign_active_writer_document(
                    self._frame,
                    client,
                    expected_contact_ids=expected_contact_ids,
                    valid_until=valid_until,
                    existing_sidecar_path=existing_sidecar_path,
                )
            except DocumentActionError as error:
                if error.code != "signed_output_exists":
                    raise
                details = error.details
                existing_output = details.get("signed_output_path")
                existing_sidecar = details.get("sidecar_path")
                if not existing_output or not existing_sidecar:
                    raise
                choice = choose_signed_output_conflict(
                    self._context,
                    self._frame,
                    existing_output,
                    existing_sidecar,
                    bool(details.get("sidecar_exists")),
                )
                if choice == "replace":
                    result = sign_active_writer_document(
                        self._frame,
                        client,
                        existing_output_path=existing_output,
                        overwrite_sidecar=True,
                        expected_contact_ids=expected_contact_ids,
                        valid_until=valid_until,
                        existing_sidecar_path=existing_sidecar_path,
                    )
                elif choice == "folder":
                    output_directory = choose_output_directory(
                        self._context,
                        os.path.dirname(existing_output),
                    )
                    if not output_directory:
                        return
                    result = sign_active_writer_document(
                        self._frame,
                        client,
                        output_directory=output_directory,
                        expected_contact_ids=expected_contact_ids,
                        valid_until=valid_until,
                    )
                else:
                    log_diagnostic("sign.output_conflict.cancelled")
                    return

            current_contacts = client.request("contact_list").get("contacts") or []
            result["expected_contact_ids"] = expected_contact_ids
            action = open_signing_result(
                self._context,
                self._frame,
                result,
                account,
                current_contacts,
            )
            if action == "action":
                try:
                    sealed = self._seal_sidecar_with_conflict(
                        client, result.get("sidecar_path") or "", fingerprint
                    )
                except DocumentActionError as error:
                    self._show_document_error("Cannot seal signature", error, "SealDocument")
                    return
                if sealed:
                    open_sealing_result(self._context, self._frame, sealed)
        except DocumentActionError as error:
            self._show_document_error("Could not sign document", error, "SignDocument")
        except BridgeError as error:
            if locals().get("existing_sidecar_path") and error.code in (
                "expected_signer_not_authorized",
                "document_content_mismatch",
                "signature_already_sealed",
                "expected_signers_already_set",
                "expected_signer_mismatch",
            ):
                messages = {
                    "expected_signer_not_authorized": (
                        "This Majik Key is not an outstanding expected signer for the selected envelope, "
                        "or it has already signed. Use the issuer's signer list or choose the correct key."
                    ),
                    "document_content_mismatch": (
                        "This document's saved bytes do not match the content committed by the issuer. "
                        "Open the exact document file that was originally signed."
                    ),
                    "signature_already_sealed": "This envelope has already been sealed and cannot accept more signatures.",
                    "expected_signers_already_set": "The issuer's expected-signer allowlist is fixed. It cannot be changed while appending a signature.",
                    "expected_signer_mismatch": "The selected Majik Key does not contain the signing keys required by this envelope.",
                }
                open_information(
                    self._context,
                    self._frame,
                    "Cannot add signature",
                    messages.get(error.code, error.message),
                )
            else:
                self._show_bridge_error("Could not sign document", error, "SignDocument")

    def _seal_sidecar_with_conflict(self, client, sidecar_path, fingerprint):
        """Seal once, prompting only when the generated Sealed_ output already exists."""
        output_directory = None
        overwrite_output = False
        while True:
            try:
                return seal_detached_writer_sidecar(
                    client,
                    sidecar_path,
                    fingerprint,
                    output_directory=output_directory,
                    overwrite_output=overwrite_output,
                )
            except DocumentActionError as error:
                if error.code != "sidecar_exists":
                    raise
                output_path = sealed_sidecar_output_path(sidecar_path, output_directory)
                choice = choose_sealed_output_conflict(
                    self._context, self._frame, output_path
                )
                if choice == "replace":
                    overwrite_output = True
                    continue
                if choice == "folder":
                    output_directory = choose_output_directory(
                        self._context, os.path.dirname(output_path)
                    )
                    if not output_directory:
                        return None
                    overwrite_output = False
                    continue
                return None

    def _seal_signature(self, selected_fingerprint=None):
        """Seal the adjacent or explicitly selected .mjksig using the original issuer account."""
        try:
            client = get_bridge_client(self._context)
            listing = client.request("account_list")
            fingerprint = selected_fingerprint or listing.get("selected_fingerprint")
            if not fingerprint:
                open_information(
                    self._context,
                    self._frame,
                    "Select the issuer account",
                    "Choose the Majik Key account that originally created this signature before sealing.",
                )
                return
            client.request("account_select", fingerprint=fingerprint)

            current_path = None
            try:
                document = self._frame.getController().getModel() if self._frame else None
                if document is not None and document.hasLocation():
                    document_url = document.getURL() or ""
                    if document_url.startswith("file:"):
                        import uno
                        current_path = uno.fileUrlToSystemPath(document_url)
            except Exception:
                log_diagnostic("seal.active_document_path_unavailable")
            sidecar_path = (
                current_path + ".mjksig"
                if current_path and os.path.isfile(current_path + ".mjksig")
                else None
            )
            if sidecar_path is None:
                sidecar_path = choose_signature_sidecar(self._context, current_path)
            if not sidecar_path:
                return

            sealed = self._seal_sidecar_with_conflict(client, sidecar_path, fingerprint)
            if sealed:
                open_sealing_result(self._context, self._frame, sealed)
        except DocumentActionError as error:
            self._show_document_error("Cannot seal signature", error, "SealDocument")
        except BridgeError as error:
            self._show_bridge_error("Cannot seal signature", error, "SealDocument")

    def _verify_active_document(self):
        """Choose one explicit verification identity, then verify the saved LibreOffice document."""
        try:
            client = get_bridge_client(self._context)

            # Management actions close the verify panel first. Reopen it with refreshed
            # account/contact state so the user can select the newly added identity.
            while True:
                account_result = client.request("account_list")
                contact_result = client.request("contact_list")
                accounts = account_result.get("accounts") or []
                contacts = contact_result.get("contacts") or []
                selection = open_verify_panel(
                    self._context,
                    self._frame,
                    accounts,
                    contacts,
                    account_result.get("selected_fingerprint"),
                )
                action = selection.get("action")
                if action in ("cancel", None):
                    return
                if action == "manage_keys":
                    self._open_account_manager()
                    continue
                if action == "manage_contacts":
                    self._manage_trusted_signers()
                    continue
                if action != "verify":
                    return

                verification_mode = selection.get("mode") or "tofu"
                account_fingerprint = selection.get("account_fingerprint")
                contact_id = selection.get("contact_id")
                result = verify_active_writer_document(
                    self._frame,
                    client,
                    self._context,
                    verification_mode=verification_mode,
                    account_fingerprint=account_fingerprint,
                    contact_id=contact_id,
                )
                sidecar_path = result.get("sidecar_path")
                inspection = None
                if sidecar_path:
                    try:
                        inspection = client.request(
                            "inspect_document_detached",
                            sidecar_path=sidecar_path,
                        )
                    except BridgeError as inspection_error:
                        log_diagnostic(
                            "verify.signer_inspection_failed code={}".format(
                                getattr(inspection_error, "code", "unknown")
                            )
                        )
                result["signer_status_rows"] = _verification_signer_status_rows(
                    inspection, result, accounts, contacts
                )
                break

            status = result.get("trust_status")
            integrity_valid = result.get("integrity_valid") is True
            identity_trusted = result.get("identity_trusted") is True

            if not integrity_valid:
                title = "Signature integrity check failed"
                lead = "The document or detached signature evidence did not pass verification. Do not treat it as verified."
            elif verification_mode == "tofu":
                title = "Integrity verified · TOFU"
                lead = (
                    "The cryptographic checks passed using the public keys embedded in the signature envelope. "
                    "TOFU does not independently establish signer identity."
                )
            elif identity_trusted:
                title = "Signature verified against selected identity"
                lead = "The cryptographic checks passed and every signer matched the selected local account or trusted contact."
            elif status == "partially_trusted":
                title = "Integrity verified · partial identity match"
                lead = (
                    "The cryptographic checks passed, but not every signer matched the single account or contact "
                    "selected for this verification."
                )
            else:
                title = "Integrity verified · selected identity not matched"
                lead = (
                    "The cryptographic checks passed using public keys carried by the signature. "
                    "The selected account or contact did not independently establish every signer identity."
                )

            identity_line = ""
            if verification_mode == "account":
                selected = next(
                    (item for item in accounts if item.get("fingerprint") == account_fingerprint),
                    None,
                )
                if selected:
                    identity_line = "Verification account: {} · {}".format(
                        selected.get("label") or "Majik Key",
                        account_fingerprint,
                    )
            elif verification_mode == "contact":
                selected = next(
                    (item for item in contacts if item.get("id") == contact_id),
                    None,
                )
                if selected:
                    identity_line = "Trusted signer contact: {} · {}".format(
                        selected.get("label") or "Trusted signer",
                        selected.get("fingerprint") or "unknown",
                    )
            else:
                identity_line = "Verification mode: embedded envelope keys (TOFU)"

            signer_lines = []
            for signer in result.get("signatures") or []:
                fingerprint = str(signer.get("signer_id") or "unknown")
                key_source = str(signer.get("key_source") or "unknown").upper()
                state = "VALID" if signer.get("valid") is True else "INVALID"
                signer_lines.append("{}  ·  {}  ·  {}".format(fingerprint[:18], key_source, state))

            sidecar = result.get("sidecar_path") or "Adjacent .mjksig sidecar"
            byte_count = result.get("bytes_checked")
            byte_text = "{} document bytes checked.".format(byte_count) if isinstance(byte_count, int) else ""
            history_text = ""
            revision_count = result.get("revision_count", 1)
            if isinstance(revision_count, int) and revision_count > 1:
                verified_count = result.get("historically_verified_revision_count", 0)
                historical_count = result.get("historical_revision_count", revision_count - 1)
                history_status = result.get("history_verification_status")
                if history_status == "archive_verified":
                    history_text = "Historical revisions: all {} prior revision(s) were verified from retained files.".format(historical_count)
                elif history_status == "partially_archive_verified":
                    history_text = "Historical revisions: {}/{} prior revision(s) were verified from retained files.".format(verified_count, historical_count)
                else:
                    history_text = "Historical revisions: signed commitments and chain integrity were checked, but the original prior file bytes were not fully verified."
            result["verification_mode"] = verification_mode
            result["identity_line"] = identity_line
            result["history_summary"] = history_text
            result["recovery_used"] = result.get("sidecar_recovery_used") is True
            open_verification_result(
                self._context,
                self._frame,
                title,
                lead,
                identity_line,
                result,
            )
        except DocumentActionError as error:
            self._show_document_error("Could not verify document", error, "VerifyDocument")
        except BridgeError as error:
            self._show_bridge_error("Could not verify document", error, "VerifyDocument")

    @staticmethod
    def _command_for_url(url):
        """Extract a protocol-handler command from a UNO URL."""
        command = (getattr(url, "Path", "") or "").strip("/")
        if not command:
            command = (getattr(url, "Name", "") or "").strip("/")
        return command

    def _menu_command_enabled(self, command):
        """Compute context-sensitive enabled state for File > Digital Signatures actions."""
        if command in ("Home", "Open", "ManageKeys", "About"):
            return True
        if command == "SignDocument":
            # A new unsaved document is eligible: the command performs an explicit
            # Save As confirmation before the signing wizard is displayed.
            return can_sign_active_writer_document(self._frame)
        if command == "VerifyDocument":
            return can_verify_active_writer_document(self._frame)
        if command == "SealDocument":
            try:
                client = get_bridge_client(self._context)
                return can_seal_active_writer_document(self._frame, client)
            except Exception as error:
                log_exception("menu.seal_eligibility_unavailable", error)
                return False
        return False

    def _notify_menu_status(self, listener, url, command):
        """Push one XDispatch status event to LibreOffice's menu controller."""
        try:
            import uno

            event = uno.createUnoStruct("com.sun.star.frame.FeatureStateEvent")
            event.Source = self
            event.FeatureURL = url
            event.IsEnabled = bool(self._menu_command_enabled(command))
            event.Requery = False
            listener.statusChanged(event)
        except Exception as error:
            log_exception(
                "menu.status_update_failed command={!r}".format(command), error
            )

    def _notify_all_menu_statuses(self):
        """Refresh currently subscribed menu items after a bridge/document action."""
        for command, registrations in list(self._status_listeners.items()):
            for listener, url in list(registrations):
                self._notify_menu_status(listener, url, command)

    def addStatusListener(self, listener, url):
        command = self._command_for_url(url)
        registrations = self._status_listeners.setdefault(command, [])
        if not any(existing is listener for existing, _ in registrations):
            registrations.append((listener, url))
        self._notify_menu_status(listener, url, command)

    def removeStatusListener(self, listener, url):
        command = self._command_for_url(url)
        registrations = self._status_listeners.get(command, [])
        registrations[:] = [
            (existing, existing_url)
            for existing, existing_url in registrations
            if existing is not listener
        ]
        if not registrations:
            self._status_listeners.pop(command, None)

    def getImplementationName(self):
        return IMPLEMENTATION_NAME

    def supportsService(self, service_name):
        return service_name in SERVICE_NAMES

    def getSupportedServiceNames(self):
        return SERVICE_NAMES


g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(MajikSignatureProtocolHandler, IMPLEMENTATION_NAME, SERVICE_NAMES)

"""Validate and sign supported saved local LibreOffice documents."""

import os
import stat
from urllib.parse import urljoin, urlsplit

from .bridge_client import BridgeError
from .uno_helpers import window_peer_from_frame


SUPPORTED_DOCUMENT_SERVICES = (
    ("writer", "com.sun.star.text.TextDocument"),
    ("calc", "com.sun.star.sheet.SpreadsheetDocument"),
    ("impress", "com.sun.star.presentation.PresentationDocument"),
    ("draw", "com.sun.star.drawing.DrawingDocument"),
)
MAX_DOCUMENT_BYTES = 100 * 1024 * 1024 * 1024
MAX_SIGNATURE_SIDECAR_BYTES = 16 * 1024 * 1024


def supported_document_module(document):
    """Return the LibreOffice module for a supported, byte-signable local document."""
    if document is None:
        return None
    for module, service_name in SUPPORTED_DOCUMENT_SERVICES:
        try:
            if document.supportsService(service_name):
                return module
        except Exception:
            continue
    return None

def _active_document(frame):
    """Return the active frame's document model, or None if it cannot be resolved."""
    if frame is None:
        return None
    try:
        controller = frame.getController()
        return controller.getModel() if controller else None
    except Exception:
        return None


def can_sign_active_writer_document(frame):
    """Return whether the active document can enter signing, including a new unsaved file.

    A missing URL is intentionally not an exclusion here: signing presents an explicit
    Save As prompt before the wizard. Verification has stricter saved/unchanged rules.
    """
    document = _active_document(frame)
    if supported_document_module(document) is None:
        return False
    try:
        return not bool(document.isReadonly())
    except Exception:
        return False


def ensure_local_document_saved_for_signing(frame, confirm_save, save_as):
    """Ask before Save As for a new document and require a resulting local file URL.

    Existing local documents pass through without an extra prompt; the signing adapter
    persists their pending edits later, before it hashes the file. For an unsaved
    document, cancelling either the confirmation or Save As returns False.
    """
    document = _active_document(frame)
    if document is None:
        raise DocumentActionError(
            "no_active_document",
            "Open a Writer, Calc, Impress, or Draw document before signing.",
        )
    if supported_document_module(document) is None:
        raise DocumentActionError(
            "unsupported_document_module",
            "Detached signing supports Writer, Calc, Impress, and Draw documents.",
        )

    try:
        has_location = bool(document.hasLocation())
    except Exception:
        raise DocumentActionError(
            "document_state_unavailable",
            "LibreOffice could not determine whether this document has been saved.",
        )

    if not has_location:
        if not callable(confirm_save) or not confirm_save(document):
            return False
        if not callable(save_as):
            raise DocumentActionError(
                "save_dialog_unavailable",
                "LibreOffice could not open its Save As dialog for this document.",
            )
        save_as()
        try:
            has_location = bool(document.hasLocation())
        except Exception:
            has_location = False
        if not has_location:
            # The user cancelled Save As or LibreOffice did not commit a destination.
            return False

    try:
        document_url = str(document.getURL() or "")
    except Exception:
        document_url = ""
    parsed = urlsplit(document_url)
    if parsed.scheme.lower() != "file" or parsed.netloc.lower() not in ("", "localhost"):
        raise DocumentActionError(
            "local_file_required",
            "Save the document to a local file before opening the signing wizard.",
        )
    return True


def _validate_local_document_file(path):
    """Require a non-symlink local regular file within the bridge's size limit."""
    if not os.path.isabs(path):
        raise DocumentActionError(
            "invalid_document_path",
            "LibreOffice returned an invalid local document path.",
        )
    try:
        metadata = os.lstat(path)
    except OSError:
        raise DocumentActionError(
            "document_not_found",
            "The saved document could not be found at its local path.",
        )
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise DocumentActionError(
            "document_not_regular",
            "Only regular local document files can be signed or verified.",
        )
    if metadata.st_size > MAX_DOCUMENT_BYTES:
        raise DocumentActionError(
            "document_too_large",
            "The document exceeds the 100 GiB signing and verification limit.",
        )
    return metadata


def _validate_selected_signature_sidecar(path):
    """Validate an explicitly selected .mjksig sidecar without requiring adjacency."""
    if not isinstance(path, str) or not os.path.isabs(path):
        raise DocumentActionError(
            "invalid_signature_sidecar_path",
            "Choose an absolute local path to a .mjksig signature file.",
        )
    if not path.lower().endswith(".mjksig"):
        raise DocumentActionError(
            "signature_sidecar_extension_invalid",
            "The selected file must use the .mjksig extension.",
        )
    try:
        metadata = os.lstat(path)
    except OSError:
        raise DocumentActionError(
            "signature_sidecar_missing",
            "The selected .mjksig file could not be found.",
        )
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise DocumentActionError(
            "signature_sidecar_not_regular",
            "The selected .mjksig file must be a regular local file.",
        )
    if metadata.st_size <= 0 or metadata.st_size > MAX_SIGNATURE_SIDECAR_BYTES:
        raise DocumentActionError(
            "signature_sidecar_size_invalid",
            "The selected .mjksig file is empty or exceeds the 16 MiB limit.",
        )
    return metadata


class DocumentActionError(RuntimeError):
    """Safe user-facing failure raised by the LibreOffice document adapter."""

    def __init__(self, code, message, details=None):
        self.code = code
        self.message = message
        self.details = details or {}
        super().__init__(message)


def _same_file_identity(left, right):
    """Compare the stable filesystem identity reported for a path and open handle.

    Do not compare timestamps across lstat() and fstat() on Windows: those APIs
    can expose different timestamp precision/semantics for the same file.
    Timestamp and size stability are checked separately using fstat() on the
    same open handle before and after the copy.
    """
    return left.st_dev == right.st_dev and left.st_ino == right.st_ino


def _same_file_snapshot(left, right):
    """Compare content-relevant metadata from two fstat() calls on one handle."""
    return (
        _same_file_identity(left, right)
        and left.st_size == right.st_size
        and getattr(left, "st_mtime_ns", int(left.st_mtime * 1_000_000_000))
        == getattr(right, "st_mtime_ns", int(right.st_mtime * 1_000_000_000))
        and getattr(left, "st_ctime_ns", int(left.st_ctime * 1_000_000_000))
        == getattr(right, "st_ctime_ns", int(right.st_ctime * 1_000_000_000))
    )


def _remove_partial_copy_if_owned(destination_path, destination_identity):
    """Remove only the partial output file created by this copy attempt."""
    if destination_identity is None:
        return
    try:
        current = os.lstat(destination_path)
        if (
            stat.S_ISREG(current.st_mode)
            and current.st_dev == destination_identity.st_dev
            and current.st_ino == destination_identity.st_ino
        ):
            os.unlink(destination_path)
    except OSError:
        pass


def create_signed_output_copy(source_path, destination_directory=None):
    """Copy a saved LibreOffice document byte-for-byte to a new Signed_ path without overwriting.

    The copy is created with exclusive file creation, streamed in bounded chunks, flushed,
    and checked against the source file's identity and metadata before it is accepted.
    """
    directory = destination_directory or os.path.dirname(source_path)
    try:
        directory_metadata = os.lstat(directory)
    except OSError:
        raise DocumentActionError(
            "output_directory_unavailable",
            "The selected output folder could not be found or accessed.",
        )
    if stat.S_ISLNK(directory_metadata.st_mode) or not stat.S_ISDIR(directory_metadata.st_mode):
        raise DocumentActionError(
            "output_directory_invalid",
            "Choose a real local folder, not a symbolic link or special filesystem entry.",
        )
    destination_path = os.path.join(
        directory, "Signed_" + os.path.basename(source_path)
    )
    source_flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    source_flags |= getattr(os, "O_NOFOLLOW", 0)
    destination_flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_BINARY", 0)
    )
    destination_identity = None

    try:
        source_fd = os.open(source_path, source_flags)
        with os.fdopen(source_fd, "rb") as source:
            source_before = os.fstat(source.fileno())
            path_before = os.lstat(source_path)
            if (
                not stat.S_ISREG(source_before.st_mode)
                or stat.S_ISLNK(path_before.st_mode)
                or not stat.S_ISREG(path_before.st_mode)
                or not _same_file_identity(source_before, path_before)
                or source_before.st_size != path_before.st_size
            ):
                raise DocumentActionError(
                    "document_changed_before_copy",
                    "The saved Writer file changed before its signing copy could be created.",
                )
            if source_before.st_size > 100 * 1024 * 1024 * 1024:
                raise DocumentActionError(
                    "document_too_large",
                    "The document exceeds the 100 GiB signing limit.",
                )

            try:
                destination_fd = os.open(destination_path, destination_flags, 0o600)
            except FileExistsError:
                sidecar_path = destination_path + ".mjksig"
                raise DocumentActionError(
                    "signed_output_exists",
                    "A Signed_ copy already exists. Choose whether to replace only its detached .mjksig sidecar or create a new Signed_ copy in another folder.",
                    {
                        "signed_output_path": destination_path,
                        "sidecar_path": sidecar_path,
                        "sidecar_exists": os.path.lexists(sidecar_path),
                    },
                )

            try:
                with os.fdopen(destination_fd, "wb") as destination:
                    destination_identity = os.fstat(destination.fileno())
                    copied = 0
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        view = memoryview(chunk)
                        while view:
                            written = destination.write(view)
                            if written is None or written <= 0:
                                raise OSError("The signed output copy could not be fully written")
                            copied += written
                            view = view[written:]
                    destination.flush()
                    os.fsync(destination.fileno())

                source_after = os.fstat(source.fileno())
                path_after = os.lstat(source_path)
                destination_after = os.lstat(destination_path)
                if (
                    copied != source_before.st_size
                    or not _same_file_snapshot(source_before, source_after)
                    or not _same_file_identity(source_before, path_after)
                    or path_after.st_size != copied
                    or stat.S_ISLNK(destination_after.st_mode)
                    or not stat.S_ISREG(destination_after.st_mode)
                    or destination_after.st_dev != destination_identity.st_dev
                    or destination_after.st_ino != destination_identity.st_ino
                    or destination_after.st_size != copied
                ):
                    raise DocumentActionError(
                        "document_changed_during_copy",
                        "The source document changed while its Signed_ copy was being created. No signature was produced.",
                    )
                return destination_path, copied
            except Exception:
                _remove_partial_copy_if_owned(destination_path, destination_identity)
                raise
    except DocumentActionError:
        raise
    except OSError:
        _remove_partial_copy_if_owned(destination_path, destination_identity)
        raise DocumentActionError(
            "signed_output_copy_failed",
            "LibreOffice could not create the separate Signed_ document copy. Check the destination folder and file permissions, then try again.",
        )


def _validate_existing_signed_output(path):
    """Validate an existing Signed_ document before explicitly re-signing its sidecar."""
    if not isinstance(path, str) or not os.path.isabs(path):
        raise DocumentActionError(
            "signed_output_path_invalid",
            "The existing Signed_ document path is invalid.",
        )
    try:
        metadata = os.lstat(path)
    except OSError:
        raise DocumentActionError(
            "signed_output_not_found",
            "The existing Signed_ document could not be found. Choose another output folder and try again.",
        )
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise DocumentActionError(
            "signed_output_not_regular",
            "The existing Signed_ output is not a regular local file and cannot be signed.",
        )
    if metadata.st_size > 100 * 1024 * 1024 * 1024:
        raise DocumentActionError(
            "document_too_large",
            "The existing Signed_ document exceeds the 100 GiB signing limit.",
        )
    sidecar_path = path + ".mjksig"
    try:
        sidecar_metadata = os.lstat(sidecar_path)
    except FileNotFoundError:
        sidecar_metadata = None
    except OSError:
        raise DocumentActionError(
            "signature_sidecar_unavailable",
            "The existing .mjksig sidecar could not be inspected safely.",
        )
    if sidecar_metadata is not None and (
        stat.S_ISLNK(sidecar_metadata.st_mode)
        or not stat.S_ISREG(sidecar_metadata.st_mode)
    ):
        raise DocumentActionError(
            "signature_sidecar_not_regular",
            "The existing .mjksig path is not a regular file and cannot be replaced safely.",
        )
    return metadata


def choose_output_directory(context, initial_directory=None):
    """Open LibreOffice's folder picker and return a validated local output directory."""
    if context is None:
        return None
    import uno

    picker = context.ServiceManager.createInstanceWithContext(
        "com.sun.star.ui.dialogs.FolderPicker", context
    )
    try:
        picker.setTitle("Choose a different folder for the signature output")
        if initial_directory:
            try:
                picker.setDisplayDirectory(uno.systemPathToFileUrl(initial_directory))
            except Exception:
                pass
        if picker.execute() != 1:
            return None
        selected_url = picker.getDirectory()
        if not selected_url:
            return None
        try:
            directory = uno.fileUrlToSystemPath(selected_url)
        except Exception:
            raise DocumentActionError(
                "output_directory_invalid",
                "LibreOffice could not resolve the selected output folder to a local path.",
            )
        if not os.path.isabs(directory):
            raise DocumentActionError(
                "output_directory_invalid",
                "The selected output folder must be a local absolute path.",
            )
        try:
            metadata = os.lstat(directory)
        except OSError:
            raise DocumentActionError(
                "output_directory_unavailable",
                "The selected output folder could not be found or accessed.",
            )
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise DocumentActionError(
                "output_directory_invalid",
                "Choose a real local folder, not a symbolic link or special filesystem entry.",
            )
        return directory
    finally:
        try:
            picker.dispose()
        except Exception:
            pass


def sign_active_writer_document(
    frame,
    client,
    output_directory=None,
    existing_output_path=None,
    overwrite_sidecar=False,
    expected_contact_ids=None,
    valid_until=None,
    existing_sidecar_path=None,
    signature_algorithms=None,
):
    """Save the active LibreOffice document, then ask the Rust bridge for detached signing.

    Python performs document and URL validation only. The Rust bridge independently opens
    the file without following the final symlink and owns the signing/sidecar operation.
    """
    if frame is None:
        raise DocumentActionError("no_active_document", "Open a Writer, Calc, Impress, or Draw document before signing.")

    try:
        controller = frame.getController()
        document = controller.getModel() if controller else None
    except Exception:
        document = None
    if document is None:
        raise DocumentActionError("no_active_document", "The active LibreOffice document could not be accessed.")

    module = supported_document_module(document)
    if module is None:
        raise DocumentActionError(
            "unsupported_document_module",
            "Detached signing supports saved Writer, Calc, Impress, and Draw documents. Open a supported LibreOffice document.",
        )

    try:
        if not document.hasLocation():
            raise DocumentActionError(
                "unsaved_document",
                "Save this document to a local file before signing.",
            )
        if existing_sidecar_path is not None:
            if document.isModified():
                raise DocumentActionError(
                    "unsaved_changes",
                    "This document has unsaved changes. Save or discard them before appending to the issuer's signature sidecar.",
                )
        elif document.isReadonly():
            raise DocumentActionError(
                "read_only_document",
                "This document is read-only. Save an editable local copy before creating a new signature.",
            )
    except DocumentActionError:
        raise
    except Exception:
        raise DocumentActionError(
            "document_state_unavailable",
            "LibreOffice could not determine whether the document can be saved or whether it has unsaved changes.",
        )

    if existing_sidecar_path is None:
        try:
            # Persist pending edits for a new Signed_ copy; append mode must preserve the issuer's exact bytes.
            document.store()
        except Exception:
            raise DocumentActionError(
                "save_failed",
                "LibreOffice could not save the document. Resolve the save error and retry.",
            )

    try:
        document_url = document.getURL()
    except Exception:
        document_url = ""
    parsed = urlsplit(document_url or "")
    if parsed.scheme.lower() != "file" or parsed.netloc.lower() not in ("", "localhost"):
        raise DocumentActionError(
            "local_file_required",
            "Only saved local documents are supported. Remote and cloud URLs are not supported.",
        )

    try:
        import uno
        source_path = uno.fileUrlToSystemPath(document_url)
    except Exception:
        raise DocumentActionError(
            "local_file_required",
            "LibreOffice could not resolve the document to a local file path.",
        )

    metadata = _validate_local_document_file(source_path)

    # An explicitly loaded sidecar can live in a separate folder. Rust independently
    # checks its envelope policy and proves that the open document bytes match the issuer.
    if existing_sidecar_path is not None:
        existing_metadata = _validate_selected_signature_sidecar(existing_sidecar_path)
        signed_output_path = source_path
        copied_bytes = metadata.st_size
    elif existing_output_path is not None:
        existing_metadata = _validate_existing_signed_output(existing_output_path)
        signed_output_path = existing_output_path
        copied_bytes = existing_metadata.st_size
    else:
        signed_output_path, copied_bytes = create_signed_output_copy(
            source_path,
            destination_directory=output_directory,
        )
    try:
        result = client.request(
            "sign_document_detached",
            source_path=signed_output_path,
            overwrite_sidecar=bool(overwrite_sidecar),
            expected_contact_ids=list(expected_contact_ids or []),
            valid_until=valid_until,
            existing_sidecar_path=existing_sidecar_path,
            signature_algorithms=list(signature_algorithms or []),
        )
    except Exception:
        # Keep the Signed_ copy for inspection/retry; never delete user document data
        # because the bridge did not finish a signing operation.
        raise
    if not isinstance(result, dict) or result.get("signed") is not True:
        raise DocumentActionError(
            "signing_failed",
            "The Rust bridge did not confirm creation of a detached signature for the Signed_ copy.",
        )
    result["source_path"] = source_path
    result["signed_output_path"] = signed_output_path
    result["copy_bytes"] = copied_bytes
    result["output_reused_existing"] = existing_output_path is not None or existing_sidecar_path is not None
    return result


def sealed_sidecar_output_path(sidecar_path, output_directory=None):
    """Return the deterministic Sealed_ output path for a selected .mjksig file."""
    source_path = os.path.abspath(str(sidecar_path))
    directory = (
        os.path.abspath(output_directory)
        if output_directory else os.path.dirname(source_path)
    )
    return os.path.join(directory, "Sealed_" + os.path.basename(source_path))


def seal_detached_writer_sidecar(
    client, sidecar_path, selected_fingerprint=None,
    output_directory=None, overwrite_output=False,
):
    """Seal a completed envelope, optionally selecting and replacing its output file."""
    _validate_selected_signature_sidecar(sidecar_path)
    if not selected_fingerprint:
        listing = client.request("account_list")
        selected_fingerprint = listing.get("selected_fingerprint")
    if not selected_fingerprint:
        raise DocumentActionError(
            "no_account_selected",
            "Select the original issuer's Majik Key account before sealing.",
        )

    try:
        inspection = client.request("inspect_document_detached", sidecar_path=sidecar_path)
    except BridgeError as error:
        raise DocumentActionError(
            error.code,
            error.message,
        )

    if inspection.get("is_sealed") is True:
        raise DocumentActionError(
            "signature_already_sealed",
            "This .mjksig envelope is already sealed. No additional seal is needed.",
        )
    issuer = str(inspection.get("issuer_signer_id") or "")
    if not issuer:
        raise DocumentActionError(
            "signature_issuer_missing",
            "This envelope does not contain a valid issuer identity and cannot be sealed.",
        )
    if issuer != selected_fingerprint:
        raise DocumentActionError(
            "seal_issuer_required",
            "Only the original issuer's Majik Key can seal this envelope. Select the issuer account and try again.",
        )
    pending = int(inspection.get("pending_signer_count") or 0)
    if pending:
        raise DocumentActionError(
            "seal_signers_pending",
            "This multi-signature envelope still has {} expected signer(s) pending. It can be sealed after they have signed.".format(pending),
        )
    if inspection.get("can_be_sealed") is not True:
        raise DocumentActionError(
            "signature_not_eligible_for_sealing",
            "This signature envelope is not eligible for sealing.",
        )

    parameters = {"sidecar_path": sidecar_path}
    if output_directory is not None:
        parameters["output_directory"] = os.path.abspath(output_directory)
    if overwrite_output:
        parameters["overwrite_output"] = True
    try:
        result = client.request("seal_document_detached", **parameters)
    except BridgeError as error:
        raise DocumentActionError(error.code, error.message)
    if not isinstance(result, dict) or result.get("sealed") is not True:
        raise DocumentActionError(
            "sealing_failed",
            "The local bridge did not confirm that the detached signature was sealed.",
        )
    return result


def can_seal_active_writer_document(frame, client):
    """Return whether the active local document has an issuer-sealable adjacent sidecar.

    The bridge must already be running; menu status checks must not start a process or
    block LibreOffice while the menu is being painted.
    """
    if frame is None or client is None or not bool(getattr(client, "is_ready", False)):
        return False

    document = _active_document(frame)
    if supported_document_module(document) is None:
        return False

    try:
        if not document.hasLocation() or document.isModified():
            return False
        parsed = urlsplit(document.getURL() or "")
        if parsed.scheme.lower() != "file" or parsed.netloc.lower() not in ("", "localhost"):
            return False

        import uno
        document_path = uno.fileUrlToSystemPath(document.getURL())
        _validate_local_document_file(document_path)
        sidecar_path = document_path + ".mjksig"
        _validate_selected_signature_sidecar(sidecar_path)

        listing = client.request("account_list")
        accounts = listing.get("accounts") or []
        fingerprint = str(listing.get("selected_fingerprint") or "")
        account = next(
            (
                item for item in accounts
                if str(item.get("fingerprint") or "") == fingerprint
            ),
            None,
        )
        inspection = client.request(
            "inspect_document_detached", sidecar_path=sidecar_path
        )
        if (
            inspection.get("can_be_sealed") is not True
            or inspection.get("is_sealed") is True
            or int(inspection.get("pending_signer_count") or 0) != 0
        ):
            return False

        # A sealable sidecar remains actionable without a local account: dispatch
        # opens the account manager so the issuer key can be imported or restored.
        # The seal operation itself still enforces the issuer fingerprint.
        if not accounts or not fingerprint or account is None:
            return True
        if account.get("locked"):
            return False

        readiness = client.request(
            "account_readiness", fingerprint=fingerprint
        ).get("account", {})
        if (
            readiness.get("locked")
            or readiness.get("can_sign_with_default_hybrid_profile") is not True
        ):
            return False

        return str(inspection.get("issuer_signer_id") or "") == fingerprint
    except Exception:
        return False


def can_verify_active_writer_document(frame):
    """Return whether the active frame is a saved, unchanged supported LibreOffice file."""
    if frame is None:
        return False
    try:
        controller = frame.getController()
        document = controller.getModel() if controller else None
        if supported_document_module(document) is None:
            return False
        if not document.hasLocation() or document.isModified():
            return False
        parsed = urlsplit(document.getURL() or "")
        return parsed.scheme.lower() == "file" and parsed.netloc.lower() in ("", "localhost")
    except Exception:
        return False



def _choose_historical_revision_files(context, current_path, maximum_files):
    """Let the user select retained prior document files for archive-assisted verification."""
    if context is None or maximum_files < 1:
        return None

    import uno

    picker = context.ServiceManager.createInstanceWithContext(
        "com.sun.star.ui.dialogs.FilePicker", context
    )
    try:
        picker.initialize((uno.getConstantByName(
            "com.sun.star.ui.dialogs.TemplateDescription.FILEOPEN_SIMPLE"
        ),))
        picker.setTitle("Select retained historical document revisions")
        picker.setMultiSelectionMode(True)
        picker.appendFilter("All files", "*")
        if picker.execute() != 1:
            return None

        try:
            selected_urls = list(picker.getSelectedFiles())
        except Exception:
            # Compatibility fallback for older XFilePicker implementations. XFilePicker2
            # is preferred because it returns a full URL for every selected file.
            selected = list(picker.getFiles())
            if not selected:
                return None
            if len(selected) == 1:
                selected_urls = selected
            else:
                directory_url = picker.getDisplayDirectory()
                base_url = (directory_url or selected[0]).rstrip("/") + "/"
                selected_urls = [urljoin(base_url, name) for name in selected[1:]]

        if not selected_urls:
            return None
        if len(selected_urls) > maximum_files:
            raise DocumentActionError(
                "revision_archive_count_exceeded",
                "Select no more than {} retained historical document file(s).".format(maximum_files),
            )

        current_real_path = os.path.normcase(os.path.realpath(current_path))
        paths = []
        seen = set()
        for selected_url in selected_urls:
            try:
                selected_path = uno.fileUrlToSystemPath(selected_url)
            except Exception:
                raise DocumentActionError(
                    "revision_file_path_invalid",
                    "LibreOffice could not resolve one of the selected historical files.",
                )
            if not os.path.isabs(selected_path):
                raise DocumentActionError(
                    "revision_file_path_invalid",
                    "Each historical document must resolve to an absolute local file path.",
                )
            try:
                metadata = os.lstat(selected_path)
            except OSError:
                raise DocumentActionError(
                    "revision_file_not_found",
                    "One of the selected historical document files could not be found.",
                )
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
                raise DocumentActionError(
                    "revision_file_not_regular",
                    "Historical revisions must be regular local files, not symbolic links or special files.",
                )

            normalized = os.path.normcase(os.path.realpath(selected_path))
            if normalized == current_real_path:
                raise DocumentActionError(
                    "revision_archive_duplicate",
                    "Do not select the currently open document as a historical revision.",
                )
            try:
                if os.path.samefile(selected_path, current_path):
                    raise DocumentActionError(
                        "revision_archive_duplicate",
                        "Do not select the currently open document as a historical revision.",
                    )
            except OSError:
                pass
            if normalized in seen:
                raise DocumentActionError(
                    "revision_archive_duplicate",
                    "The same historical document was selected more than once.",
                )
            seen.add(normalized)
            paths.append(selected_path)
        return paths
    finally:
        try:
            picker.dispose()
        except Exception:
            pass



def _confirm_alternate_sidecar(context, frame):
    """Ask before looking for a different sidecar after adjacent verification fails."""
    if context is None:
        return False
    box = None
    try:
        import uno

        toolkit = context.ServiceManager.createInstanceWithContext(
            "com.sun.star.awt.Toolkit", context
        )
        parent = window_peer_from_frame(frame)
        if parent is None:
            parent = toolkit.getDesktopWindow()
        box = toolkit.createMessageBox(
            parent,
            uno.getConstantByName("com.sun.star.awt.MessageBoxType.QUERY"),
            uno.getConstantByName("com.sun.star.awt.MessageBoxButtons.YES_NO"),
            "Locate another signature sidecar",
            "The adjacent .mjksig sidecar is missing or did not verify against this document. "
            "Would you like to select another sidecar? The selected file will be verified "
            "against the exact saved document and will not replace any existing file.",
        )
        return box.execute() == uno.getConstantByName("com.sun.star.awt.MessageBoxResults.YES")
    except Exception:
        # If the confirmation UI cannot be shown, do not silently switch evidence files.
        return False
    finally:
        if box is not None:
            try:
                box.dispose()
            except Exception:
                pass


def _choose_signature_sidecar(context, current_path):
    """Let the user select a detached sidecar for explicit recovery verification."""
    if context is None:
        return None

    import uno

    picker = context.ServiceManager.createInstanceWithContext(
        "com.sun.star.ui.dialogs.FilePicker", context
    )
    try:
        picker.initialize((uno.getConstantByName(
            "com.sun.star.ui.dialogs.TemplateDescription.FILEOPEN_SIMPLE"
        ),))
        picker.setTitle("Select a Majik Signature sidecar")
        picker.setMultiSelectionMode(False)
        picker.appendFilter("Majik Signature sidecar", "*.mjksig")
        picker.appendFilter("All files", "*")
        if picker.execute() != 1:
            return None

        try:
            selected_urls = list(picker.getSelectedFiles())
        except Exception:
            # XFilePicker2 exposes full selected URLs. Older XFilePicker APIs return
            # the current directory followed by the selected filename(s).
            selected = list(picker.getFiles())
            if not selected:
                return None
            if len(selected) == 1:
                selected_urls = selected
            else:
                directory_url = picker.getDisplayDirectory()
                base_url = (directory_url or selected[0]).rstrip("/") + "/"
                selected_urls = [urljoin(base_url, selected[-1])]
        if not selected_urls:
            return None

        try:
            selected_path = uno.fileUrlToSystemPath(selected_urls[0])
        except Exception:
            raise DocumentActionError(
                "signature_sidecar_path_invalid",
                "LibreOffice could not resolve the selected signature sidecar to a local file path.",
            )
        if not os.path.isabs(selected_path):
            raise DocumentActionError(
                "signature_sidecar_path_invalid",
                "The selected signature sidecar must resolve to an absolute local file path.",
            )
        try:
            metadata = os.lstat(selected_path)
        except OSError:
            raise DocumentActionError(
                "signature_sidecar_not_found",
                "The selected signature sidecar could not be found.",
            )
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
            raise DocumentActionError(
                "signature_sidecar_not_regular",
                "The selected sidecar must be a regular local file, not a symbolic link or special file.",
            )
        if metadata.st_size == 0 or metadata.st_size > 16 * 1024 * 1024:
            raise DocumentActionError(
                "signature_sidecar_size_invalid",
                "The selected sidecar is empty or exceeds the 16 MiB verification limit.",
            )

        if current_path:
            normalized = os.path.normcase(os.path.realpath(selected_path))
            current_normalized = os.path.normcase(os.path.realpath(current_path))
            if normalized == current_normalized:
                raise DocumentActionError(
                    "signature_sidecar_is_document",
                    "The document cannot also be selected as its signature sidecar.",
                )
            try:
                if os.path.samefile(selected_path, current_path):
                    raise DocumentActionError(
                        "signature_sidecar_is_document",
                        "The document cannot also be selected as its signature sidecar.",
                    )
            except OSError:
                pass
        _validate_selected_signature_sidecar(selected_path)
        return selected_path
    finally:
        try:
            picker.dispose()
        except Exception:
            pass


def choose_signature_sidecar(context, current_path=None):
    """Open an explicit .mjksig picker, independent of any adjacent-sidecar naming."""
    return _choose_signature_sidecar(context, current_path or "")


def _result_may_have_the_wrong_sidecar(result):
    """Return true only for a structurally sound envelope whose signatures fail on this file."""
    if not isinstance(result, dict) or result.get("integrity_valid") is not False:
        return False
    for field in (
        "policy_integrity_valid",
        "revision_integrity_valid",
        "version_chain_integrity_valid",
    ):
        if result.get(field) is not True:
            return False
    if result.get("seal_present") is True and result.get("seal_integrity_valid") is not True:
        return False
    signatures = result.get("signatures")
    return isinstance(signatures, list) and bool(signatures) and any(
        signer.get("valid") is False for signer in signatures if isinstance(signer, dict)
    )


_RECOVERABLE_SIDECAR_ERRORS = {
    "signature_sidecar_missing",
    "signature_sidecar_not_regular",
    "signature_sidecar_invalid",
    "signature_envelope_invalid",
    "signature_sidecar_size_invalid",
    "signature_sidecar_open_failed",
    "signature_sidecar_unavailable",
}


def _verification_identity_parameters(verification_mode, account_fingerprint, contact_id):
    """Validate the selected identity and prepare the explicit bridge request fields."""
    if verification_mode == "tofu":
        return {"verification_mode": "tofu"}
    if verification_mode == "account":
        if not isinstance(account_fingerprint, str) or not account_fingerprint.strip():
            raise DocumentActionError(
                "verify_account_required",
                "Select a local Majik Key account before verifying in self-account mode.",
            )
        return {
            "verification_mode": "account",
            "account_fingerprint": account_fingerprint,
        }
    if verification_mode == "contact":
        if not isinstance(contact_id, str) or not contact_id.strip():
            raise DocumentActionError(
                "verify_contact_required",
                "Select a trusted signer contact before verifying in contact mode.",
            )
        return {
            "verification_mode": "contact",
            "contact_id": contact_id,
        }
    raise DocumentActionError(
        "verify_mode_invalid",
        "Choose TOFU, a local Majik Key account, or a trusted signer contact as the verification mode.",
    )


def verify_active_writer_document(
    frame,
    client,
    context=None,
    verification_mode="tofu",
    account_fingerprint=None,
    contact_id=None,
):
    """Verify the saved LibreOffice document against exactly one explicitly selected identity.

    Verification does not store/save or otherwise mutate the open document. The user
    must save any pending edits first so the bytes LibreOffice displays match the bytes
    the Rust bridge verifies. TOFU uses envelope keys only; self and contact modes send
    only the selected account fingerprint or contact ID to the bridge.
    """
    identity_parameters = _verification_identity_parameters(
        verification_mode,
        account_fingerprint,
        contact_id,
    )
    if frame is None:
        raise DocumentActionError("no_active_document", "Open a Writer, Calc, Impress, or Draw document before verifying.")

    try:
        controller = frame.getController()
        document = controller.getModel() if controller else None
    except Exception:
        document = None
    if document is None:
        raise DocumentActionError("no_active_document", "The active Writer document could not be accessed.")

    module = supported_document_module(document)
    if module is None:
        raise DocumentActionError(
            "unsupported_document_module",
            "Detached verification supports saved Writer, Calc, Impress, and Draw documents.",
        )

    try:
        if not document.hasLocation():
            raise DocumentActionError(
                "unsaved_document",
                "Save this document to a local file before verifying its signature.",
            )
        if document.isModified():
            raise DocumentActionError(
                "unsaved_changes",
                "This document has unsaved changes. Save it before verifying its detached .mjksig sidecar.",
            )
    except DocumentActionError:
        raise
    except Exception:
        raise DocumentActionError(
            "document_state_unavailable",
            "LibreOffice could not determine whether the document has unsaved changes.",
        )

    try:
        document_url = document.getURL()
    except Exception:
        document_url = ""
    parsed = urlsplit(document_url or "")
    if parsed.scheme.lower() != "file" or parsed.netloc.lower() not in ("", "localhost"):
        raise DocumentActionError(
            "local_file_required",
            "Only saved local documents are supported. Remote and cloud URLs are not supported.",
        )

    try:
        import uno
        source_path = uno.fileUrlToSystemPath(document_url)
    except Exception:
        raise DocumentActionError(
            "local_file_required",
            "LibreOffice could not resolve the document to a local file path.",
        )

    _validate_local_document_file(source_path)

    selected_sidecar_path = None
    verification_parameters = {"source_path": source_path}
    verification_parameters.update(identity_parameters)
    try:
        result = client.request("verify_document_detached", **verification_parameters)
    except BridgeError as error:
        if error.code not in _RECOVERABLE_SIDECAR_ERRORS:
            raise
        if error.code == "signature_sidecar_missing":
            # Missing adjacent evidence is a normal file-selection flow, not an
            # exceptional verification failure. Open the .mjksig picker directly.
            selected_sidecar_path = _choose_signature_sidecar(context, source_path)
        else:
            if not _confirm_alternate_sidecar(context, frame):
                raise
            selected_sidecar_path = _choose_signature_sidecar(context, source_path)
        if selected_sidecar_path is None:
            raise DocumentActionError(
                "signature_sidecar_not_selected",
                "No .mjksig file was selected, so verification was cancelled.",
            )
        sidecar_parameters = dict(verification_parameters)
        sidecar_parameters["sidecar_path"] = selected_sidecar_path
        result = client.request("verify_document_detached", **sidecar_parameters)

    if (
        not isinstance(result, dict)
        or result.get("verification_completed") is not True
        or not isinstance(result.get("integrity_valid"), bool)
        or result.get("trust_status") not in (
            "invalid",
            "identity_pinned",
            "partially_trusted",
            "integrity_only",
        )
    ):
        raise DocumentActionError(
            "verification_failed",
            "The Rust bridge did not return a complete detached-signature verification result.",
        )

    # A structurally sound sidecar whose signature does not match this document may
    # have been paired with the wrong file. Offer deliberate alternate-sidecar selection;
    # a candidate still has to pass Rust verification against the same document bytes.
    if (
        selected_sidecar_path is None
        and _result_may_have_the_wrong_sidecar(result)
        and _confirm_alternate_sidecar(context, frame)
    ):
        alternate_path = _choose_signature_sidecar(context, source_path)
        if alternate_path is not None:
            alternate_parameters = dict(verification_parameters)
            alternate_parameters["sidecar_path"] = alternate_path
            result = client.request("verify_document_detached", **alternate_parameters)
            selected_sidecar_path = alternate_path

    # First verify the latest document and historical signed commitments. If the caller
    # has retained old copies, offer a separate streaming pass to prove those bytes too.
    revision_count = result.get("revision_count", 1)
    if (
        result["integrity_valid"] is True
        and isinstance(revision_count, int)
        and revision_count > 1
        and context is not None
    ):
        historical_paths = _choose_historical_revision_files(
            context,
            source_path,
            revision_count - 1,
        )
        if historical_paths:
            archive_parameters = {
                "source_path": source_path,
                "revision_paths": historical_paths,
            }
            archive_parameters.update(identity_parameters)
            if selected_sidecar_path is not None:
                archive_parameters["sidecar_path"] = selected_sidecar_path
            archive_result = client.request(
                "verify_document_revision_history",
                **archive_parameters,
            )
            if (
                not isinstance(archive_result, dict)
                or archive_result.get("verification_completed") is not True
                or not isinstance(archive_result.get("integrity_valid"), bool)
                or archive_result.get("trust_status") not in (
                    "invalid",
                    "identity_pinned",
                    "partially_trusted",
                    "integrity_only",
                )
                or archive_result.get("history_verification_status") not in (
                    "commitment_only",
                    "partially_archive_verified",
                    "archive_verified",
                )
            ):
                raise DocumentActionError(
                    "revision_verification_failed",
                    "The Rust bridge did not return a complete historical-revision verification result.",
                )
            result = archive_result
    if selected_sidecar_path is not None:
        result["sidecar_recovery_used"] = True
        result["sidecar_path"] = selected_sidecar_path
    elif not result.get("sidecar_path"):
        adjacent_sidecar = source_path + ".mjksig"
        if os.path.isfile(adjacent_sidecar) and not os.path.islink(adjacent_sidecar):
            result["sidecar_path"] = adjacent_sidecar
    return result


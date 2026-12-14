"""Validate and sign the active, saved local Writer document."""

import os
import stat
from urllib.parse import urljoin, urlsplit


class DocumentActionError(RuntimeError):
    """Safe user-facing failure raised by the Writer document adapter."""

    def __init__(self, code, message):
        self.code = code
        self.message = message
        super().__init__(message)


def sign_active_writer_document(frame, client):
    """Save the active Writer document, then ask the Rust bridge for detached signing.

    Python performs document and URL validation only. The Rust bridge independently opens
    the file without following the final symlink and owns the signing/sidecar operation.
    """
    if frame is None:
        raise DocumentActionError("no_active_document", "Open a Writer document before signing.")

    try:
        controller = frame.getController()
        document = controller.getModel() if controller else None
    except Exception:
        document = None
    if document is None:
        raise DocumentActionError("no_active_document", "The active Writer document could not be accessed.")

    try:
        is_writer = bool(document.supportsService("com.sun.star.text.TextDocument"))
    except Exception:
        is_writer = False
    if not is_writer:
        raise DocumentActionError(
            "unsupported_document_module",
            "Detached signing is currently available for Writer documents only.",
        )

    try:
        if not document.hasLocation():
            raise DocumentActionError(
                "unsaved_document",
                "Save this Writer document to a local file before signing.",
            )
        if document.isReadonly():
            raise DocumentActionError(
                "read_only_document",
                "This Writer document is read-only. Save an editable local copy before signing.",
            )
    except DocumentActionError:
        raise
    except Exception:
        raise DocumentActionError(
            "document_state_unavailable",
            "LibreOffice could not determine whether the Writer document can be saved.",
        )

    try:
        # Persist pending Writer edits before the Rust bridge reads the file.
        document.store()
    except Exception:
        raise DocumentActionError(
            "save_failed",
            "LibreOffice could not save the Writer document. Resolve the save error and retry.",
        )

    try:
        document_url = document.getURL()
    except Exception:
        document_url = ""
    parsed = urlsplit(document_url or "")
    if parsed.scheme.lower() != "file" or parsed.netloc.lower() not in ("", "localhost"):
        raise DocumentActionError(
            "local_file_required",
            "Only saved local Writer documents can be signed. Remote and cloud URLs are not supported.",
        )

    try:
        import uno
        source_path = uno.fileUrlToSystemPath(document_url)
    except Exception:
        raise DocumentActionError(
            "local_file_required",
            "LibreOffice could not resolve the Writer document to a local file path.",
        )

    if not os.path.isabs(source_path):
        raise DocumentActionError(
            "invalid_document_path",
            "LibreOffice returned an invalid local document path.",
        )
    try:
        metadata = os.lstat(source_path)
    except OSError:
        raise DocumentActionError(
            "document_not_found",
            "The saved Writer document could not be found at its local path.",
        )
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise DocumentActionError(
            "document_not_regular",
            "Only regular local Writer document files can be signed.",
        )

    try:
        result = client.request("sign_document_detached", source_path=source_path)
    except Exception:
        # Preserve the bridge's structured exception for the component to render safely.
        raise
    if not isinstance(result, dict) or result.get("signed") is not True:
        raise DocumentActionError(
            "signing_failed",
            "The Rust bridge did not confirm creation of a detached signature.",
        )
    return result

def can_verify_active_writer_document(frame):
    """Return whether the active frame appears to be a saved, unchanged local Writer document."""
    if frame is None:
        return False
    try:
        controller = frame.getController()
        document = controller.getModel() if controller else None
        if document is None or not document.supportsService("com.sun.star.text.TextDocument"):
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


def verify_active_writer_document(frame, client, context=None):
    """Verify the adjacent .mjksig sidecar for the exact saved active Writer document.

    Verification does not store/save or otherwise mutate the Writer document. The user
    must save any pending edits first so the bytes LibreOffice displays match the bytes
    the Rust bridge verifies.
    """
    if frame is None:
        raise DocumentActionError("no_active_document", "Open a Writer document before verifying.")

    try:
        controller = frame.getController()
        document = controller.getModel() if controller else None
    except Exception:
        document = None
    if document is None:
        raise DocumentActionError("no_active_document", "The active Writer document could not be accessed.")

    try:
        is_writer = bool(document.supportsService("com.sun.star.text.TextDocument"))
    except Exception:
        is_writer = False
    if not is_writer:
        raise DocumentActionError(
            "unsupported_document_module",
            "Detached verification is currently available for Writer documents only.",
        )

    try:
        if not document.hasLocation():
            raise DocumentActionError(
                "unsaved_document",
                "Save this Writer document to a local file before verifying its signature.",
            )
        if document.isModified():
            raise DocumentActionError(
                "unsaved_changes",
                "This Writer document has unsaved changes. Save it before verifying the adjacent .mjksig sidecar.",
            )
    except DocumentActionError:
        raise
    except Exception:
        raise DocumentActionError(
            "document_state_unavailable",
            "LibreOffice could not determine whether the Writer document has unsaved changes.",
        )

    try:
        document_url = document.getURL()
    except Exception:
        document_url = ""
    parsed = urlsplit(document_url or "")
    if parsed.scheme.lower() != "file" or parsed.netloc.lower() not in ("", "localhost"):
        raise DocumentActionError(
            "local_file_required",
            "Only saved local Writer documents can be verified. Remote and cloud URLs are not supported.",
        )

    try:
        import uno
        source_path = uno.fileUrlToSystemPath(document_url)
    except Exception:
        raise DocumentActionError(
            "local_file_required",
            "LibreOffice could not resolve the Writer document to a local file path.",
        )

    if not os.path.isabs(source_path):
        raise DocumentActionError(
            "invalid_document_path",
            "LibreOffice returned an invalid local document path.",
        )
    try:
        metadata = os.lstat(source_path)
    except OSError:
        raise DocumentActionError(
            "document_not_found",
            "The saved Writer document could not be found at its local path.",
        )
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise DocumentActionError(
            "document_not_regular",
            "Only regular local Writer document files can be verified.",
        )

    result = client.request("verify_document_detached", source_path=source_path)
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
            archive_result = client.request(
                "verify_document_revision_history",
                source_path=source_path,
                revision_paths=historical_paths,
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
    return result


"""Management of locally stored Majik Contact identities used as trusted signers."""

import base64
import os
import stat

from .bridge_client import BridgeError
from .ui import (
    BRAND_ORANGE,
    INK,
    MUTED_INK,
    WARM_SURFACE,
    WHITE,
    _listener,
    _activate_dialog,
    _add_control,
    _create_dialog,
    _font_descriptor,
    _insert_list_items,
    _show,
    open_error,
    open_information,
)
from .uno_helpers import log_exception, stable_error_code

MAX_CONTACT_JSON_BYTES = 16 * 1024 * 1024


def _account_label(account):
    """Compatibility formatter retained for older helper tests; never display key material."""
    label = str(account.get("label") or "Majik Key")
    fingerprint = str(account.get("fingerprint") or "")
    state = "LOCKED" if account.get("locked") else "UNLOCKED"
    keys = len(account.get("available_keys") or [])
    return "{}  ·  {}  ·  {}  ·  {} keys".format(label, fingerprint[:14], state, keys)


def _trusted_signer_label(signer):
    """Format trusted contact metadata only, without displaying public-key bytes."""
    label = str(signer.get("label") or "Trusted signer")
    fingerprint = str(signer.get("fingerprint") or signer.get("signer_id") or "")
    algorithms = ", ".join(str(item) for item in signer.get("algorithms") or [])
    if len(algorithms) > 48:
        algorithms = algorithms[:45] + "…"
    return "{}  ·  {}  ·  {}".format(label, fingerprint[:14], algorithms)


def _contact_label(contact):
    return _trusted_signer_label(contact)


def _confirm(context, frame, title, heading, details, confirm_label):
    """Require an explicit confirmation before removing a contact."""
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, title, width=270, height=142
    )
    _add_control(
        model, "brand", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 9, 246, 14, heading, TextColor=BRAND_ORANGE,
        FontDescriptor=_font_descriptor(11, True),
    )
    _add_control(
        model, "details", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 31, 246, 68, details, TextColor=INK, MultiLine=True,
    )
    _add_control(
        model, "confirm", "com.sun.star.awt.UnoControlButtonModel",
        126, 111, 64, 19, confirm_label, DefaultButton=True,
        BackgroundColor=BRAND_ORANGE, TextColor=WHITE,
    )
    _add_control(
        model, "cancel", "com.sun.star.awt.UnoControlButtonModel",
        198, 111, 60, 19, "Cancel",
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _activate_dialog(dialog, model, toolkit, parent)
    state = {"confirmed": False}
    dialog.getControl("confirm").addActionListener(
        _listener(dialog, lambda: state.update(confirmed=True), context, frame, "contact removal confirmation")
    )
    dialog.getControl("cancel").addActionListener(
        _listener(dialog, lambda: state.update(confirmed=False), context, frame, "contact removal cancellation")
    )
    try:
        dialog.execute()
        return state["confirmed"]
    finally:
        dialog.dispose()


def _manager_dialog(context, frame, contacts):
    """Show the saved trusted contacts and contact JSON actions."""
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Trusted signer contacts", width=342, height=224
    )
    _add_control(
        model, "brand", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 8, 318, 15, "TRUSTED SIGNER CONTACTS",
        TextColor=BRAND_ORANGE, FontDescriptor=_font_descriptor(12, True),
    )
    _add_control(
        model, "subtitle", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 26, 318, 25,
        "Import a Majik Contact JSON record or a MajikBytes PNG contact card. Contacts are validated and stored locally as JSON.",
        TextColor=MUTED_INK, MultiLine=True, WordBreak=True,
    )
    contact_list = _add_control(
        model, "contacts", "com.sun.star.awt.UnoControlListBoxModel",
        12, 57, 318, 103,
        MultiSelection=False, Border=1, BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _insert_list_items(contact_list, (_contact_label(item) for item in contacts))
    _add_control(
        model, "empty", "com.sun.star.awt.UnoControlFixedTextModel",
        16, 82, 310, 42,
        "No trusted contacts yet. Import a Majik Contact JSON record or a MajikBytes PNG contact card to verify against a trusted signer.",
        TextColor=MUTED_INK, MultiLine=True, WordBreak=True,
    )

    buttons = (
        ("import", "Import JSON / PNG", 12, 174, 112, True),
        ("export", "Export JSON", 130, 174, 72, bool(contacts)),
        ("remove", "Remove", 208, 174, 56, bool(contacts)),
        ("refresh", "Refresh", 270, 174, 60, True),
        ("done", "Done", 270, 198, 60, True),
    )
    state = {"action": "done"}
    for name, label, x, y, width, enabled in buttons:
        _add_control(
            model, name, "com.sun.star.awt.UnoControlButtonModel",
            x, y, width, 19, label, Enabled=enabled,
            BackgroundColor=BRAND_ORANGE if name == "import" else WARM_SURFACE,
            TextColor=WHITE if name == "import" else INK,
        )

    _activate_dialog(dialog, model, toolkit, parent)
    if contacts:
        try:
            dialog.getControl("contacts").selectItemPos(0, True)
        except Exception:
            pass
        dialog.getControl("empty").setVisible(False)
    else:
        dialog.getControl("contacts").setVisible(False)
        dialog.getControl("empty").setVisible(True)

    for name, _, _, _, _, _ in buttons:
        callback = lambda selected=name: state.update(action=selected)
        dialog.getControl(name).addActionListener(
            _listener(dialog, callback, context, frame, "trusted contact manager {}".format(name))
        )

    try:
        dialog.execute()
        try:
            selected_index = int(dialog.getControl("contacts").getSelectedItemPos())
        except Exception:
            selected_index = -1
        return state["action"], selected_index
    finally:
        dialog.dispose()


def _choose_json_file(context, save=False, default_name=None):
    """Return a local JSON path selected by LibreOffice's native file picker."""
    if context is None:
        return None
    import uno

    picker = context.ServiceManager.createInstanceWithContext(
        "com.sun.star.ui.dialogs.FilePicker", context
    )
    try:
        template = (
            "com.sun.star.ui.dialogs.TemplateDescription.FILESAVE_SIMPLE"
            if save
            else "com.sun.star.ui.dialogs.TemplateDescription.FILEOPEN_SIMPLE"
        )
        picker.initialize((uno.getConstantByName(template),))
        picker.setTitle("Export Majik Contact JSON" if save else "Import Majik Contact JSON or PNG")
        if save:
            picker.appendFilter("Majik Contact JSON", "*.json")
        else:
            picker.appendFilter("Majik Contact files", "*.json;*.png")
        picker.appendFilter("All files", "*")
        if default_name:
            picker.setDefaultName(default_name)
        if picker.execute() != 1:
            return None
        try:
            urls = list(picker.getSelectedFiles())
        except Exception:
            urls = list(picker.getFiles())
        if not urls:
            return None
        selected = uno.fileUrlToSystemPath(urls[0])
        if not os.path.isabs(selected):
            raise ValueError("The selected contact path must be a local absolute path.")
        return selected
    finally:
        try:
            picker.dispose()
        except Exception:
            pass


def _read_contact_import_file(path):
    """Read bounded JSON or MajikBytes PNG contact card without following symlinks."""
    extension = os.path.splitext(path)[1].lower()
    if extension not in (".json", ".png"):
        raise ValueError("Choose a Majik Contact .json file or a MajikBytes .png contact card.")
    metadata = os.lstat(path)
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise ValueError("Choose a regular local contact file, not a symbolic link or special file.")
    if metadata.st_size <= 0 or metadata.st_size > MAX_CONTACT_JSON_BYTES:
        raise ValueError("The selected contact file must be between 1 byte and 16 MiB.")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as source:
        before = os.fstat(source.fileno())
        if before.st_dev != metadata.st_dev or before.st_ino != metadata.st_ino:
            raise ValueError("The selected contact file changed before it could be read.")
        data = source.read(MAX_CONTACT_JSON_BYTES + 1)
        after = os.fstat(source.fileno())
        current = os.lstat(path)
        if (
            len(data) > MAX_CONTACT_JSON_BYTES
            or before.st_dev != after.st_dev
            or before.st_ino != after.st_ino
            or before.st_size != after.st_size
            or current.st_dev != before.st_dev
            or current.st_ino != before.st_ino
            or stat.S_ISLNK(current.st_mode)
            or not stat.S_ISREG(current.st_mode)
        ):
            raise ValueError("The contact file changed while it was being read.")
        if extension == ".png" and not data.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))):
            raise ValueError("The selected PNG does not have a valid PNG signature.")
        return data


def _read_contact_json(path):
    """Backward-compatible alias for the bounded contact import reader."""
    return _read_contact_import_file(path)


def _write_new_json(path, data):
    """Create an export file exclusively; never overwrite an existing destination."""
    if not path.lower().endswith(".json"):
        path += ".json"
    parent = os.path.dirname(path)
    parent_stat = os.lstat(parent)
    if stat.S_ISLNK(parent_stat.st_mode) or not stat.S_ISDIR(parent_stat.st_mode):
        raise ValueError("Choose a real local folder for the contact JSON export.")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as destination:
            destination.write(data.encode("utf-8"))
            destination.flush()
            os.fsync(destination.fileno())
    except Exception:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise
    return path


def _report_bridge_error(context, frame, title, error, operation):
    code = stable_error_code("bridge", getattr(error, "code", None))
    log_exception("error code={} operation={}".format(code, operation), error)
    open_error(
        context,
        frame,
        title,
        code,
        error.message,
        "Operation: {}\nBridge response code: {}".format(operation, error.code),
    )


def open_trusted_signer_manager(context, frame, client):
    """Manage trusted signers as Majik Contact records, not copied Majik Key accounts."""
    while True:
        try:
            result = client.request("contact_list")
            contacts = result.get("contacts") or []
            action, selected_index = _manager_dialog(context, frame, contacts)

            if action in ("done", None):
                return
            if action == "refresh":
                continue
            if action == "import":
                path = _choose_json_file(context)
                if not path:
                    continue
                try:
                    payload = base64.b64encode(_read_contact_import_file(path)).decode("ascii")
                    added = client.request("contact_import", data_base64=payload)
                    contact = added.get("contact") or {}
                    open_information(
                        context,
                        frame,
                        "Trusted signer added",
                        "The Majik Contact was validated and saved locally.\n\n"
                        "Contact: {}\nFingerprint: {}\nSigning keys: {}".format(
                            contact.get("label") or "Trusted signer",
                            contact.get("fingerprint") or "unknown",
                            ", ".join(contact.get("algorithms") or []),
                        ),
                    )
                except BridgeError as error:
                    _report_bridge_error(context, frame, "Could not import trusted signer", error, "contact_import")
                except Exception as error:
                    log_exception("contact.import_failed", error)
                    _show(context, frame, "Could not import trusted signer", str(error))
                continue

            if action == "remove":
                if not 0 <= selected_index < len(contacts):
                    _show(context, frame, "Select a trusted signer", "Choose a trusted contact to remove.")
                    continue
                contact = contacts[selected_index]
                contact_id = str(contact.get("id") or "")
                fingerprint = str(contact.get("fingerprint") or "")
                details = (
                    "Remove {} from this device's trusted signer contacts?\n"
                    "Fingerprint: {}\n\nThe corresponding Majik Key account, if any, will not be changed."
                ).format(contact.get("label") or "Trusted signer", fingerprint)
                if not _confirm(
                    context, frame, "Remove trusted signer?", "REMOVE CONTACT TRUST",
                    details, "Remove",
                ):
                    continue
                try:
                    client.request("contact_remove", id=contact_id)
                    open_information(context, frame, "Trusted signer removed", "The contact was removed from local trusted signer storage.")
                except BridgeError as error:
                    _report_bridge_error(context, frame, "Could not remove trusted signer", error, "contact_remove")
                continue

            if action == "export":
                if not 0 <= selected_index < len(contacts):
                    _show(context, frame, "Select a trusted signer", "Choose a trusted contact to export.")
                    continue
                contact = contacts[selected_index]
                contact_id = str(contact.get("id") or "")
                try:
                    exported = client.request("contact_export", id=contact_id)
                    name = "majik-contact-{}.json".format(
                        str(contact.get("fingerprint") or "contact")[:12]
                    )
                    path = _choose_json_file(context, save=True, default_name=name)
                    if not path:
                        continue
                    saved_path = _write_new_json(path, str(exported.get("data") or ""))
                    open_information(
                        context,
                        frame,
                        "Contact JSON exported",
                        "The normalized Majik Contact JSON was saved to:\n{}".format(saved_path),
                    )
                except BridgeError as error:
                    _report_bridge_error(context, frame, "Could not export contact", error, "contact_export")
                except Exception as error:
                    log_exception("contact.export_failed", error)
                    _show(context, frame, "Could not export contact", str(error))
        except BridgeError as error:
            _report_bridge_error(context, frame, "Trusted contacts unavailable", error, "contact_list")
            return

"""Majik Key account manager dialogs for LibreOffice UNO.

This module presents forms only. Key creation, import, unlock, and persistence are delegated
to the local Rust bridge; no key derivation or cryptographic processing occurs in Python.
"""

import base64
import os
import secrets
import stat

from .bridge_client import BridgeError, BridgeRemoteError
from .ui import (
    BRAND_ORANGE,
    INK,
    MUTED_INK,
    WARM_SURFACE,
    WHITE,
    apply_dialog_theme,
    _listener,
    _activate_dialog,
    _add_control,
    _create_dialog,
    _font_descriptor,
    _insert_list_items,
    _show,
    open_error,
    open_information_action,
)
from .uno_helpers import log_diagnostic, log_exception, stable_error_code


from .ui_components import (
    add_button, add_description, add_heading, add_searchable_list, add_title,
)


MAX_IMPORT_BYTES = 32 * 1024 * 1024
MAX_KEY_EXPORT_BYTES = 32 * 1024 * 1024


def choose_confirmation_positions(words, rng=None):
    """Choose three 1-based recovery-word positions for user confirmation."""
    if len(words) not in (12, 24):
        raise ValueError("Only 12-word and 24-word phrases can be confirmed.")
    source = rng or secrets.SystemRandom()
    return sorted(source.sample(range(1, len(words) + 1), 3))


def verify_word_challenge(words, positions, answers):
    """Compare challenge answers case-insensitively without changing the stored phrase."""
    if len(positions) != 3 or len(answers) != 3:
        return False
    return all(
        str(answers[index]).strip().casefold() == words[position - 1].casefold()
        for index, position in enumerate(positions)
    )


def uppercase_confirmation_text(value):
    """Normalize deliberate typed confirmation input to uppercase."""
    return str(value or "").upper()


def _attach_uppercase_text_listener(control):
    """Keep a confirmation edit control uppercase while the user types."""
    import unohelper
    from com.sun.star.awt import XTextListener

    class UppercaseTextListener(unohelper.Base, XTextListener):
        def __init__(self):
            self._updating = False

        def textChanged(self, event):
            if self._updating:
                return
            source = getattr(event, "Source", None) or control
            current = source.getText()
            uppercased = uppercase_confirmation_text(current)
            if current == uppercased:
                return
            try:
                selection = source.getSelection()
            except Exception:
                selection = None
            self._updating = True
            try:
                source.setText(uppercased)
                if selection is not None:
                    try:
                        source.setSelection(selection)
                    except Exception:
                        pass
            finally:
                self._updating = False

        def disposing(self, event):
            return None

    listener = UppercaseTextListener()
    control.addTextListener(listener)
    return listener


def _form(context, frame, title, fields, width=216, instructions=None):
    """Show a native form and return its text values, or None when cancelled."""
    fields = [
        (field[0], field[1], field[2], field[3], bool(field[4]) if len(field) > 4 else False)
        for field in fields
    ]
    log_diagnostic(
        "ui.form.begin title={!r} field_count={}".format(title, len(fields))
    )
    rows = len(fields)
    height = 72 + rows * 25 + (15 if instructions else 0)
    dialog, model, toolkit, parent = _create_dialog(context, frame, title, width=width, height=height)
    if instructions:
        add_description(model, "instructions", instructions, 12, 10, width - 24, 20)
    first_y = 36 if instructions else 16
    for index, field in enumerate(fields):
        key, label, secret, initial, uppercase = field
        y = first_y + index * 25
        add_heading(model, "label_" + key, label, 12, y, width - 24, 10)
        initial_text = uppercase_confirmation_text(initial) if uppercase else (initial or "")
        props = {"Text": initial_text, "Border": 1}
        if secret:
            props["EchoChar"] = 9679
        _add_control(model, key, "com.sun.star.awt.UnoControlEditModel",
            12, y + 11, width - 24, 13, **props)

    action = {"accepted": False}

    def accept():
        action["accepted"] = True

    y = height - 27
    # Use STANDARD buttons: _listener owns endExecute() and state capture.
    # Built-in OK/CANCEL button actions would also close the modal dialog.
    add_button(model, "cancel", "Cancel", width - 106, y, 42, 17, variant="secondary")
    add_button(
        model, "continue", "Continue", width - 58, y, 46, 17,
        variant="primary", default=True,
    )
    _activate_dialog(dialog, model, toolkit, parent)
    uppercase_listeners = []
    for key, _, _, _, uppercase in fields:
        if uppercase:
            uppercase_listeners.append(
                _attach_uppercase_text_listener(dialog.getControl(key))
            )
    dialog.getControl("cancel").addActionListener(_listener(dialog, lambda: None, context, frame, "account form cancel"))
    dialog.getControl("continue").addActionListener(_listener(dialog, accept, context, frame, "account form submit"))
    values = None
    log_diagnostic("ui.form.execute.begin title={!r}".format(title))
    try:
        execute_result = dialog.execute()
        if action["accepted"]:
            values = {
                key: (
                    uppercase_confirmation_text(dialog.getControl(key).getText())
                    if uppercase else dialog.getControl(key).getText()
                )
                for key, _, _, _, uppercase in fields
            }
        log_diagnostic(
            "ui.form.execute.complete title={!r} result={} accepted={}".format(
                title, execute_result, action["accepted"]
            )
        )
        return values
    finally:
        log_diagnostic("ui.form.dispose.begin title={!r}".format(title))
        dialog.dispose()
        log_diagnostic("ui.form.dispose.complete title={!r}".format(title))


def _confirm_phrase(context, frame, mnemonic):
    """Reveal a new phrase and require a three-word confirmation challenge."""
    words = mnemonic.split()
    positions = choose_confirmation_positions(words)
    log_diagnostic(
        "account.recovery_phrase.confirmation.begin word_count={}".format(len(words))
    )
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Save your recovery phrase", width=238, height=176
    )
    add_title(
        model, "brand", "YOUR MAJIK KEY RECOVERY PHRASE",
        12, 9, 210, 15, color=BRAND_ORANGE,
    )
    add_description(
        model, "warning",
        "Write these words down in order and keep them offline. Anyone with this phrase can recover your key.",
        12, 28, 210, 22, color=INK,
    )
    _add_control(model, "phrase", "com.sun.star.awt.UnoControlEditModel",
        12, 57, 210, 75, Text=mnemonic, ReadOnly=True, MultiLine=True, Border=1,
        HScroll=False, VScroll=True)
    add_button(
        model, "continue", "Continue", 164, 143, 58, 18,
        variant="primary", default=True,
    )
    _activate_dialog(dialog, model, toolkit, parent)
    accepted = {"continue": False}
    dialog.getControl("continue").addActionListener(
        _listener(dialog, lambda: accepted.update({"continue": True}), context, frame, "recovery phrase confirmation")
    )
    log_diagnostic("account.recovery_phrase.display.begin")
    try:
        execute_result = dialog.execute()
        log_diagnostic(
            "account.recovery_phrase.display.complete result={} accepted={}".format(
                execute_result, accepted["continue"]
            )
        )
    finally:
        dialog.dispose()
    if not accepted["continue"]:
        log_diagnostic("account.recovery_phrase.confirmation.cancelled")
        return False

    fields = [
        ("word_{}".format(index), "Enter recovery word #{}".format(position), False, "")
        for index, position in enumerate(positions)
    ]
    answers = _form(
        context, frame, "Confirm your recovery phrase", fields,
        width=216,
        instructions="Confirm the three requested words to finish creating your local key.",
    )
    if answers is None:
        words.clear()
        return False
    valid = verify_word_challenge(
        words, positions, [answers["word_0"], answers["word_1"], answers["word_2"]]
    )
    answers.clear()
    words.clear()
    log_diagnostic("account.recovery_phrase.confirmation.result valid={}".format(valid))
    return valid


def _ask_passphrase(context, frame, title, description):
    values = _form(
        context, frame, title,
        [("passphrase", "Passphrase", True, ""), ("confirm", "Confirm passphrase", True, "")],
        instructions=description,
    )
    if values is None:
        log_diagnostic("account.passphrase.form.cancelled title={!r}".format(title))
        return None
    log_diagnostic("account.passphrase.form.accepted title={!r}".format(title))
    first = values["passphrase"]
    second = values["confirm"]
    if not first:
        values.clear()
        _show(context, frame, "Passphrase required", "Enter a non-empty passphrase to continue.")
        return None
    if first != second:
        values.clear()
        _show(context, frame, "Passphrases do not match", "The two passphrase entries must match.")
        return None
    values.clear()
    return first


def unlock_account_for_signing(context, frame, client, fingerprint, label=None):
    """Prompt for an existing account passphrase and unlock only the selected signing key."""
    account_name = str(label or "Majik Key")
    values = _form(
        context,
        frame,
        "Unlock Majik Key to Sign",
        [("passphrase", "Passphrase for {}".format(account_name), True, "")],
        width=238,
        instructions=(
            "This key is locked. Enter its existing passphrase to unlock it for signing. "
            "Your passphrase is not saved by the extension."
        ),
    )
    if values is None:
        log_diagnostic(
            "account.sign_unlock.cancelled fingerprint={!r}".format(fingerprint)
        )
        return False

    passphrase = values.get("passphrase", "")
    try:
        if not passphrase:
            _show(
                context, frame, "Passphrase required",
                "Enter the passphrase protecting this Majik Key to continue signing.",
            )
            return False
        try:
            unlocked = client.request(
                "account_unlock", fingerprint=fingerprint, passphrase=passphrase
            ).get("account", {})
        except BridgeError as error:
            if error.code.lower() == "unlock_failed":
                _show(
                    context,
                    frame,
                    "Wrong passphrase",
                    error.message or "The passphrase was incorrect. Try again.",
                )
                return False
            if error.code.lower() == "unlock_attempts_exhausted":
                _show(
                    context,
                    frame,
                    "Key unlock locked for this session",
                    error.message,
                )
                return False
            raise
    finally:
        passphrase = ""
        values.clear()

    missing = unlocked.get("missing_hybrid_signing_keys") or []
    if not unlocked.get("can_sign_with_default_hybrid_profile"):
        detail = ", ".join(missing) if missing else "required hybrid signing keys"
        _show(
            context, frame, "Key not ready for signing",
            "The key was unlocked, but it does not contain all required signing material: {}. "
            "Open Manage Keys to review the account.".format(detail),
        )
        return False

    log_diagnostic(
        "account.sign_unlock.complete fingerprint={!r} can_sign=True".format(fingerprint)
    )
    return True


def _show_key_success(context, frame, client, title, message):
    """Show a completed key operation with a direct key-directory action."""
    def open_keys():
        listing = client.request("account_list")
        directory = listing.get("storage_directory")
        if not directory:
            raise BridgeError(
                "storage_unavailable",
                "The Rust bridge did not return the local key directory.",
            )
        open_directory(directory)

    open_information_action(
        context, frame, title, message, "Open Key Directory", open_keys
    )


def _create_account(context, frame, client):
    log_diagnostic("account.create.begin")
    values = _form(
        context, frame, "Create a new Majik Key",
        [("label", "Account label (optional)", False, ""),
         ("word_count", "Recovery phrase length (12 or 24)", False, "12"),
         ("passphrase", "New vault passphrase", True, ""),
         ("confirm", "Confirm passphrase", True, "")],
        instructions="A new recovery phrase will be generated. Keep it offline; it is the root recovery secret.",
    )
    if values is None:
        log_diagnostic("account.create.form.cancelled")
        return False
    log_diagnostic("account.create.form.accepted")
    passphrase = values["passphrase"]
    try:
        if not passphrase:
            _show(context, frame, "Passphrase required", "Enter a non-empty vault passphrase.")
            return False
        if passphrase != values["confirm"]:
            _show(context, frame, "Passphrases do not match", "The two passphrase entries must match.")
            return False
        try:
            word_count = int(values["word_count"].strip())
        except (TypeError, ValueError):
            word_count = 0
        if word_count not in (12, 24):
            _show(context, frame, "Invalid recovery length", "Choose either 12 or 24 words.")
            return False
        log_diagnostic(
            "bridge.mnemonic_generate.begin word_count={}".format(word_count)
        )
        generated = client.request("mnemonic_generate", word_count=word_count, language="en")
        mnemonic = str(generated.get("mnemonic") or "")
        log_diagnostic(
            "bridge.mnemonic_generate.complete returned_word_count={}".format(
                len(mnemonic.split())
            )
        )
        if len(mnemonic.split()) != word_count:
            raise BridgeError("invalid_mnemonic_response", "The bridge did not return the requested recovery phrase length.")
        log_diagnostic("account.create.recovery_confirmation.begin")
        confirmed = _confirm_phrase(context, frame, mnemonic)
        log_diagnostic("account.create.recovery_confirmation.complete confirmed={}".format(confirmed))
        if not confirmed:
            _show(context, frame, "Recovery confirmation failed",
                "The requested words did not match, or the recovery step was cancelled. No account was created.")
            return False
        log_diagnostic("bridge.account_create.begin")
        result = client.request(
            "account_create",
            mnemonic=mnemonic,
            passphrase=passphrase,
            label=values["label"].strip() or None,
            language="en",
        )
        account = result.get("account") or {}
        fingerprint = account.get("fingerprint") or result.get("fingerprint")
        log_diagnostic("bridge.account_create.complete fingerprint_available={}".format(bool(fingerprint)))
        if fingerprint:
            client.request("account_select", fingerprint=fingerprint)
            log_diagnostic("bridge.account_select.complete")
        _show_key_success(
            context, frame, client, "Majik Key created",
            "Your encrypted local key has been created. The recovery phrase is not stored by this extension.",
        )
        return True
    finally:
        passphrase = ""
        values.clear()
        mnemonic = ""
        if "generated" in locals():
            generated.clear()


def _restore_phrase(context, frame, client):
    """Restore a user-owned 12/24-word phrase into a new encrypted local account."""
    values = _form(
        context, frame, "Restore from recovery phrase",
        [("mnemonic", "Enter your 12 or 24 recovery words", False, ""),
         ("language", "Wordlist language code", False, "en"),
         ("label", "Account label (optional)", False, ""),
         ("passphrase", "New vault passphrase", True, ""),
         ("confirm", "Confirm passphrase", True, "")],
        width=238,
        instructions="This creates a new encrypted local vault from your phrase. Enter the original words in their original order.",
    )
    if values is None:
        return False
    mnemonic = values["mnemonic"].strip()
    passphrase = values["passphrase"]
    try:
        word_count = len(mnemonic.split())
        if word_count not in (12, 24):
            _show(context, frame, "Invalid recovery phrase", "Only 12-word and 24-word phrases are supported.")
            return False
        if not passphrase:
            _show(context, frame, "Passphrase required", "Enter a new vault passphrase.")
            return False
        if passphrase != values["confirm"]:
            _show(context, frame, "Passphrases do not match", "The two passphrase entries must match.")
            return False
        language = values["language"].strip().lower() or "en"
        result = client.request(
            "account_create",
            mnemonic=mnemonic,
            passphrase=passphrase,
            label=values["label"].strip() or None,
            language=language,
        )
        account = result.get("account") or {}
        fingerprint = account.get("fingerprint") or result.get("fingerprint")
        if fingerprint:
            client.request("account_select", fingerprint=fingerprint)
        _show_key_success(
            context, frame, client, "Majik Key restored",
            "The phrase was validated and a new encrypted local key was created.",
        )
        return True
    finally:
        mnemonic = ""
        passphrase = ""
        values.clear()


def _choose_import_file(context, frame):
    """Return selected file bytes in a mutable buffer, or None if cancelled."""
    import uno

    picker = context.ServiceManager.createInstanceWithContext(
        "com.sun.star.ui.dialogs.FilePicker", context
    )
    picker.initialize((uno.getConstantByName(
        "com.sun.star.ui.dialogs.TemplateDescription.FILEOPEN_SIMPLE"
    ),))
    picker.setTitle("Import Majik Key account or recovery backup")
    picker.appendFilter("Majik Key account and recovery files", "*.mjkkey;*.json;*.zip;*.png")
    if picker.execute() != 1:
        return None
    selected = picker.getFiles()
    if not selected:
        return None
    path = uno.fileUrlToSystemPath(selected[0])
    if os.path.islink(path) or not os.path.isfile(path):
        raise BridgeError("invalid_import_file", "Select a regular, non-symbolic-link file.")
    size = os.path.getsize(path)
    if size < 1 or size > MAX_IMPORT_BYTES:
        raise BridgeError("import_file_size", "The selected file is empty or exceeds the 32 MiB import limit.")
    with open(path, "rb") as source:
        data = bytearray(source.read(MAX_IMPORT_BYTES + 1))
    if len(data) > MAX_IMPORT_BYTES:
        for index in range(len(data)):
            data[index] = 0
        raise BridgeError("import_file_size", "The selected file exceeds the 32 MiB import limit.")
    return data


def _import_account(context, frame, client):
    log_diagnostic("account.import.begin")
    data = None
    encoded = ""
    passphrase = ""
    values = _form(
        context, frame, "Import Majik Key",
        [("label", "Key name / label (optional)", False, "")],
        width=230,
        instructions="Choose a display name for this imported key. Leave it blank to keep its existing name.",
    )
    if values is None:
        log_diagnostic("account.import.label_form.cancelled")
        return False
    label = values.get("label", "").strip() or None
    values.clear()
    if label is not None and len(label) > 256:
        _show(context, frame, "Key name is too long", "Key names must be 256 characters or fewer.")
        return False
    try:
        data = _choose_import_file(context, frame)
        if data is None:
            log_diagnostic("account.import.file_picker.cancelled")
            return False
        log_diagnostic("account.import.file_selected byte_count={}".format(len(data)))
        encoded = base64.b64encode(data).decode("ascii")
        try:
            log_diagnostic("bridge.account_import.begin passphrase_supplied=False")
            result = client.request(
                "account_import", data_base64=encoded, label=label
            )
        except BridgeRemoteError as error:
            if error.code != "new_passphrase_required":
                raise
            log_diagnostic("bridge.account_import.passphrase_required")
            passphrase = _ask_passphrase(
                context, frame, "Protect recovered account",
                "This is a mnemonic recovery backup. Choose a new passphrase for the encrypted local account.",
            )
            if passphrase is None:
                log_diagnostic("account.import.passphrase_form.cancelled")
                return False
            log_diagnostic("bridge.account_import.begin passphrase_supplied=True")
            result = client.request(
                "account_import",
                data_base64=encoded,
                new_passphrase=passphrase,
                label=label,
            )
        account = result.get("account") or {}
        fingerprint = account.get("fingerprint")
        log_diagnostic("bridge.account_import.complete fingerprint_available={}".format(bool(fingerprint)))
        if fingerprint:
            client.request("account_select", fingerprint=fingerprint)
            log_diagnostic("bridge.account_select.complete")
        _show_key_success(
            context, frame, client, "Majik Key imported",
            "The key was imported. Existing encrypted accounts remain locked until you enter their existing passphrase.",
        )
        return True
    finally:
        passphrase = ""
        encoded = ""
        if data is not None:
            for index in range(len(data)):
                data[index] = 0
            data.clear()


def _account_label(account):
    label = str(account.get("label") or "Majik Key")
    fingerprint = str(account.get("fingerprint") or "")
    state = "Locked" if account.get("locked") else "Unlocked"
    readiness = "Hybrid ready" if account.get("can_sign_with_default_hybrid_profile") else "Not ready"
    return "{}  ·  {}  ·  {}  ·  {}".format(label, fingerprint[:12], state, readiness)


def confirmation_phrase_matches(expected, actual):
    """Require the exact destructive-action phrase, ignoring outer whitespace only."""
    return isinstance(actual, str) and actual.strip() == expected


def _confirm_typed_phrase(context, frame, title, expected, instructions):
    """Require deliberate typed confirmation before removing local key material."""
    values = _form(
        context,
        frame,
        title,
        [("confirmation", "Type {} exactly".format(expected), False, "", True)],
        width=238,
        instructions=instructions,
    )
    if values is None:
        return False
    confirmed = confirmation_phrase_matches(expected, values.get("confirmation", ""))
    values.clear()
    if not confirmed:
        _show(
            context,
            frame,
            "Deletion cancelled",
            "The confirmation phrase did not match. No keys were deleted.",
        )
    return confirmed


def _choose_export_path(context, title, filter_label, pattern, default_name, extension):
    """Ask LibreOffice for a local export destination and normalize its extension."""
    if context is None:
        return None
    import uno

    picker = context.ServiceManager.createInstanceWithContext(
        "com.sun.star.ui.dialogs.FilePicker", context
    )
    try:
        picker.initialize((uno.getConstantByName(
            "com.sun.star.ui.dialogs.TemplateDescription.FILESAVE_SIMPLE"
        ),))
        picker.setTitle(title)
        picker.appendFilter(filter_label, pattern)
        picker.appendFilter("All files", "*")
        picker.setDefaultName(default_name)
        if picker.execute() != 1:
            return None
        try:
            urls = list(picker.getSelectedFiles())
        except Exception:
            urls = list(picker.getFiles())
        if not urls:
            return None
        path = uno.fileUrlToSystemPath(urls[0])
        if not os.path.isabs(path):
            raise ValueError("Choose an absolute local file path for the export.")
        if not path.lower().endswith(extension.lower()):
            path += extension
        return path
    finally:
        try:
            picker.dispose()
        except Exception:
            pass


def _write_new_binary(path, data, extension=".mjkkey"):
    """Create a binary export exclusively, with private permissions and no overwrite."""
    if not path.lower().endswith(extension.lower()):
        path += extension
    parent = os.path.dirname(os.path.abspath(path))
    parent_stat = os.lstat(parent)
    if stat.S_ISLNK(parent_stat.st_mode) or not stat.S_ISDIR(parent_stat.st_mode):
        raise ValueError("Choose a real local folder for the key export.")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as destination:
            destination.write(data)
            destination.flush()
            os.fsync(destination.fileno())
    except Exception:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise
    return path


def _export_scope_dialog(context, frame):
    """Choose which SQLCipher-backed records should be included in a backup ZIP."""
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Export Majik Signature data", width=370, height=158
    )
    add_heading(
        model, "brand", "EXPORT PORTABLE BACKUP",
        12, 9, 346, 16, color=BRAND_ORANGE,
    )
    add_description(
        model, "details",
        "Exporting keys locks those accounts in LibreOffice. MJKKEY entries remain protected by each account's existing passphrase. "
        "Contacts are public identity data. The ZIP itself is not password-encrypted.",
        12, 32, 346, 42, color=INK,
    )
    buttons = (
        ("all", "All data", 12, 105, 82),
        ("keys", "Keys only", 100, 105, 82),
        ("contacts", "Contacts only", 188, 105, 96),
        ("cancel", "Cancel", 290, 105, 68),
    )
    state = {"scope": None}
    for scope, label, x, y, width in buttons:
        add_button(
            model, scope, label, x, y, width, 20,
            variant="primary" if scope == "all" else "secondary",
            default=scope == "all",
        )
    _activate_dialog(dialog, model, toolkit, parent)
    for scope, _, _, _, _ in buttons:
        dialog.getControl(scope).addActionListener(
            _listener(
                dialog,
                lambda selected=scope: state.update(scope=None if selected == "cancel" else selected),
                context,
                frame,
                "data export scope {}".format(scope),
            )
        )
    try:
        dialog.execute()
        return state["scope"]
    finally:
        dialog.dispose()


def _export_selected_key(context, frame, client, account):
    """Export one key as its passphrase-protected MJKKEY binary container."""
    fingerprint = str(account.get("fingerprint") or "")
    if not fingerprint:
        _show(context, frame, "Key unavailable", "The selected account has no valid fingerprint.")
        return False
    default_name = "majik-key-{}.mjkkey".format(fingerprint[:12])
    path = _choose_export_path(
        context,
        "Export encrypted Majik Key",
        "Majik Key binary container",
        "*.mjkkey",
        default_name,
        ".mjkkey",
    )
    if not path:
        return False

    result = client.request("account_export", fingerprint=fingerprint, format="mjkkey")
    if not result.get("locked_after_export"):
        raise BridgeError(
            "account_export_not_locked",
            "The key was exported, but the bridge did not confirm that its in-memory account is locked.",
        )
    encoded = str(result.get("data_base64") or "")
    try:
        data = bytearray(base64.b64decode(encoded, validate=True))
    except Exception as error:
        raise BridgeError(
            "account_export_invalid",
            "The Rust bridge returned an invalid MJKKEY binary export.",
        ) from error
    try:
        if not data or len(data) > MAX_KEY_EXPORT_BYTES or not data.startswith(b"MJKKEY"):
            raise BridgeError(
                "account_export_invalid",
                "The exported MJKKEY file is empty, oversized, or has an invalid binary header.",
            )
        saved_path = _write_new_binary(path, data)
    finally:
        for index in range(len(data)):
            data[index] = 0

    _show(
        context,
        frame,
        "Majik Key exported",
        "The encrypted MJKKEY file was saved to:\n{}\n\n"
        "This account is now locked in LibreOffice. Use its existing passphrase when importing or unlocking it."
        .format(saved_path),
    )
    return True


def _export_data_archive(context, frame, client):
    """Export all data, keys only, or contacts only into a ZIP backup."""
    scope = _export_scope_dialog(context, frame)
    if scope is None:
        return False
    default_name = "majik-signature-{}-backup.zip".format(scope)
    path = _choose_export_path(
        context,
        "Export Majik Signature backup",
        "Majik Signature backup archive",
        "*.zip",
        default_name,
        ".zip",
    )
    if not path:
        return False

    result = client.request("data_export", scope=scope, output_path=path)
    _show(
        context,
        frame,
        "Majik Signature data exported",
        "The {} backup was saved to:\n{}\n\n"
        "Keys exported: {}\nContacts exported: {}\n\n{}"
        .format(
            scope,
            result.get("path") or path,
            result.get("accounts_exported", 0),
            result.get("contacts_exported", 0),
            (
                "Exported accounts are now locked in LibreOffice. Unlock them with their existing passphrases."
                if result.get("accounts_exported", 0)
                else "No local key accounts were changed."
            ),
        ),
    )
    return True


def _manager_dialog(context, frame, accounts, selected_fingerprint):
    """Show searchable local keys and their account-management actions."""
    width, height = 390, 276
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Majik Key accounts", width=width, height=height
    )
    add_heading(
        model, "brand", "MAJIK KEY ACCOUNT MANAGER",
        12, 8, 366, 15, color=BRAND_ORANGE,
    )
    add_description(
        model, "subtitle",
        "Manage your keys and export portable backups of keys and trusted contacts.",
        12, 26, 366, 12, color=INK,
    )
    add_heading(
        model, "selected_name", "SELECTED KEY  ·  No key selected",
        12, 42, 366, 12, color=BRAND_ORANGE,
    )
    initial_index = next(
        (
            index for index, account in enumerate(accounts)
            if account.get("fingerprint") == selected_fingerprint
        ),
        0 if accounts else -1,
    )
    searchable = add_searchable_list(
        model,
        "accounts",
        accounts,
        _account_label,
        12, 57, 84, 366,
        list_height=76,
        max_visible_items=4,
        search_name="account_search",
        no_results_name="account_no_results",
        help_text="Search key names, fingerprints, or key identifiers.",
        no_results_text="No keys match this search. Try a name or a different fingerprint/key fragment.",
        name_fields=("label", "name", "account_name"),
        key_fields=(
            "fingerprint", "id", "account_id", "public_key_fingerprint",
            "available_keys",
        ),
        selected_index=initial_index,
    )
    add_description(
        model, "empty",
        "No local accounts yet. Create a new key or import a supported .mjkkey / JSON account.",
        12, 87, 366, 48,
    )
    actions = (
        ("create", "Create Key", 12, 166, 52),
        ("restore", "Enter Phrase", 68, 166, 60),
        ("import", "Import…", 132, 166, 46),
        ("select", "Select", 182, 166, 42),
        ("rename", "Rename", 228, 166, 58),
        ("refresh", "Refresh", 292, 166, 56),
        ("unlock", "Unlock", 12, 192, 46),
        ("lock", "Lock", 12, 192, 46),
        ("export_key", "Export Key", 62, 192, 70),
        ("delete", "Delete Key", 136, 192, 66),
        ("delete_all", "Delete All Keys", 206, 192, 86),
        ("export_data", "Export Data…", 298, 192, 80),
    )
    state = {"action": "close"}
    requires_account = {"select", "unlock", "lock", "delete", "rename", "export_key"}
    for name, label, x, y, button_width in actions:
        enabled = bool(accounts) if name in requires_account or name == "delete_all" else True
        add_button(
            model, name, label, x, y, button_width, 18,
            variant="primary" if name in ("create", "import") else "secondary",
            enabled=enabled,
        )
    add_description(
        model, "uninstall_note",
        "Export a backup before moving to another device or removing this installation.",
        12, 218, 366, 25,
    )
    add_button(
        model, "close", "Done", 322, 248, 56, 18,
        variant="primary", default=True,
    )

    _activate_dialog(dialog, model, toolkit, parent)
    selected_name_control = dialog.getControl("selected_name")
    unlock_control = dialog.getControl("unlock")
    lock_control = dialog.getControl("lock")

    def sync_selection():
        account = searchable.selected_record()
        if account is None:
            selected_name_control.setText("SELECTED KEY  ·  No key selected")
            unlock_control.setVisible(False)
            lock_control.setVisible(False)
            return
        label = str(account.get("label") or "Majik Key")
        fingerprint = str(account.get("fingerprint") or "")
        selected_name_control.setText(
            "SELECTED KEY  ·  {}  ·  {}".format(label, fingerprint[:18])
        )
        is_locked = bool(account.get("locked"))
        unlock_control.setVisible(is_locked)
        lock_control.setVisible(not is_locked)

    searchable.attach(dialog, on_change=sync_selection)
    dialog.getControl("empty").setVisible(not accounts)
    if accounts:
        sync_selection()
    else:
        unlock_control.setVisible(False)
        lock_control.setVisible(False)

    for name, _, _, _, _ in actions:
        if name == "close":
            callback = lambda: state.update(action="close")
        else:
            callback = lambda selected_action=name: state.update(action=selected_action)
        dialog.getControl(name).addActionListener(
            _listener(dialog, callback, context, frame, "account manager {}".format(name))
        )
    dialog.getControl("close").addActionListener(
        _listener(dialog, lambda: state.update(action="close"), context, frame, "account manager close")
    )
    log_diagnostic("ui.account_manager.execute.begin account_count={}".format(len(accounts)))
    execute_result = dialog.execute()
    log_diagnostic(
        "ui.account_manager.execute.complete result={} action={}".format(
            execute_result, state["action"]
        )
    )
    selected_index = searchable.selected_source_index()
    dialog.dispose()
    log_diagnostic(
        "ui.account_manager.result action={} selected_index={}".format(
            state["action"], selected_index
        )
    )
    return state["action"], selected_index


def open_account_manager(context, frame, client):
    """Run the account manager loop using the persistent Rust bridge session."""
    log_diagnostic("account.manager.open")
    while True:
        result = client.request("account_list")
        accounts = result.get("accounts") or []
        selected = result.get("selected_fingerprint")
        log_diagnostic(
            "bridge.account_list.complete account_count={} selected_available={}".format(
                len(accounts), bool(selected)
            )
        )
        action, selected_index = _manager_dialog(context, frame, accounts, selected)
        log_diagnostic(
            "account.manager.action action={} selected_index={}".format(action, selected_index)
        )
        if action in ("close", None):
            return

        if action == "delete_all":
            if not accounts:
                continue
            if not _confirm_typed_phrase(
                context, frame, "Delete All Majik Keys", "DELETE ALL MY KEYS",
                "Deletes all local encrypted accounts, locked or unlocked. Exported .mjkkey files "
                "and external backups are kept.",
            ):
                continue
            removed = 0
            failed = 0
            for item in list(accounts):
                fingerprint = item.get("fingerprint")
                if not fingerprint:
                    failed += 1
                    continue
                try:
                    client.request("account_remove", fingerprint=fingerprint)
                    removed += 1
                except BridgeError as error:
                    failed += 1
                    log_exception("account.bulk_delete.item_failed", error)
            log_diagnostic(
                "account.bulk_delete.complete removed={} failed={}".format(removed, failed)
            )
            if failed:
                _show(
                    context, frame, "Some keys could not be deleted",
                    "{} account(s) removed; {} account(s) could not be removed. "
                    "Refresh the list and retry for any remaining accounts.".format(removed, failed),
                )
            else:
                _show(
                    context, frame, "All Majik Keys deleted",
                    "All {} local encrypted account record(s) were removed. Exported files, "
                    "recovery phrases, backups, and independent trusted-signer records remain.".format(removed),
                )
            continue

        account = accounts[selected_index] if 0 <= selected_index < len(accounts) else None
        try:
            if action == "export_data":
                try:
                    _export_data_archive(context, frame, client)
                except BridgeError:
                    raise
                except Exception as error:
                    log_exception("account.manager.data_export_failed", error)
                    _show(context, frame, "Could not export data", str(error))
                continue
            if action == "refresh":
                continue
            if action == "create":
                log_diagnostic("account.manager.create.dispatch")
                created = _create_account(context, frame, client)
                log_diagnostic("account.manager.create.complete created={}".format(created))
                continue
            if action == "restore":
                _restore_phrase(context, frame, client)
                continue
            if action == "import":
                log_diagnostic("account.manager.import.dispatch")
                imported = _import_account(context, frame, client)
                log_diagnostic("account.manager.import.complete imported={}".format(imported))
                continue
            if action in ("select", "unlock", "lock", "delete", "rename", "export_key") and account is None:
                _show(context, frame, "Select an account", "Choose an account from the list first.")
                continue
            fingerprint = account.get("fingerprint")
            if action == "export_key":
                try:
                    _export_selected_key(context, frame, client, account)
                except BridgeError:
                    raise
                except Exception as error:
                    log_exception("account.manager.single_key_export_failed", error)
                    _show(context, frame, "Could not export Majik Key", str(error))
            elif action == "rename":
                current_label = str(account.get("label") or "")
                values = _form(
                    context, frame, "Rename Majik Key",
                    [("label", "New key name", False, current_label)],
                    width=230,
                    instructions="Change the display name shown in the account manager.",
                )
                if values is None:
                    continue
                new_label = values.get("label", "").strip()
                values.clear()
                if not new_label:
                    _show(context, frame, "Key name required", "Enter a non-empty name for this key.")
                    continue
                if len(new_label) > 256:
                    _show(context, frame, "Key name is too long", "Key names must be 256 characters or fewer.")
                    continue
                renamed = client.request(
                    "account_rename", fingerprint=fingerprint, label=new_label
                ).get("account", {})
                _show(context, frame, "Majik Key renamed",
                    "The key is now named: {}".format(renamed.get("label") or new_label))
            elif action == "select":
                client.request("account_select", fingerprint=fingerprint)
                readiness = client.request("account_readiness", fingerprint=fingerprint).get("account", {})
                missing = readiness.get("missing_hybrid_signing_keys") or []
                state = "Unlocked" if not readiness.get("locked") else "Locked"
                status = "Default hybrid key profile is ready." if not missing else (
                    "Missing required key material: " + ", ".join(missing)
                )
                _show(context, frame, "Account selected", "{}. {}".format(state, status))
            elif action == "unlock":
                if not account.get("locked"):
                    _show(context, frame, "Account already unlocked", "This account is already unlocked in the current bridge session.")
                    continue
                values = _form(
                    context, frame, "Unlock Majik Key",
                    [("passphrase", "Existing account passphrase", True, "")],
                    instructions="Enter the passphrase that already protects this account.",
                )
                if values is None:
                    continue
                passphrase = values["passphrase"]
                try:
                    unlocked = client.request(
                        "account_unlock", fingerprint=fingerprint, passphrase=passphrase
                    ).get("account", {})
                finally:
                    passphrase = ""
                    values.clear()
                missing = unlocked.get("missing_hybrid_signing_keys") or []
                message = "Account unlocked in memory."
                if missing:
                    message += " Required hybrid keys missing: " + ", ".join(missing) + "."
                elif unlocked.get("can_sign_with_default_hybrid_profile"):
                    message += " Default hybrid key readiness is satisfied."
                _show(context, frame, "Majik Key unlocked", message)
            elif action == "delete":
                if not _confirm_typed_phrase(
                    context, frame, "Delete Majik Key", "DELETE MY KEY",
                    "Deletes this local encrypted account, locked or unlocked. Exported .mjkkey files "
                    "and external backups are kept.",
                ):
                    continue
                client.request("account_remove", fingerprint=fingerprint)
                _show(
                    context, frame, "Majik Key removed",
                    "The encrypted local account record was removed from this device. "
                    "Exports, recovery phrases, other backups, and independent trusted-signer "
                    "records remain.",
                )
            elif action == "lock":
                if account.get("locked"):
                    _show(context, frame, "Account already locked", "This account is already locked.")
                    continue
                client.request("account_lock", fingerprint=fingerprint)
                _show(context, frame, "Majik Key locked", "The account's in-memory secret material has been locked.")
        except BridgeError as error:
            code = stable_error_code("bridge", error.code)
            log_exception("error code={} operation=ManageKeys".format(code), error)
            open_error(
                context, frame, "Majik Key operation failed", code,
                error.message,
                "Subsystem: local Rust bridge\n"
                "Operation: ManageKeys\n"
                "Bridge response code: {}\n"
                "The account manager sends requests to the bundled Rust helper "
                "through the local JSONL bridge.".format(error.code),
            )



def select_account_for_document_action(context, frame, client, selected_fingerprint=None):
    """Open onboarding when needed, then select a local account for Sign or Seal."""
    listing = client.request("account_list")
    accounts = list(listing.get("accounts") or [])
    if not accounts:
        log_diagnostic("account.document_action.onboarding_required")
        open_account_manager(context, frame, client)
        listing = client.request("account_list")
        accounts = list(listing.get("accounts") or [])

    if not accounts:
        log_diagnostic("account.document_action.onboarding_cancelled")
        return None, None

    fingerprint = selected_fingerprint or listing.get("selected_fingerprint")
    account = next(
        (
            item for item in accounts
            if item.get("fingerprint") == fingerprint
        ),
        None,
    )
    if account is None:
        account = accounts[0]
        fingerprint = account.get("fingerprint")

    if not fingerprint:
        log_diagnostic("account.document_action.no_selectable_fingerprint")
        return None, None

    client.request("account_select", fingerprint=fingerprint)
    log_diagnostic(
        "account.document_action.account_selected fingerprint={!r}".format(fingerprint)
    )
    return fingerprint, account

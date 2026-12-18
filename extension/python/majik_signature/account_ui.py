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
    _DIALOG_LAYOUT_SCALES,
    _insert_list_items,
    _show,
    open_error,
)
from .uno_helpers import log_diagnostic, log_exception, stable_error_code


from .ui_components import (
    WizardShell, add_button, add_description, add_dropdown, add_heading,
    add_searchable_list, add_title,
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


def _show_key_success(context, frame, title, message):
    """Show a completed key operation after encrypted database persistence."""
    _show(context, frame, title, message)




_MNEMONIC_LANGUAGE_LABELS = {
    "en": "English",
    "fr": "French",
    "es": "Spanish",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "czech": "Czech",
    "pt": "Portuguese",
    "zh-cn": "Chinese (Simplified)",
    "zh-tw": "Chinese (Traditional)",
}


def _wizard_action_listener(callback, operation="account wizard action"):
    """Keep navigation inside the same modal instead of ending the dialog."""
    import unohelper
    from com.sun.star.awt import XActionListener

    class WizardActionListener(unohelper.Base, XActionListener):
        def actionPerformed(self, event):
            try:
                callback()
            except Exception as error:
                log_exception("ui.{} failed".format(operation.replace(" ", "_")), error)

        def disposing(self, event):
            return None

    return WizardActionListener()


def _wizard_item_listener(callback, operation="account wizard selection"):
    """React to a native dropdown selection without closing the wizard."""
    import unohelper
    from com.sun.star.awt import XItemListener

    class WizardItemListener(unohelper.Base, XItemListener):
        def itemStateChanged(self, event):
            try:
                callback()
            except Exception as error:
                log_exception("ui.{} failed".format(operation.replace(" ", "_")), error)

        def disposing(self, event):
            return None

    return WizardItemListener()


def _signing_algorithm_strength(algorithm_id):
    """Return friendly security labels aligned with the webapp's algorithm metadata."""
    if algorithm_id == "classic:ed25519":
        return "Classical · Strong"
    if algorithm_id == "pq:ml-dsa-44":
        return "NIST Category 2 · Strong"
    if algorithm_id in (
        "pq:ml-dsa-65",
        "pq:slh-dsa-sha2-192s", "pq:slh-dsa-sha2-192f",
        "pq:slh-dsa-shake-192s", "pq:slh-dsa-shake-192f",
    ):
        return "NIST Category 3 · Very strong"
    if algorithm_id in (
        "pq:ml-dsa-87",
        "pq:slh-dsa-sha2-256s", "pq:slh-dsa-sha2-256f",
        "pq:slh-dsa-shake-256s", "pq:slh-dsa-shake-256f",
    ):
        return "NIST Category 5 · Very strong"
    if algorithm_id in (
        "pq:slh-dsa-sha2-128s", "pq:slh-dsa-sha2-128f",
        "pq:slh-dsa-shake-128s", "pq:slh-dsa-shake-128f",
    ):
        return "NIST Category 1 · Strong"
    if algorithm_id.startswith("pq:falcon-"):
        return "Experimental · Post-quantum"
    return "Registered signing algorithm"


def _signing_algorithm_help(algorithm):
    algorithm_id = str(algorithm.get("id") or "")
    name = str(algorithm.get("name") or algorithm_id)
    standard = str(algorithm.get("standard") or "Registered signature algorithm")
    strength = _signing_algorithm_strength(algorithm_id)
    return "{} · {} · {}".format(name, standard, strength)


def _signing_profile_catalog(capabilities):
    algorithms = [
        item for item in (capabilities.get("supported_signing_algorithms") or [])
        if isinstance(item, dict)
        and str(item.get("id") or "").startswith(("classic:", "pq:"))
    ]
    profiles = [
        item for item in (capabilities.get("signature_profiles") or [])
        if isinstance(item, dict) and item.get("id") and item.get("algorithms")
    ]
    return algorithms, profiles


def _has_optional_signing_algorithms(algorithms):
    """Whether the catalog contains selectable signing algorithms beyond the core pair."""
    core = {"classic:ed25519", "pq:ml-dsa-87"}
    return any(
        str(item.get("id") or "") not in core
        for item in (algorithms or ())
        if isinstance(item, dict)
    )


def _account_profile_page_geometry(custom, algorithms_bottom):
    """Return compact AppFont geometry with a tighter custom-page footer."""
    if custom:
        content_bottom = int(algorithms_bottom) + 30
        footer_y = content_bottom + 16
    else:
        content_bottom = 186
        footer_y = content_bottom + 40
    return 600, footer_y + 40, footer_y


def _selected_profile_algorithms(profile_id, profiles, custom_controls=None):
    if profile_id == "custom":
        selected = ["classic:ed25519", "pq:ml-dsa-87"]
        for algorithm_id, control_name in (custom_controls or {}).items():
            try:
                if int(control_name.getState()) == 1:
                    selected.append(algorithm_id)
            except Exception:
                continue
        return list(dict.fromkeys(selected))
    for profile in profiles:
        if profile.get("id") == profile_id:
            return list(dict.fromkeys(str(item) for item in profile.get("algorithms") or []))
    return ["classic:ed25519", "pq:ml-dsa-87"]


def _custom_profile_controls_visible(page, profile_id):
    """Show custom algorithm choices only on the signing-key page in custom mode."""
    return int(page) == 1 and str(profile_id) == "custom"


def _build_signing_algorithm_checkboxes(
    model, algorithms, x=14, y=214, column_width=192, row_height=12, columns=3
):
    """Add dense, readable checkbox choices grouped by security category."""
    core = {"classic:ed25519", "pq:ml-dsa-87"}
    optional = [
        item for item in algorithms
        if str(item.get("id") or "") not in core
    ]
    groups = {}
    group_order = [
        "NIST Category 1 · Strong",
        "NIST Category 2 · Strong",
        "NIST Category 3 · Very strong",
        "NIST Category 5 · Very strong",
        "Experimental · Post-quantum",
    ]
    for item in optional:
        algorithm_id = str(item.get("id") or "")
        strength = _signing_algorithm_strength(algorithm_id)
        if strength not in groups:
            groups[strength] = []
        groups[strength].append(item)

    controls = {}
    heading_controls = []
    columns = max(1, int(columns))
    y_cursor = y
    for strength in group_order:
        items = groups.get(strength) or []
        if not items:
            continue
        heading_name = "algorithm_group_{}".format(len(controls))
        add_heading(
            model,
            heading_name,
            "POST-QUANTUM  ·  {}".format(strength.upper()),
            x, y_cursor, column_width * columns, 10,
            color=MUTED_INK,
            font=_font_descriptor(9, True),
        )
        heading_controls.append(heading_name)
        y_cursor += 10
        for index, item in enumerate(items):
            algorithm_id = str(item.get("id") or "")
            name = str(item.get("name") or algorithm_id)
            control_name = "algorithm_" + algorithm_id.replace(":", "_").replace("-", "_")
            column = index % columns
            row = index // columns
            control = _add_control(
                model,
                control_name,
                "com.sun.star.awt.UnoControlCheckBoxModel",
                x + column * column_width,
                y_cursor + row * row_height,
                column_width - 6,
                12,
                name,
                State=0,
                TextColor=INK,
                FontDescriptor=_font_descriptor(9, False),
                HelpText=_signing_algorithm_help(item),
            )
            controls[algorithm_id] = control_name
        y_cursor += ((len(items) + columns - 1) // columns) * row_height + 1
    return controls, tuple(heading_controls), y_cursor


def _create_account(context, frame, client):
    """Create a Majik Key through Setup → Signing Keys → Recovery Phrase → Confirm."""
    log_diagnostic("account.create.wizard.begin")
    capabilities = client.request("capabilities")
    algorithms, profiles = _signing_profile_catalog(capabilities)
    if not profiles:
        raise BridgeError(
            "signing_profiles_unavailable",
            "The Rust bridge did not return the supported signing-profile presets.",
        )
    languages = [
        str(code) for code in (capabilities.get("supported_mnemonic_languages") or ["en"])
        if str(code) in _MNEMONIC_LANGUAGE_LABELS
    ] or ["en"]
    language_labels = [_MNEMONIC_LANGUAGE_LABELS[code] for code in languages]
    word_counts = ["12 words", "24 words"]
    custom_profile_available = _has_optional_signing_algorithms(algorithms)
    profile_ids = [str(item.get("id")) for item in profiles]
    profile_labels = [str(item.get("label") or item.get("id")) for item in profiles]
    if custom_profile_available:
        profile_ids.append("custom")
        profile_labels.append("Custom signing mix")

    width, initial_height = 600, 350
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Create a new Majik Key", width=width, height=initial_height
    )
    add_heading(model, "brand", "MAJIK KEY  ·  CREATE ACCOUNT", 12, 8, 576, 15, color=BRAND_ORANGE)
    add_heading(model, "step", "STEP 1 OF 4  ·  ACCOUNT SETUP", 12, 27, 576, 16)

    add_description(
        model, "setup_intro",
        "Choose a name, vault passphrase, recovery phrase length, and mnemonic language.",
        12, 50, 576, 30,
    )
    add_heading(model, "label_title", "ACCOUNT NAME", 12, 88, 276, 12, color=MUTED_INK)
    _add_control(
        model, "label", "com.sun.star.awt.UnoControlEditModel",
        12, 103, 276, 22, Text="", Border=1,
    )
    add_heading(model, "passphrase_title", "NEW VAULT PASSPHRASE", 304, 88, 272, 12, color=MUTED_INK)
    _add_control(
        model, "passphrase", "com.sun.star.awt.UnoControlEditModel",
        304, 103, 272, 22, Text="", Border=1, EchoChar=9679,
    )
    add_heading(model, "confirm_title", "CONFIRM PASSPHRASE", 304, 137, 272, 12, color=MUTED_INK)
    _add_control(
        model, "confirm", "com.sun.star.awt.UnoControlEditModel",
        304, 152, 272, 22, Text="", Border=1, EchoChar=9679,
    )
    add_heading(model, "word_count_title", "RECOVERY PHRASE LENGTH", 12, 137, 276, 12, color=MUTED_INK)
    add_dropdown(
        model, "word_count", word_counts, 12, 152, 132, 24,
        selected_index=0, max_visible_items=2,
        help_text="Only 12-word and 24-word recovery phrases are supported.",
    )
    add_heading(model, "language_title", "MNEMONIC LANGUAGE", 12, 190, 276, 12, color=MUTED_INK)
    add_dropdown(
        model, "language", language_labels, 12, 205, 276, 24,
        selected_index=0, max_visible_items=len(language_labels),
        help_text="The selected language is used to generate and validate the recovery phrase.",
    )
    add_description(
        model, "setup_note",
        "Your recovery phrase is generated locally by the Rust bridge. It is never stored in the account database.",
        12, 245, 576, 34,
    )

    add_description(
        model, "keys_intro",
        (
            "Choose a recommended signing setup or build a custom mix. The account's core signing keys (Ed25519 and ML-DSA-87) are always included."
            if custom_profile_available else
            "Choose a recommended signing setup. Only the account's core signing algorithms are available in this build."
        ),
        12, 50, 576, 36,
    )
    add_heading(model, "profile_title", "SIGNING PROFILE", 12, 90, 576, 12, color=MUTED_INK)
    add_dropdown(
        model, "profile_preset", profile_labels, 12, 105, 576, 24,
        selected_index=0, max_visible_items=6,
        help_text=(
            "Presets add the signing algorithms required by that profile. Custom lets you select optional post-quantum signing algorithms."
            if custom_profile_available else
            "Choose a signing profile using the core signing algorithms available on this build."
        ),
    )
    add_description(model, "profile_description", str(profiles[0].get("description") or ""), 12, 135, 576, 28)
    add_description(
        model, "core_keys_note",
        "Always included for compatibility: Ed25519 (classical) and ML-DSA-87 (post-quantum).",
        12, 166, 576, 20,
        color=MUTED_INK,
    )
    algorithm_controls, algorithm_heading_controls, algorithms_bottom = _build_signing_algorithm_checkboxes(
        model, algorithms, x=12, y=190, column_width=192, row_height=12, columns=3
    )
    add_description(
        model, "keys_note",
        "Custom choices are combined with the two core signing algorithms. ML-KEM and Web3 wallet options are not selectable.",
        12, algorithms_bottom + 2, 576, 28,
    )

    add_description(
        model, "phrase_warning",
        "Keep these words private and offline. Anyone who obtains the phrase can recover your account.",
        12, 50, 576, 32,
    )
    add_heading(model, "phrase_title", "YOUR RECOVERY PHRASE", 12, 88, 576, 14, color=BRAND_ORANGE)
    _add_control(
        model, "phrase", "com.sun.star.awt.UnoControlEditModel",
        12, 107, 576, 90,
        Text="••••••••••••••••••••••••",
        ReadOnly=True, MultiLine=True, Border=1, HScroll=False, VScroll=True,
    )
    add_button(model, "reveal", "Reveal phrase", 12, 207, 112, 22, variant="secondary")
    add_button(
        model, "regenerate", "Generate another phrase", 132, 207, 170, 22,
        variant="secondary",
        help_text="Generate a completely new recovery phrase. You can repeat this as many times as needed.",
    )
    _add_control(
        model, "saved_confirmed", "com.sun.star.awt.UnoControlCheckBoxModel",
        12, 244, 576, 22,
        "I have saved these words somewhere safe and offline.",
        State=0, TextColor=INK,
    )

    add_description(
        model, "confirm_intro",
        "Enter the three requested words exactly as shown in your saved recovery phrase.",
        12, 50, 576, 30,
    )
    challenge_controls = {}
    challenge_positions = [1, 5, 9]
    for index, position in enumerate(challenge_positions):
        y = 96 + index * 54
        add_heading(
            model, "challenge_label_{}".format(index),
            "RECOVERY WORD  #{}".format(position), 12, y, 276, 12, color=MUTED_INK,
        )
        _add_control(
            model, "challenge_{}".format(index),
            "com.sun.star.awt.UnoControlEditModel",
            12, y + 15, 276, 23, Text="", Border=1,
        )
        challenge_controls[index] = "challenge_{}".format(index)

    add_description(model, "wizard_error", "", 12, 287, 576, 30, color=BRAND_ORANGE)
    add_button(model, "back", "Back", 12, 310, 78, 22, variant="secondary", enabled=True)
    add_button(model, "next", "Continue", 426, 310, 88, 22, variant="primary")
    add_button(model, "finish", "Create key", 416, 310, 98, 22, variant="primary", default=True)
    add_button(model, "cancel", "Cancel", 526, 310, 62, 22, variant="secondary")

    _activate_dialog(dialog, model, toolkit, parent)
    layout_scale = float(_DIALOG_LAYOUT_SCALES.get(id(model), 1.0))
    shell = WizardShell(dialog, toolkit, parent, layout_scale)
    state = {
        "page": 0,
        "mnemonic": "",
        "revealed": False,
        "saved_confirmed": False,
        "challenge_positions": [],
        "action": "cancel",
        "created": False,
    }
    listeners = []

    page_controls = {
        0: (
            "setup_intro", "label_title", "label", "passphrase_title", "passphrase",
            "confirm_title", "confirm", "word_count_title", "word_count",
            "language_title", "language", "setup_note",
        ),
        1: (
            "keys_intro", "profile_title", "profile_preset", "profile_description",
            "core_keys_note", "keys_note",
        ),
        2: (
            "phrase_warning", "phrase_title", "phrase", "reveal", "regenerate",
            "saved_confirmed",
        ),
        3: (
            "confirm_intro", "challenge_label_0", "challenge_0",
            "challenge_label_1", "challenge_1", "challenge_label_2", "challenge_2",
            "wizard_error",
        ),
    }
    custom_controls = tuple(algorithm_controls.values()) + algorithm_heading_controls

    def selected_language():
        index = int(dialog.getControl("language").getSelectedItemPos())
        return languages[index] if 0 <= index < len(languages) else "en"

    def selected_word_count():
        index = int(dialog.getControl("word_count").getSelectedItemPos())
        return 24 if index == 1 else 12

    def selected_profile_id():
        index = int(dialog.getControl("profile_preset").getSelectedItemPos())
        return profile_ids[index] if 0 <= index < len(profile_ids) else "hybrid-standard"

    def update_profile_controls():
        profile_id = selected_profile_id()
        custom = profile_id == "custom"
        show_custom = _custom_profile_controls_visible(state["page"], profile_id)
        for control_name in custom_controls:
            dialog.getControl(control_name).setVisible(show_custom)
        if profile_id != "custom":
            profile = next((item for item in profiles if item.get("id") == profile_id), profiles[0])
            dialog.getControl("profile_description").setText(str(profile.get("description") or ""))
        else:
            dialog.getControl("profile_description").setText(
                "Select additional post-quantum signature algorithms. Core signing algorithms remain included."
            )
        dialog.getControl("keys_note").setVisible(show_custom)

    def generate_mnemonic():
        generated = client.request(
            "mnemonic_generate",
            word_count=selected_word_count(),
            language=selected_language(),
        )
        mnemonic = str(generated.get("mnemonic") or "").strip()
        generated.clear()
        if len(mnemonic.split()) != selected_word_count():
            raise BridgeError(
                "invalid_mnemonic_response",
                "The bridge did not return the requested recovery phrase length.",
            )
        state["mnemonic"] = mnemonic
        state["revealed"] = False
        state["saved_confirmed"] = False
        dialog.getControl("saved_confirmed").setState(0)
        dialog.getControl("phrase").setText("••••••••••••••••••••••••")
        dialog.getControl("reveal").setLabel("Reveal phrase")
        positions = choose_confirmation_positions(mnemonic.split())
        state["challenge_positions"] = positions
        for index, position in enumerate(positions):
            dialog.getControl("challenge_label_{}".format(index)).setText(
                "RECOVERY WORD  #{}".format(position)
            )
            dialog.getControl("challenge_{}".format(index)).setText("")
        log_diagnostic(
            "account.create.mnemonic_generated word_count={} language={}".format(
                selected_word_count(), selected_language()
            )
        )

    def update_phrase_display():
        if state["revealed"]:
            dialog.getControl("phrase").setText(state["mnemonic"])
            dialog.getControl("reveal").setLabel("Hide phrase")
        else:
            count = len(state["mnemonic"].split()) if state["mnemonic"] else 24
            dialog.getControl("phrase").setText("  ".join(["••••••"] * count))
            dialog.getControl("reveal").setLabel("Reveal phrase")

    def update_page():
        page = state["page"]
        titles = (
            "STEP 1 OF 4  ·  ACCOUNT SETUP",
            "STEP 2 OF 4  ·  SIGNING KEYS",
            "STEP 3 OF 4  ·  RECOVERY PHRASE",
            "STEP 4 OF 4  ·  CONFIRM",
        )
        dialog.getControl("step").setText(titles[page])
        for names in page_controls.values():
            for name in names:
                dialog.getControl(name).setVisible(False)
        for name in page_controls[page]:
            dialog.getControl(name).setVisible(True)
        dialog.getControl("wizard_error").setVisible(False)
        for name in custom_controls:
            dialog.getControl(name).setVisible(False)
        dialog.getControl("back").setVisible(page > 0)
        dialog.getControl("next").setVisible(page < 3)
        dialog.getControl("finish").setVisible(page == 3)
        dialog.getControl("cancel").setVisible(True)
        next_labels = {
            0: "Choose signing keys",
            1: "Generate",
            2: "Confirm recovery phrase",
        }
        if page < 3:
            dialog.getControl("next").setLabel(next_labels[page])
        if page == 1:
            update_profile_controls()
        if page == 2:
            update_phrase_display()
        if page == 1:
            geometry = _account_profile_page_geometry(
                selected_profile_id() == "custom", algorithms_bottom
            )
        else:
            geometry = {
                0: (600, 350, 310),
                2: (600, 340, 290),
                3: (600, 350, 310),
            }[page]
        width_value, height_value, footer_y = geometry
        bounds = {
            "back": (12, footer_y, 78, 22),
            "next": (426, footer_y, 88, 22),
            "finish": (416, footer_y, 98, 22),
            "cancel": (526, footer_y, 62, 22),
            "wizard_error": (12, footer_y - 32, 576, 26),
        }
        shell.set_page_geometry(width_value, height_value, bounds)

    def show_error(message):
        control = dialog.getControl("wizard_error")
        control.setText(str(message)[:500])
        control.setVisible(True)

    def go_next():
        page = state["page"]
        if page == 0:
            label = dialog.getControl("label").getText().strip()
            passphrase = dialog.getControl("passphrase").getText()
            confirmation = dialog.getControl("confirm").getText()
            if not label:
                show_error("Enter a name for this Majik Key account.")
                return
            if len(label) > 256:
                show_error("Key names must be 256 characters or fewer.")
                return
            if not passphrase:
                show_error("Enter a non-empty vault passphrase.")
                return
            if passphrase != confirmation:
                show_error("The two passphrase entries must match.")
                return
            state["mnemonic"] = ""
            state["page"] = 1
            update_page()
            return
        if page == 1:
            try:
                selected = _selected_profile_algorithms(
                    selected_profile_id(), profiles,
                    {key: dialog.getControl(name) for key, name in algorithm_controls.items()},
                )
                if not selected or not any(item.startswith("pq:") for item in selected):
                    show_error("A signing profile must include at least one post-quantum signature algorithm.")
                    return
                state["selected_algorithms"] = selected
                generate_mnemonic()
            except BridgeError as error:
                show_error(error.message)
                return
            state["page"] = 2
            update_page()
            return
        if page == 2:
            if not state["saved_confirmed"]:
                show_error("Confirm that you have saved the recovery phrase offline before continuing.")
                return
            state["page"] = 3
            update_page()

    def toggle_reveal():
        state["revealed"] = not state["revealed"]
        update_phrase_display()

    def regenerate():
        try:
            generate_mnemonic()
            show_error("A new recovery phrase has been generated. Save and confirm this new phrase.")
        except BridgeError as error:
            show_error(error.message)

    def saved_state_changed():
        state["saved_confirmed"] = int(dialog.getControl("saved_confirmed").getState()) == 1

    def finish():
        mnemonic = state["mnemonic"]
        words = mnemonic.split()
        positions = state["challenge_positions"]
        answers = [
            dialog.getControl("challenge_{}".format(index)).getText()
            for index in range(3)
        ]
        if not mnemonic or not verify_word_challenge(words, positions, answers):
            show_error("The recovery words do not match. Check each requested position and try again.")
            words.clear()
            answers.clear()
            return
        passphrase = dialog.getControl("passphrase").getText()
        label = dialog.getControl("label").getText().strip()
        try:
            result = client.request(
                "account_create",
                mnemonic=mnemonic,
                passphrase=passphrase,
                label=label or None,
                language=selected_language(),
                keys=state.get("selected_algorithms") or [],
            )
            account = result.get("account") or {}
            fingerprint = account.get("fingerprint") or result.get("fingerprint")
            if fingerprint:
                client.request("account_select", fingerprint=fingerprint)
            state["created"] = True
            state["action"] = "created"
            log_diagnostic(
                "account.create.wizard.complete fingerprint_available={}".format(bool(fingerprint))
            )
            dialog.endExecute()
        except BridgeError as error:
            show_error(error.message)
        finally:
            passphrase = ""
            mnemonic = ""
            words.clear()
            answers.clear()

    callbacks = {
        "back": lambda: (
            state.update(page=max(0, state["page"] - 1)),
            update_page(),
        ),
        "next": go_next,
        "finish": finish,
        "cancel": lambda: (state.update(action="cancel"), dialog.endExecute()),
        "reveal": toggle_reveal,
        "regenerate": regenerate,
    }
    for name, callback in callbacks.items():
        listener = _wizard_action_listener(callback, "account create {}".format(name))
        listeners.append(listener)
        dialog.getControl(name).addActionListener(listener)
    saved_listener = _wizard_item_listener(saved_state_changed, "account create saved phrase")
    listeners.append(saved_listener)
    dialog.getControl("saved_confirmed").addItemListener(saved_listener)
    profile_listener = _wizard_item_listener(update_page, "account create profile")
    listeners.append(profile_listener)
    dialog.getControl("profile_preset").addItemListener(profile_listener)

    try:
        update_page()
        log_diagnostic("account.create.wizard.execute.begin")
        dialog.execute()
    finally:
        for name in ("passphrase", "confirm", "phrase", "challenge_0", "challenge_1", "challenge_2"):
            try:
                dialog.getControl(name).setText("")
            except Exception:
                pass
        state["mnemonic"] = ""
        listeners.clear()
        dialog.dispose()

    if state["created"]:
        _show_key_success(
            context, frame, "Majik Key created",
            "Your key was saved to the encrypted local database. Your recovery phrase is not stored by this extension.",
        )
        return True
    return False


def _restore_phrase(context, frame, client):
    """Compatibility entry point; the import wizard owns manual recovery now."""
    return _import_account(context, frame, client, force_manual=True)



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


def _import_account(context, frame, client, force_manual=False):
    """Import a backup or manually supplied recovery phrase through a three-step wizard."""
    log_diagnostic("account.import.wizard.begin")
    capabilities = client.request("capabilities")
    algorithms, profiles = _signing_profile_catalog(capabilities)
    if not profiles:
        raise BridgeError(
            "signing_profiles_unavailable",
            "The Rust bridge did not return the supported signing-profile presets.",
        )
    languages = [
        str(code) for code in (capabilities.get("supported_mnemonic_languages") or ["en"])
        if str(code) in _MNEMONIC_LANGUAGE_LABELS
    ] or ["en"]
    language_labels = [_MNEMONIC_LANGUAGE_LABELS[code] for code in languages]
    modes = ["Backup file", "Recovery phrase"]
    custom_profile_available = _has_optional_signing_algorithms(algorithms)
    profile_ids = [str(item.get("id")) for item in profiles]
    profile_labels = [str(item.get("label") or item.get("id")) for item in profiles]
    if custom_profile_available:
        profile_ids.append("custom")
        profile_labels.append("Custom signing mix")

    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Import a Majik Key", width=600, height=350
    )
    add_heading(model, "brand", "MAJIK KEY  ·  IMPORT ACCOUNT", 12, 8, 576, 15, color=BRAND_ORANGE)
    add_heading(model, "step", "STEP 1 OF 3  ·  CHOOSE SOURCE", 12, 27, 576, 16)

    add_description(
        model, "source_intro",
        "Restore from a supported backup file or enter an existing recovery phrase manually.",
        12, 50, 576, 28,
    )
    add_heading(model, "source_mode_title", "IMPORT SOURCE", 12, 88, 576, 12, color=MUTED_INK)
    add_dropdown(
        model, "source_mode", modes, 12, 103, 240, 24,
        selected_index=1 if force_manual else 0, max_visible_items=2,
    )
    add_button(
        model, "choose_file", "Choose backup file…", 12, 140, 170, 24,
        variant="secondary",
    )
    add_description(model, "file_status", "No backup file selected.", 194, 140, 394, 34)
    add_heading(model, "phrase_title", "RECOVERY PHRASE", 12, 134, 576, 12, color=MUTED_INK)
    _add_control(
        model, "mnemonic", "com.sun.star.awt.UnoControlEditModel",
        12, 149, 576, 78, Text="", Border=1, MultiLine=True,
        HScroll=False, VScroll=True,
        HelpText="Enter the existing 12-word or 24-word recovery phrase in order.",
    )
    add_heading(model, "language_title", "MNEMONIC LANGUAGE", 12, 238, 576, 12, color=MUTED_INK)
    add_dropdown(
        model, "language", language_labels, 12, 253, 260, 24,
        selected_index=0, max_visible_items=len(language_labels),
        help_text="Select the wordlist language used by the recovery phrase or backup.",
    )
    add_description(
        model, "source_note",
        "Encrypted .mjkkey and account backups retain their existing passphrase. Mnemonic backups are protected with a new local passphrase.",
        12, 284, 576, 26,
    )

    add_description(
        model, "keys_intro",
        (
            "Choose the signing algorithms to provision when the source is a mnemonic recovery backup. Existing encrypted account imports keep their stored keys unchanged."
            if custom_profile_available else
            "Choose a recommended signing setup. Existing encrypted account imports keep their stored keys unchanged."
        ),
        12, 50, 576, 36,
    )
    add_heading(model, "profile_title", "SIGNING PROFILE", 12, 90, 576, 12, color=MUTED_INK)
    add_dropdown(
        model, "profile_preset", profile_labels, 12, 105, 576, 24,
        selected_index=0, max_visible_items=6,
        help_text=(
            "Presets add supported signing algorithms. Custom lets you select optional post-quantum signatures."
            if custom_profile_available else
            "Choose a signing profile using the core signing algorithms available on this build."
        ),
    )
    add_description(model, "profile_description", str(profiles[0].get("description") or ""), 12, 135, 576, 28)
    add_description(
        model, "core_keys_note",
        "The account's core keys are always included. Only signature algorithms are offered here; ML-KEM and Web3 wallet options are not selectable.",
        12, 166, 576, 20, color=MUTED_INK,
    )
    algorithm_controls, algorithm_heading_controls, algorithms_bottom = _build_signing_algorithm_checkboxes(
        model, algorithms, x=12, y=190, column_width=192, row_height=12, columns=3
    )
    add_description(
        model, "keys_note",
        "Custom choices are added to the core key set. Existing encrypted account files are imported without rebuilding their key material.",
        12, algorithms_bottom + 2, 576, 28,
    )

    add_description(
        model, "account_intro",
        "Choose how this account appears in LibreOffice. A manually entered recovery phrase needs a new vault passphrase.",
        12, 50, 576, 34,
    )
    add_heading(model, "label_title", "ACCOUNT NAME (OPTIONAL)", 12, 94, 576, 12, color=MUTED_INK)
    _add_control(
        model, "label", "com.sun.star.awt.UnoControlEditModel",
        12, 109, 576, 23, Text="", Border=1,
    )
    add_heading(model, "passphrase_title", "NEW VAULT PASSPHRASE", 12, 151, 276, 12, color=MUTED_INK)
    _add_control(
        model, "passphrase", "com.sun.star.awt.UnoControlEditModel",
        12, 166, 276, 23, Text="", Border=1, EchoChar=9679,
    )
    add_heading(model, "confirm_title", "CONFIRM PASSPHRASE", 304, 151, 272, 12, color=MUTED_INK)
    _add_control(
        model, "confirm", "com.sun.star.awt.UnoControlEditModel",
        304, 166, 272, 23, Text="", Border=1, EchoChar=9679,
    )
    add_description(
        model, "file_passphrase_note",
        "For backup files, leave these fields blank. A new passphrase is requested only when the selected backup needs one.",
        12, 203, 576, 36,
    )

    add_description(model, "wizard_error", "", 12, 263, 576, 30, color=BRAND_ORANGE)
    add_button(model, "back", "Back", 12, 310, 78, 22, variant="secondary", enabled=True)
    add_button(model, "next", "Continue", 426, 310, 88, 22, variant="primary")
    add_button(model, "finish", "Import key", 416, 310, 98, 22, variant="primary", default=True)
    add_button(model, "cancel", "Cancel", 526, 310, 62, 22, variant="secondary")

    _activate_dialog(dialog, model, toolkit, parent)
    shell = WizardShell(
        dialog, toolkit, parent, float(_DIALOG_LAYOUT_SCALES.get(id(model), 1.0))
    )
    state = {
        "page": 0,
        "mode": "manual" if force_manual else "file",
        "data": None,
        "selected_algorithms": [],
        "imported": False,
        "action": "cancel",
    }
    listeners = []
    custom_controls = tuple(algorithm_controls.values()) + algorithm_heading_controls
    page_controls = {
        0: (
            "source_intro", "source_mode_title", "source_mode", "choose_file",
            "file_status", "phrase_title", "mnemonic", "language_title",
            "language", "source_note",
        ),
        1: (
            "keys_intro", "profile_title", "profile_preset", "profile_description",
            "core_keys_note", "keys_note",
        ),
        2: (
            "account_intro", "label_title", "label", "passphrase_title",
            "passphrase", "confirm_title", "confirm", "file_passphrase_note",
        ),
    }

    def selected_language():
        index = int(dialog.getControl("language").getSelectedItemPos())
        return languages[index] if 0 <= index < len(languages) else "en"

    def selected_profile_id():
        index = int(dialog.getControl("profile_preset").getSelectedItemPos())
        return profile_ids[index] if 0 <= index < len(profile_ids) else "hybrid-standard"

    def update_source_mode():
        index = int(dialog.getControl("source_mode").getSelectedItemPos())
        state["mode"] = "manual" if index == 1 else "file"
        manual = state["mode"] == "manual"
        dialog.getControl("choose_file").setVisible(state["page"] == 0 and not manual)
        dialog.getControl("file_status").setVisible(state["page"] == 0 and not manual)
        for name in ("phrase_title", "mnemonic", "language_title", "language"):
            dialog.getControl(name).setVisible(state["page"] == 0 and manual)
        if manual:
            if state["data"] is not None:
                for index in range(len(state["data"])):
                    state["data"][index] = 0
                state["data"].clear()
                state["data"] = None
            dialog.getControl("file_status").setText("No backup file selected.")
        else:
            dialog.getControl("mnemonic").setText("")

    def choose_file():
        data = _choose_import_file(context, frame)
        if data is None:
            return
        previous = state.get("data")
        if previous is not None:
            for index in range(len(previous)):
                previous[index] = 0
            previous.clear()
        state["data"] = data
        dialog.getControl("file_status").setText(
            "Backup file selected and ready to import · {} bytes".format(len(data))
        )

    def update_profile_controls():
        profile_id = selected_profile_id()
        custom = profile_id == "custom"
        show_custom = _custom_profile_controls_visible(state["page"], profile_id)
        for control_name in custom_controls:
            dialog.getControl(control_name).setVisible(show_custom)
        if custom:
            dialog.getControl("profile_description").setText(
                "Select optional post-quantum signatures. The account's core signing algorithms remain included."
            )
        else:
            profile = next((item for item in profiles if item.get("id") == profile_id), profiles[0])
            dialog.getControl("profile_description").setText(str(profile.get("description") or ""))
        dialog.getControl("keys_note").setVisible(show_custom)

    def update_page():
        page = state["page"]
        titles = (
            "STEP 1 OF 3  ·  CHOOSE SOURCE",
            "STEP 2 OF 3  ·  SIGNING KEYS",
            "STEP 3 OF 3  ·  ACCOUNT DETAILS",
        )
        dialog.getControl("step").setText(titles[page])
        for names in page_controls.values():
            for name in names:
                dialog.getControl(name).setVisible(False)
        for name in page_controls[page]:
            dialog.getControl(name).setVisible(True)
        dialog.getControl("wizard_error").setVisible(False)
        for name in custom_controls:
            dialog.getControl(name).setVisible(False)
        dialog.getControl("back").setVisible(page > 0)
        dialog.getControl("next").setVisible(page < 2)
        dialog.getControl("finish").setVisible(page == 2)
        dialog.getControl("cancel").setVisible(True)
        if page == 0:
            dialog.getControl("source_mode").setEnable(not force_manual)
            update_source_mode()
        if page == 1:
            update_profile_controls()
        if page == 2:
            manual = state["mode"] == "manual"
            for name in ("passphrase_title", "passphrase", "confirm_title", "confirm"):
                dialog.getControl(name).setVisible(manual)
            dialog.getControl("file_passphrase_note").setVisible(not manual)
        if page == 1:
            geometry = _account_profile_page_geometry(
                selected_profile_id() == "custom", algorithms_bottom
            )
        else:
            geometry = {
                0: (600, 350, 310),
                2: (600, 350, 310),
            }[page]
        width_value, height_value, footer_y = geometry
        shell.set_page_geometry(
            width_value,
            height_value,
            {
                "back": (12, footer_y, 78, 22),
                "next": (426, footer_y, 88, 22),
                "finish": (416, footer_y, 98, 22),
                "cancel": (526, footer_y, 62, 22),
                "wizard_error": (12, footer_y - 32, 576, 26),
            },
        )

    def show_error(message):
        control = dialog.getControl("wizard_error")
        control.setText(str(message)[:500])
        control.setVisible(True)

    def go_next():
        if state["page"] == 0:
            if state["mode"] == "file":
                if state.get("data") is None:
                    show_error("Choose a supported backup file before continuing.")
                    return
            else:
                mnemonic = dialog.getControl("mnemonic").getText().strip()
                words = mnemonic.split()
                if len(words) not in (12, 24):
                    show_error("Enter exactly 12 or 24 recovery words.")
                    return
                state["mnemonic"] = " ".join(words)
            state["page"] = 1
            update_page()
            return
        if state["page"] == 1:
            selected = _selected_profile_algorithms(
                selected_profile_id(), profiles,
                {key: dialog.getControl(name) for key, name in algorithm_controls.items()},
            )
            if not selected or not any(item.startswith("pq:") for item in selected):
                show_error("A signing profile must include at least one post-quantum signature algorithm.")
                return
            state["selected_algorithms"] = selected
            state["page"] = 2
            update_page()

    def finish():
        mode = state["mode"]
        mnemonic = ""
        passphrase = ""
        encoded = ""
        label = dialog.getControl("label").getText().strip() or None
        if label is not None and len(label) > 256:
            show_error("Key names must be 256 characters or fewer.")
            return
        selected_keys = state.get("selected_algorithms") or []
        try:
            if mode == "manual":
                mnemonic = str(state.get("mnemonic") or "").strip()
                passphrase = dialog.getControl("passphrase").getText()
                confirmation = dialog.getControl("confirm").getText()
                if not passphrase:
                    show_error("Enter a new vault passphrase for the recovery phrase.")
                    return
                if passphrase != confirmation:
                    show_error("The two passphrase entries must match.")
                    return
                result = client.request(
                    "account_create",
                    mnemonic=mnemonic,
                    passphrase=passphrase,
                    label=label,
                    language=selected_language(),
                    keys=selected_keys,
                )
            else:
                data = state.get("data")
                if data is None:
                    show_error("Choose a backup file before importing.")
                    return
                encoded = base64.b64encode(data).decode("ascii")
                try:
                    result = client.request(
                        "account_import",
                        data_base64=encoded,
                        label=label,
                        keys=selected_keys,
                    )
                except BridgeRemoteError as error:
                    if error.code != "new_passphrase_required":
                        raise
                    passphrase = _ask_passphrase(
                        context, frame, "Protect recovered account",
                        "This is a mnemonic recovery backup. Choose a new passphrase for the encrypted local account.",
                    )
                    if passphrase is None:
                        return
                    result = client.request(
                        "account_import",
                        data_base64=encoded,
                        new_passphrase=passphrase,
                        label=label,
                        keys=selected_keys,
                    )
                    passphrase = ""
                account = result.get("account") or {}
                fingerprint = account.get("fingerprint")
                if fingerprint:
                    client.request("account_select", fingerprint=fingerprint)
            if mode == "manual":
                account = result.get("account") or {}
                fingerprint = account.get("fingerprint") or result.get("fingerprint")
                if fingerprint:
                    client.request("account_select", fingerprint=fingerprint)
            state["imported"] = True
            state["action"] = "imported"
            log_diagnostic(
                "account.import.wizard.complete mode={} fingerprint_available={}".format(
                    mode, bool(fingerprint)
                )
            )
            dialog.endExecute()
        except BridgeError as error:
            show_error(error.message)
        finally:
            mnemonic = ""
            passphrase = ""
            encoded = ""
            if mode == "manual":
                try:
                    dialog.getControl("passphrase").setText("")
                    dialog.getControl("confirm").setText("")
                except Exception:
                    pass

    callbacks = {
        "back": lambda: (state.update(page=max(0, state["page"] - 1)), update_page()),
        "next": go_next,
        "finish": finish,
        "cancel": lambda: (state.update(action="cancel"), dialog.endExecute()),
        "choose_file": choose_file,
    }
    for name, callback in callbacks.items():
        listener = _wizard_action_listener(callback, "account import {}".format(name))
        listeners.append(listener)
        dialog.getControl(name).addActionListener(listener)
    source_listener = _wizard_item_listener(update_source_mode, "account import source mode")
    profile_listener = _wizard_item_listener(update_page, "account import profile")
    listeners.extend((source_listener, profile_listener))
    dialog.getControl("source_mode").addItemListener(source_listener)
    dialog.getControl("profile_preset").addItemListener(profile_listener)

    try:
        update_page()
        log_diagnostic("account.import.wizard.execute.begin")
        dialog.execute()
    finally:
        for name in ("mnemonic", "passphrase", "confirm"):
            try:
                dialog.getControl(name).setText("")
            except Exception:
                pass
        mnemonic = ""
        passphrase = ""
        encoded = ""
        state["mnemonic"] = ""
        data = state.get("data")
        if data is not None:
            for index in range(len(data)):
                data[index] = 0
            data.clear()
        listeners.clear()
        dialog.dispose()

    if state["imported"]:
        _show_key_success(
            context, frame, "Majik Key imported",
            "The key was imported into the encrypted local database. Existing encrypted account backups retain their original passphrase.",
        )
        return True
    return False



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

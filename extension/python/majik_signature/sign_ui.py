"""Four-stage native UNO wizard for detached Writer signing."""

from datetime import datetime, timedelta, timezone

from .ui import (
    BRAND_ORANGE,
    INK,
    MUTED_INK,
    WARM_SURFACE,
    WHITE,
    _activate_dialog,
    _add_control,
    _create_dialog,
    _font_descriptor,
    _insert_list_items,
    _listener,
)
from .uno_helpers import log_exception

EXPIRATION_PRESETS = (
    ("24h", "24 hours"),
    ("3d", "3 days"),
    ("7d", "7 days"),
    ("14d", "14 days"),
    ("30d", "30 days"),
    ("90d", "90 days"),
    ("6mo", "6 months"),
    ("1y", "1 year"),
    ("3y", "3 years"),
    ("5y", "5 years"),
    ("custom", "Custom date and time"),
)

_DEFAULT_HYBRID_ALGORITHMS = {"classic:ed25519", "pq:ml-dsa-87"}


def eligible_expected_signer_contacts(contacts):
    """Keep contacts that can satisfy the default Ed25519 + ML-DSA-87 profile."""
    eligible = []
    for contact in contacts or []:
        algorithms = set(contact.get("algorithms") or [])
        if _DEFAULT_HYBRID_ALGORITHMS.issubset(algorithms):
            eligible.append(contact)
    return eligible


def _add_months(value, months):
    # Match JavaScript Date.setMonth()/setFullYear() used by the desktop app:
    # overflow days roll forward into the following month instead of clamping.
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    first_of_target_month = value.replace(year=year, month=month, day=1)
    return first_of_target_month + timedelta(days=value.day - 1)


def expiration_to_utc(enabled, preset_id, custom_value="", now=None):
    """Resolve one desktop-style quick preset or a local custom date into UTC ISO 8601."""
    if not enabled:
        return None
    local_now = now or datetime.now().astimezone()
    if local_now.tzinfo is None:
        local_now = local_now.astimezone()

    if preset_id == "24h":
        expiry = local_now + timedelta(hours=24)
    elif preset_id == "3d":
        expiry = local_now + timedelta(days=3)
    elif preset_id == "7d":
        expiry = local_now + timedelta(days=7)
    elif preset_id == "14d":
        expiry = local_now + timedelta(days=14)
    elif preset_id == "30d":
        expiry = local_now + timedelta(days=30)
    elif preset_id == "90d":
        expiry = local_now + timedelta(days=90)
    elif preset_id == "6mo":
        expiry = _add_months(local_now, 6)
    elif preset_id == "1y":
        expiry = _add_months(local_now, 12)
    elif preset_id == "3y":
        expiry = _add_months(local_now, 36)
    elif preset_id == "5y":
        expiry = _add_months(local_now, 60)
    elif preset_id == "custom":
        raw = str(custom_value or "").strip()
        parsed = None
        for pattern in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
            try:
                parsed = datetime.strptime(raw, pattern)
                break
            except ValueError:
                continue
        if parsed is None:
            raise ValueError("Enter a custom expiration as YYYY-MM-DD HH:MM using your local time.")
        expiry = parsed.replace(tzinfo=local_now.tzinfo)
    else:
        raise ValueError("Choose an expiration preset or turn expiration off.")

    if expiry <= local_now:
        raise ValueError("The expiration date and time must be in the future.")
    return expiry.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _live_listener(callback, operation):
    """A non-modal button listener for wizard navigation and inline control updates."""
    import unohelper
    from com.sun.star.awt import XActionListener

    class ActionListener(unohelper.Base, XActionListener):
        def actionPerformed(self, event):
            try:
                callback()
            except Exception as error:
                log_exception("ui.sign_wizard.failure operation={!r}".format(operation), error)

        def disposing(self, event):
            return None

    return ActionListener()


def _live_item_listener(callback, operation):
    """A non-modal UNO item listener for ListBox and CheckBox selection changes."""
    import unohelper
    from com.sun.star.awt import XItemListener

    class ItemListener(unohelper.Base, XItemListener):
        def itemStateChanged(self, event):
            try:
                callback()
            except Exception as error:
                log_exception("ui.sign_wizard_item.failure operation={!r}".format(operation), error)

        def disposing(self, event):
            return None

    return ItemListener()


def _contact_label(contact):
    label = str(contact.get("label") or "Trusted contact")
    fingerprint = str(contact.get("fingerprint") or "")
    return "{}  ·  {}".format(label, fingerprint[:16] or "No fingerprint")


def _selected_positions(control):
    try:
        return [int(index) for index in control.getSelectedItemsPos()]
    except Exception:
        try:
            index = int(control.getSelectedItemPos())
            return [index] if index >= 0 else []
        except Exception:
            return []


def _set_visible(dialog, names, visible):
    for name in names:
        try:
            dialog.getControl(name).setVisible(bool(visible))
        except Exception:
            pass



def _wizard_action_callbacks(state, go_back, go_next, update_expiry_controls):
    """Build every button/item callback used by the Writer signing wizard."""

    def finish():
        state["action"] = "sign"

    def cancel():
        state["action"] = "cancel"

    def manage():
        state["action"] = "manage_contacts"

    def seal_existing():
        state["action"] = "seal_existing"

    return {
        "back": go_back,
        "next": go_next,
        "sign": finish,
        "cancel": cancel,
        "manage_contacts": manage,
        "seal_existing": seal_existing,
        "expiry_enabled": update_expiry_controls,
        "expiry_preset": update_expiry_controls,
    }


def _execute_with_disposal(dialog, callback):
    """Dispose a native dialog even when listener registration or execution fails."""
    try:
        return callback()
    finally:
        dialog.dispose()


def open_sign_wizard(context, frame, document_summary, account, contacts):
    """Run Choose → Configure → Review → Sign and return the signed configuration."""
    contacts = eligible_expected_signer_contacts(contacts)
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Sign Writer document", width=392, height=292
    )
    _add_control(
        model, "brand", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 8, 368, 15, "MAJIK SIGNATURE  ·  DETACHED WRITER SIGNING",
        TextColor=BRAND_ORANGE, FontDescriptor=_font_descriptor(11, True),
    )
    _add_control(
        model, "step", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 27, 368, 16, "STEP 1 OF 4  ·  CHOOSE",
        TextColor=INK, FontDescriptor=_font_descriptor(10, True),
    )

    display_name = str(document_summary.get("title") or "Active Writer document")
    display_path = str(document_summary.get("path") or "Saved local Writer file")
    file_size = document_summary.get("size")
    size_line = "{} bytes".format(file_size) if isinstance(file_size, int) else "Size checked when signing"
    choose_text = (
        "DOCUMENT\n{}\n\nLOCATION\n{}\n\nSIZE\n{}\n\n{}"
    ).format(
        display_name,
        display_path,
        size_line,
        (
            "An adjacent detached envelope already exists. Continue signing to add an authorized expected signer, or seal it when all signers are complete."
            if document_summary.get("has_sidecar") else
            "A byte-identical Signed_ copy will be created with a detached .mjksig sidecar. The original Writer document will not be modified."
        ),
    )
    _add_control(
        model, "choose_summary", "com.sun.star.awt.UnoControlFixedTextModel",
        14, 51, 364, 152 if document_summary.get("has_sidecar") else 170, choose_text,
        TextColor=INK, MultiLine=True, WordBreak=True,
    )
    _add_control(
        model, "continue_existing", "com.sun.star.awt.UnoControlCheckBoxModel",
        14, 211, 364, 18, "Continue existing .mjksig envelope (append my signature)",
        State=1 if document_summary.get("can_continue_existing") else 0,
        Enabled=bool(document_summary.get("can_continue_existing")),
        TextColor=INK,
    )
    _add_control(
        model, "seal_existing", "com.sun.star.awt.UnoControlButtonModel",
        14, 232, 184, 18, "Seal Completed Envelope",
        Enabled=bool(document_summary.get("can_seal_existing")),
        BackgroundColor=BRAND_ORANGE, TextColor=WHITE,
    )

    _add_control(
        model, "expiry_enabled", "com.sun.star.awt.UnoControlCheckBoxModel",
        14, 50, 175, 16, "Set signature expiration", State=0,
        TextColor=INK,
    )
    preset_items = ["Choose a preset…"] + [label for _, label in EXPIRATION_PRESETS]
    preset_model = _add_control(
        model, "expiry_preset", "com.sun.star.awt.UnoControlListBoxModel",
        14, 73, 176, 22, MultiSelection=False, DropDown=True,
        Border=1, BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _insert_list_items(preset_model, preset_items)
    _add_control(
        model, "custom_expiry_label", "com.sun.star.awt.UnoControlFixedTextModel",
        202, 73, 176, 12, "CUSTOM LOCAL DATE / TIME",
        TextColor=MUTED_INK,
    )
    _add_control(
        model, "custom_expiry", "com.sun.star.awt.UnoControlEditModel",
        202, 88, 176, 20, "", Text="", Border=1,
        BackgroundColor=WHITE, TextColor=INK,
    )
    _add_control(
        model, "expiry_hint", "com.sun.star.awt.UnoControlFixedTextModel",
        14, 111, 364, 18,
        "Quick presets use your local calendar/time and are stored as UTC ISO 8601.",
        TextColor=MUTED_INK, MultiLine=True, WordBreak=True,
    )

    _add_control(
        model, "contact_label", "com.sun.star.awt.UnoControlFixedTextModel",
        14, 134, 364, 14,
        "EXPECTED SIGNERS  ·  SELECT ZERO OR MORE SAVED CONTACTS",
        TextColor=INK, FontDescriptor=_font_descriptor(9, True),
    )
    contacts_model = _add_control(
        model, "contacts", "com.sun.star.awt.UnoControlListBoxModel",
        14, 151, 364, 64, MultiSelection=True, Border=1,
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _insert_list_items(contacts_model, (_contact_label(item) for item in contacts))
    _add_control(
        model, "contacts_empty", "com.sun.star.awt.UnoControlFixedTextModel",
        16, 153, 360, 40,
        "No saved contact has both Ed25519 and ML-DSA-87 keys. Add or import a compatible Majik Contact, or continue without an additional signer allowlist.",
        TextColor=MUTED_INK, MultiLine=True, WordBreak=True,
    )
    _add_control(
        model, "continue_info", "com.sun.star.awt.UnoControlFixedTextModel",
        16, 153, 360, 48, "",
        TextColor=MUTED_INK, MultiLine=True, WordBreak=True,
    )
    _add_control(
        model, "manage_contacts", "com.sun.star.awt.UnoControlButtonModel",
        14, 220, 144, 18, "Add / Import Contacts",
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _add_control(
        model, "config_error", "com.sun.star.awt.UnoControlFixedTextModel",
        164, 218, 214, 24, "", TextColor=BRAND_ORANGE, MultiLine=True, WordBreak=True,
    )

    _add_control(
        model, "review_summary", "com.sun.star.awt.UnoControlFixedTextModel",
        14, 51, 364, 178, "", TextColor=INK, MultiLine=True, WordBreak=True,
    )
    _add_control(
        model, "sign_summary", "com.sun.star.awt.UnoControlFixedTextModel",
        14, 51, 364, 178, "", TextColor=INK, MultiLine=True, WordBreak=True,
    )

    _add_control(
        model, "back", "com.sun.star.awt.UnoControlButtonModel",
        14, 260, 64, 19, "Back",
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _add_control(
        model, "next", "com.sun.star.awt.UnoControlButtonModel",
        228, 260, 68, 19, "Continue",
        BackgroundColor=BRAND_ORANGE, TextColor=WHITE,
    )
    _add_control(
        model, "sign", "com.sun.star.awt.UnoControlButtonModel",
        210, 260, 86, 19, "Sign Document",
        BackgroundColor=BRAND_ORANGE, TextColor=WHITE, DefaultButton=True,
    )
    _add_control(
        model, "cancel", "com.sun.star.awt.UnoControlButtonModel",
        310, 260, 68, 19, "Cancel",
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )

    _activate_dialog(dialog, model, toolkit, parent)
    dialog.getControl("expiry_preset").selectItemPos(0, True)
    dialog.getControl("expiry_preset").setVisible(False)
    dialog.getControl("custom_expiry_label").setVisible(False)
    dialog.getControl("custom_expiry").setVisible(False)
    dialog.getControl("expiry_hint").setVisible(False)
    dialog.getControl("contacts").setVisible(bool(contacts))
    dialog.getControl("contacts_empty").setVisible(not bool(contacts))
    state = {
        "page": 0,
        "action": "cancel",
        "expected_contact_ids": [],
        "valid_until": None,
        "existing_sidecar_path": None,
    }

    def expiry_enabled():
        try:
            return int(dialog.getControl("expiry_enabled").getState()) == 1
        except Exception:
            return False

    def chosen_expiry():
        if not expiry_enabled():
            return None
        preset_index = int(dialog.getControl("expiry_preset").getSelectedItemPos())
        if preset_index <= 0 or preset_index > len(EXPIRATION_PRESETS):
            raise ValueError("Choose one of the expiration presets.")
        preset_id = EXPIRATION_PRESETS[preset_index - 1][0]
        return expiration_to_utc(
            True,
            preset_id,
            dialog.getControl("custom_expiry").getText(),
        )

    def continuing_existing():
        try:
            return int(dialog.getControl("continue_existing").getState()) == 1
        except Exception:
            return False

    def chosen_contacts():
        if continuing_existing():
            return []
        positions = _selected_positions(dialog.getControl("contacts"))
        selected = []
        for index in positions:
            if 0 <= index < len(contacts):
                selected.append(str(contacts[index].get("id") or ""))
        return [contact_id for contact_id in selected if contact_id]

    def update_expiry_controls():
        enabled = expiry_enabled()
        preset_index = int(dialog.getControl("expiry_preset").getSelectedItemPos())
        custom = enabled and preset_index == len(EXPIRATION_PRESETS)
        dialog.getControl("expiry_preset").setVisible(enabled)
        dialog.getControl("custom_expiry_label").setVisible(custom)
        dialog.getControl("custom_expiry").setVisible(custom)
        dialog.getControl("expiry_hint").setVisible(enabled)

    def build_review():
        expiry = chosen_expiry()
        append_existing = continuing_existing()
        expected_ids = chosen_contacts()
        labels = [
            _contact_label(contact)
            for contact in contacts
            if str(contact.get("id") or "") in expected_ids
        ]
        state["expected_contact_ids"] = expected_ids
        state["valid_until"] = expiry
        state["existing_sidecar_path"] = (
            document_summary.get("sidecar_path") if append_existing else None
        )
        expiry_display = expiry or "No expiration"
        signer_display = (
            "Existing allowlist retained. The selected Majik Key must match one of the pending expected signers."
            if append_existing
            else ("\n".join("  •  " + label for label in labels) or "No additional expected signers (open signer policy).")
        )
        review = (
            "SIGNING ACCOUNT\n{}  ·  {}\n\n"
            "SIGNATURE PROFILE\nEd25519 + ML-DSA-87\n\n"
            "OUTPUT\nDetached .mjksig sidecar next to a Signed_ document copy\n\n"
            "EXPIRATION\n{}\n\n"
            "EXPECTED SIGNERS\n{}"
        ).format(
            account.get("label") or "Majik Key",
            str(account.get("fingerprint") or "")[:24],
            expiry_display,
            signer_display,
        )
        dialog.getControl("review_summary").setText(review)
        dialog.getControl("sign_summary").setText(
            (
                "READY TO APPEND SIGNATURE\n\n"
                "The selected local Majik Key will append a signature to the existing V2 envelope. "
                "The issuer's expected-signer allowlist is retained and the sidecar is replaced atomically. "
                "The document content must still match the original signed bytes.\n\n"
            ) if append_existing else (
                "READY TO SIGN\n\n"
                "The saved Writer document will be copied byte-for-byte to a Signed_ output. "
                "Its detached signature will include the selected expiration and expected-signer policy. "
                "The original source document will not be overwritten.\n\n"
            )
            + "The resulting .mjksig sidecar can be sealed after all expected signers have completed."
        )

    pages = {
        0: ("STEP 1 OF 4  ·  CHOOSE", ("choose_summary", "continue_existing", "seal_existing")),
        1: (
            "STEP 2 OF 4  ·  CONFIGURE",
            (
                "expiry_enabled", "expiry_preset", "custom_expiry_label",
                "custom_expiry", "expiry_hint", "contact_label",
                "contacts", "contacts_empty", "continue_info", "manage_contacts", "config_error",
            ),
        ),
        2: ("STEP 3 OF 4  ·  REVIEW", ("review_summary",)),
        3: ("STEP 4 OF 4  ·  SIGN", ("sign_summary",)),
    }

    def update_page():
        page = state["page"]
        dialog.getControl("step").setText(pages[page][0])
        for page_controls in pages.values():
            _set_visible(dialog, page_controls[1], False)
        _set_visible(dialog, pages[page][1], True)
        dialog.getControl("back").setVisible(page > 0)
        dialog.getControl("next").setVisible(page < 3)
        dialog.getControl("sign").setVisible(page == 3)
        dialog.getControl("cancel").setVisible(True)
        if page == 0:
            dialog.getControl("continue_existing").setVisible(bool(document_summary.get("can_continue_existing")))
            dialog.getControl("seal_existing").setVisible(bool(document_summary.get("can_seal_existing")))
        update_expiry_controls()
        if page == 1:
            append_existing = continuing_existing()
            for name in ("contact_label", "contacts", "contacts_empty", "manage_contacts"):
                dialog.getControl(name).setVisible(False if append_existing else True)
            dialog.getControl("contacts").setVisible(not append_existing and bool(contacts))
            dialog.getControl("contacts_empty").setVisible(not append_existing and not bool(contacts))
            dialog.getControl("manage_contacts").setVisible(not append_existing)
            dialog.getControl("continue_info").setVisible(append_existing)
            inspection = document_summary.get("envelope_inspection") or {}
            if append_existing:
                contact_by_fingerprint = {
                    str(contact.get("fingerprint") or ""): str(contact.get("label") or "Trusted contact")
                    for contact in contacts
                }
                signed = inspection.get("signed_signers") or []
                pending = inspection.get("pending_signers") or []
                def format_signer(item, state_label):
                    signer_id = str(item.get("signer_id") or "unknown")
                    label = contact_by_fingerprint.get(signer_id, signer_id[:18])
                    return "{} · {}".format(state_label, label)
                signer_state = ["SIGNED"] + [format_signer(item, "✓") for item in signed]
                signer_state += ["PENDING"] + [format_signer(item, "○") for item in pending]
                dialog.getControl("continue_info").setText("\\n".join(signer_state)[:700])
            dialog.getControl("seal_existing").setVisible(bool(document_summary.get("can_seal_existing")))
        if page != 1:
            dialog.getControl("config_error").setVisible(False)

    def go_next():
        if state["page"] == 1:
            try:
                build_review()
                dialog.getControl("config_error").setText("")
                dialog.getControl("config_error").setVisible(False)
            except ValueError as error:
                dialog.getControl("config_error").setText(str(error))
                dialog.getControl("config_error").setVisible(True)
                return
        state["page"] = min(3, state["page"] + 1)
        update_page()

    def go_back():
        state["page"] = max(0, state["page"] - 1)
        update_page()

    callbacks = _wizard_action_callbacks(
        state, go_back, go_next, update_expiry_controls
    )

    def execute_wizard():
        # Keep all listener registration inside the disposal guard. UNO can raise
        # while registering a listener, before the modal execute loop is entered.
        for name in ("back", "next"):
            dialog.getControl(name).addActionListener(
                _live_listener(callbacks[name], "sign wizard {}".format(name))
            )
        for name in ("expiry_enabled", "expiry_preset"):
            dialog.getControl(name).addItemListener(
                _live_item_listener(callbacks[name], "sign wizard {}".format(name))
            )
        for name in ("sign", "cancel", "manage_contacts", "seal_existing"):
            dialog.getControl(name).addActionListener(
                _listener(dialog, callbacks[name], context, frame, "sign wizard {}".format(name))
            )

        update_page()
        dialog.execute()
        return dict(state)

    return _execute_with_disposal(dialog, execute_wizard)

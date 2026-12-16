"""Explicit TOFU/account/contact selection before LibreOffice verifies a document."""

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
)


def verification_mode_ready(mode, accounts, contacts, selected_account_index, selected_contact_index):
    """Pure readiness rule shared by the native dialog and its unit tests."""
    if mode == "tofu":
        return True
    if mode == "account":
        return 0 <= selected_account_index < len(accounts)
    if mode == "contact":
        return 0 <= selected_contact_index < len(contacts)
    return False


def verification_mode_visibility(mode, accounts, contacts):
    """Return the native dialog control visibility for the selected mode."""
    is_account = mode == "account"
    is_contact = mode == "contact"
    is_tofu = mode == "tofu"
    return {
        "tofu_note": is_tofu,
        "account_label": is_account and bool(accounts),
        "accounts": is_account and bool(accounts),
        "account_empty": is_account and not accounts,
        "contact_label": is_contact and bool(contacts),
        "contacts": is_contact and bool(contacts),
        "contact_empty": is_contact and not contacts,
        "manage_keys": is_account and not accounts,
        "manage_contacts": is_contact and not contacts,
    }


def verification_identity_selection(mode, accounts, contacts, account_index, contact_index):
    """Resolve one selected identity into the exact bridge request fields."""
    if mode == "tofu":
        return {"mode": "tofu"}
    if mode == "account" and 0 <= account_index < len(accounts):
        fingerprint = str(accounts[account_index].get("fingerprint") or "").strip()
        return {"mode": "account", "account_fingerprint": fingerprint} if fingerprint else None
    if mode == "contact" and 0 <= contact_index < len(contacts):
        contact_id = str(contacts[contact_index].get("id") or "").strip()
        return {"mode": "contact", "contact_id": contact_id} if contact_id else None
    return None


def _account_label(account):
    label = str(account.get("label") or "Majik Key")
    fingerprint = str(account.get("fingerprint") or "")
    state = "LOCKED" if account.get("locked") else "UNLOCKED"
    return "{}  ·  {}  ·  {}".format(label, fingerprint[:18], state)


def _contact_label(contact):
    label = str(contact.get("label") or "Trusted signer")
    fingerprint = str(contact.get("fingerprint") or "")
    return "{}  ·  {}".format(label, fingerprint[:22])


def open_verify_panel(context, frame, accounts, contacts, selected_fingerprint=None):
    """Return the user's selected verification mode and exactly one identity, if required."""
    import unohelper
    from com.sun.star.awt import XItemListener

    accounts = list(accounts or [])
    contacts = list(contacts or [])
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Verify document", width=354, height=250
    )
    _add_control(
        model, "brand", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 9, 330, 15, "MAJIK SIGNATURE  ·  VERIFY IDENTITY",
        TextColor=BRAND_ORANGE, FontDescriptor=_font_descriptor(12, True),
    )
    _add_control(
        model, "intro", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 28, 330, 28,
        "Choose which public identity source should be used for this verification.",
        TextColor=MUTED_INK, MultiLine=True, WordBreak=True,
    )
    _add_control(
        model, "mode_label", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 60, 330, 12, "VERIFY USING", TextColor=INK,
    )
    mode_model = _add_control(
        model, "mode", "com.sun.star.awt.UnoControlListBoxModel",
        12, 74, 330, 52, MultiSelection=False, Border=1,
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _insert_list_items(mode_model, (
        "Embedded signature keys (TOFU)",
        "My Majik Key account",
        "Trusted signer contact",
    ))

    _add_control(
        model, "account_label", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 134, 330, 12, "SELECT YOUR LOCAL ACCOUNT", TextColor=INK,
    )
    account_model = _add_control(
        model, "accounts", "com.sun.star.awt.UnoControlListBoxModel",
        12, 148, 330, 42, MultiSelection=False, Border=1,
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _insert_list_items(account_model, (_account_label(item) for item in accounts))
    _add_control(
        model, "account_empty", "com.sun.star.awt.UnoControlFixedTextModel",
        14, 148, 326, 38,
        "No local Majik Key account is available. Create or import an account to verify against yourself.",
        TextColor=MUTED_INK, MultiLine=True, WordBreak=True,
    )

    _add_control(
        model, "contact_label", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 134, 330, 12, "SELECT A TRUSTED SIGNER", TextColor=INK,
    )
    contact_model = _add_control(
        model, "contacts", "com.sun.star.awt.UnoControlListBoxModel",
        12, 148, 330, 42, MultiSelection=False, Border=1,
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _insert_list_items(contact_model, (_contact_label(item) for item in contacts))
    _add_control(
        model, "contact_empty", "com.sun.star.awt.UnoControlFixedTextModel",
        14, 148, 326, 38,
        "No trusted signer contacts are saved. Import a Majik Contact JSON card or PNG contact card to continue.",
        TextColor=MUTED_INK, MultiLine=True, WordBreak=True,
    )

    _add_control(
        model, "tofu_note", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 140, 330, 36,
        "TOFU verifies with the public keys embedded in the signature envelope. It does not independently establish signer identity.",
        TextColor=MUTED_INK, MultiLine=True, WordBreak=True,
    )
    buttons = (
        ("verify", "Verify", 12, 211, 88, True),
        ("manage_keys", "Manage Keys", 108, 211, 106, False),
        ("manage_contacts", "Add / Import Contact", 108, 211, 142, False),
        ("cancel", "Cancel", 280, 211, 62, True),
    )
    for name, label, x, y, width, enabled in buttons:
        _add_control(
            model, name, "com.sun.star.awt.UnoControlButtonModel",
            x, y, width, 20, label, Enabled=enabled,
            BackgroundColor=BRAND_ORANGE if name == "verify" else WARM_SURFACE,
            TextColor=WHITE if name == "verify" else INK,
            DefaultButton=name == "verify",
        )

    _activate_dialog(dialog, model, toolkit, parent)
    mode_control = dialog.getControl("mode")
    account_control = dialog.getControl("accounts")
    contact_control = dialog.getControl("contacts")
    verify_button = dialog.getControl("verify")
    manage_keys_button = dialog.getControl("manage_keys")
    manage_contacts_button = dialog.getControl("manage_contacts")
    state = {"action": "cancel", "mode": "tofu"}

    mode_control.selectItemPos(0, True)
    selected_account_index = next(
        (
            index for index, account in enumerate(accounts)
            if account.get("fingerprint") == selected_fingerprint
        ),
        -1,
    )
    if selected_account_index >= 0:
        account_control.selectItemPos(selected_account_index, True)

    def get_index(control):
        try:
            return int(control.getSelectedItemPos())
        except Exception:
            return -1

    def update_controls():
        mode_index = get_index(mode_control)
        mode = ("tofu", "account", "contact")[mode_index] if mode_index in (0, 1, 2) else "tofu"
        state["mode"] = mode
        visibility = verification_mode_visibility(mode, accounts, contacts)
        for control_name, visible in visibility.items():
            dialog.getControl(control_name).setVisible(visible)

        identity = verification_identity_selection(
            mode,
            accounts,
            contacts,
            get_index(account_control),
            get_index(contact_control),
        )
        verify_button.setEnable(identity is not None)

    class SelectionListener(unohelper.Base, XItemListener):
        def itemStateChanged(self, event):
            update_controls()

        def disposing(self, event):
            return None

    # Keep UNO listener proxies alive for the lifetime of the modal dialog.
    listeners = [SelectionListener(), SelectionListener(), SelectionListener()]
    mode_control.addItemListener(listeners[0])
    account_control.addItemListener(listeners[1])
    contact_control.addItemListener(listeners[2])

    def run_verify():
        identity = verification_identity_selection(
            state["mode"],
            accounts,
            contacts,
            get_index(account_control),
            get_index(contact_control),
        )
        if identity is None:
            return
        state.update(action="verify", **identity)

    callbacks = {
        "verify": run_verify,
        "manage_keys": lambda: state.update(action="manage_keys"),
        "manage_contacts": lambda: state.update(action="manage_contacts"),
        "cancel": lambda: state.update(action="cancel"),
    }
    for name, callback in callbacks.items():
        dialog.getControl(name).addActionListener(
            _listener(dialog, callback, context, frame, "verify panel {}".format(name))
        )

    try:
        update_controls()
        dialog.execute()
        return state
    finally:
        dialog.dispose()

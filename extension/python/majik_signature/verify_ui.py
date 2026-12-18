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
from .ui_components import (
    add_button,
    add_description,
    add_dropdown,
    add_heading,
    add_searchable_list,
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


def verification_mode_visibility(
    mode, accounts, contacts, filtered_accounts=None, filtered_contacts=None
):
    """Return visibility for identity pickers, their search fields and empty states."""
    is_account = mode == "account"
    is_contact = mode == "contact"
    is_tofu = mode == "tofu"
    visible_accounts = accounts if filtered_accounts is None else filtered_accounts
    visible_contacts = contacts if filtered_contacts is None else filtered_contacts
    return {
        "tofu_note": is_tofu,
        "account_label": is_account and bool(accounts),
        "account_search": is_account and bool(accounts),
        "accounts": is_account and bool(visible_accounts),
        "account_empty": is_account and not accounts,
        "account_no_results": is_account and bool(accounts) and not visible_accounts,
        "contact_label": is_contact and bool(contacts),
        "contact_search": is_contact and bool(contacts),
        "contacts": is_contact and bool(visible_contacts),
        "contact_empty": is_contact and not contacts,
        "contact_no_results": is_contact and bool(contacts) and not visible_contacts,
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
    selected_account_index = next(
        (
            index for index, account in enumerate(accounts)
            if account.get("fingerprint") == selected_fingerprint
        ),
        -1,
    )
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Verify document", width=390, height=336
    )
    add_heading(
        model, "brand", "MAJIK SIGNATURE  ·  VERIFY IDENTITY",
        12, 9, 366, 15, color=BRAND_ORANGE, font=_font_descriptor(12, True),
    )
    add_description(
        model, "intro",
        "Choose which public identity source should be used for this verification.",
        12, 28, 366, 28,
    )
    add_heading(
        model, "mode_label", "VERIFY USING", 12, 60, 366, 12,
        font=_font_descriptor(9, True),
    )
    add_dropdown(
        model, "mode", (
            "Embedded signature keys (TOFU)",
            "My Majik Key account",
            "Trusted signer contact",
        ), 12, 74, 366, 42, max_visible_items=3,
    )

    add_heading(
        model, "account_label", "SELECT YOUR LOCAL ACCOUNT",
        12, 123, 366, 12, font=_font_descriptor(9, True),
    )
    account_searchable = add_searchable_list(
        model,
        "accounts",
        accounts,
        _account_label,
        12, 139, 169, 366,
        list_height=104,
        max_visible_items=5,
        search_name="account_search",
        no_results_name="account_no_results",
        help_text="Search account names, fingerprints, or key identifiers.",
        no_results_text="No accounts match this search. Try a name or a different key fragment.",
        name_fields=("label", "name", "account_name"),
        key_fields=(
            "fingerprint", "id", "account_id", "public_key_fingerprint",
            "available_keys",
        ),
        selected_index=selected_account_index,
    )
    add_description(
        model, "account_empty",
        "No local Majik Key account is available. Create or import an account to verify against yourself.",
        14, 173, 362, 54,
    )

    add_heading(
        model, "contact_label", "SELECT A TRUSTED SIGNER",
        12, 123, 366, 12, font=_font_descriptor(9, True),
    )
    contact_searchable = add_searchable_list(
        model,
        "contacts",
        contacts,
        _contact_label,
        12, 139, 169, 366,
        list_height=104,
        max_visible_items=5,
        search_name="contact_search",
        no_results_name="contact_no_results",
        help_text="Search contact names, fingerprints, or public-key identifiers.",
        no_results_text="No contacts match this search. Try a name or a different key fragment.",
        name_fields=("label", "name"),
        key_fields=(
            "fingerprint", "signer_id", "id", "public_key_fingerprint",
            "public_keys", "algorithms",
        ),
        selected_index=-1,
    )
    add_description(
        model, "contact_empty",
        "No trusted signer contacts are saved. Import a Majik Contact JSON card or PNG contact card to continue.",
        14, 173, 362, 54,
    )

    add_description(
        model, "tofu_note",
        "TOFU verifies with the public keys embedded in the signature envelope. It does not independently establish signer identity.",
        12, 130, 366, 74,
    )
    add_button(model, "verify", "Verify", 12, 296, 88, 22, variant="primary", default=True)
    add_button(model, "manage_keys", "Manage keys", 108, 296, 106, 22, variant="secondary")
    add_button(model, "manage_contacts", "Add / import contact", 108, 296, 158, 22, variant="secondary")
    add_button(model, "cancel", "Cancel", 306, 296, 72, 22, variant="secondary")

    _activate_dialog(dialog, model, toolkit, parent)
    mode_control = dialog.getControl("mode")
    verify_button = dialog.getControl("verify")
    state = {"action": "cancel", "mode": "tofu"}

    mode_control.selectItemPos(0, True)

    def get_index(control):
        try:
            return int(control.getSelectedItemPos())
        except Exception:
            return -1

    def update_controls():
        mode_index = get_index(mode_control)
        mode = ("tofu", "account", "contact")[mode_index] if mode_index in (0, 1, 2) else "tofu"
        state["mode"] = mode
        visible_accounts = account_searchable.filtered_records()
        visible_contacts = contact_searchable.filtered_records()
        visibility = verification_mode_visibility(
            mode, accounts, contacts, visible_accounts, visible_contacts
        )
        for control_name, visible in visibility.items():
            dialog.getControl(control_name).setVisible(visible)

        identity = verification_identity_selection(
            mode,
            visible_accounts,
            visible_contacts,
            account_searchable.selected_position(),
            contact_searchable.selected_position(),
        )
        verify_button.setEnable(identity is not None)

    def on_account_changed():
        record = account_searchable.selected_record()
        state["selected_account_fingerprint"] = (
            str(record.get("fingerprint") or "") if record else None
        )
        update_controls()

    def on_contact_changed():
        record = contact_searchable.selected_record()
        state["selected_contact_id"] = str(record.get("id") or "") if record else None
        update_controls()

    class ModeSelectionListener(unohelper.Base, XItemListener):
        def itemStateChanged(self, event):
            update_controls()

        def disposing(self, event):
            return None

    mode_listener = ModeSelectionListener()
    mode_control.addItemListener(mode_listener)
    account_searchable.attach(dialog, on_change=on_account_changed)
    contact_searchable.attach(dialog, on_change=on_contact_changed)

    def run_verify():
        visible_accounts = account_searchable.filtered_records()
        visible_contacts = contact_searchable.filtered_records()
        identity = verification_identity_selection(
            state["mode"],
            visible_accounts,
            visible_contacts,
            account_searchable.selected_position(),
            contact_searchable.selected_position(),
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

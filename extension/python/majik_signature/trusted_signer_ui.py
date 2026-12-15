"""Explicit management of persistent, public-only trusted signer identities."""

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
)
from .uno_helpers import log_exception, stable_error_code


def _account_label(account):
    """Format local account metadata without exposing key material."""
    label = str(account.get("label") or "Majik Key")
    fingerprint = str(account.get("fingerprint") or "")
    state = "LOCKED" if account.get("locked") else "UNLOCKED"
    keys = len(account.get("available_keys") or [])
    return "{}  ·  {}  ·  {}  ·  {} keys".format(label, fingerprint[:14], state, keys)


def _trusted_signer_label(signer):
    """Format a trust entry using metadata only; public-key bytes stay in Rust."""
    label = str(signer.get("label") or "Trusted signer")
    fingerprint = str(signer.get("signer_id") or "")
    algorithms = ", ".join(str(item) for item in signer.get("algorithms") or [])
    if len(algorithms) > 48:
        algorithms = algorithms[:45] + "…"
    return "{}  ·  {}  ·  {}".format(label, fingerprint[:14], algorithms)


def _confirm(context, frame, title, heading, details, confirm_label):
    """Require an explicit user action before changing a trusted identity."""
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
        PushButtonType=1, BackgroundColor=BRAND_ORANGE, TextColor=WHITE,
    )
    _add_control(
        model, "cancel", "com.sun.star.awt.UnoControlButtonModel",
        198, 111, 60, 19, "Cancel", PushButtonType=1,
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _activate_dialog(dialog, model, toolkit, parent)
    state = {"confirmed": False}
    dialog.getControl("confirm").addActionListener(
        _listener(dialog, lambda: state.update(confirmed=True), context, frame, "trust confirmation")
    )
    dialog.getControl("cancel").addActionListener(
        _listener(dialog, lambda: state.update(confirmed=False), context, frame, "trust cancellation")
    )
    dialog.execute()
    dialog.dispose()
    return state["confirmed"]


def _manager_dialog(context, frame, accounts, trusted_signers):
    """Display local account candidates and the independently pinned signer list."""
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Trusted signers", width=322, height=224
    )
    _add_control(
        model, "brand", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 8, 296, 15, "TRUSTED SIGNER MANAGER",
        TextColor=BRAND_ORANGE, FontDescriptor=_font_descriptor(12, True),
    )
    _add_control(
        model, "subtitle", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 26, 296, 25,
        "Pin public signing keys from a local/imported Majik Key account. No unlock is required.",
        TextColor=MUTED_INK, MultiLine=True,
    )
    _add_control(
        model, "account_label", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 54, 296, 11, "LOCAL MAJIK KEY ACCOUNTS", TextColor=INK,
    )
    account_list = _add_control(
        model, "accounts", "com.sun.star.awt.UnoControlListBoxModel",
        12, 67, 296, 49,
        MultiSelection=False, Border=1, BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _insert_list_items(account_list, (_account_label(item) for item in accounts))
    _add_control(
        model, "trusted_label", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 122, 296, 11, "PINNED TRUSTED SIGNERS", TextColor=INK,
    )
    trusted_list = _add_control(
        model, "trusted", "com.sun.star.awt.UnoControlListBoxModel",
        12, 135, 296, 48,
        MultiSelection=False, Border=1, BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _insert_list_items(trusted_list, (_trusted_signer_label(item) for item in trusted_signers))
    actions = (
        ("trust", "Trust account", 12, 190, 80, bool(accounts)),
        ("remove", "Remove trust", 98, 190, 80, bool(trusted_signers)),
        ("refresh", "Refresh", 184, 190, 52, True),
        ("done", "Done", 244, 190, 64, True),
    )
    state = {"action": "done"}
    for name, label, x, y, width, enabled in actions:
        _add_control(
            model, name, "com.sun.star.awt.UnoControlButtonModel",
            x, y, width, 19, label, Enabled=enabled,
            BackgroundColor=BRAND_ORANGE if name == "trust" else WARM_SURFACE,
            TextColor=WHITE if name == "trust" else INK,
        )
    _activate_dialog(dialog, model, toolkit, parent)
    if accounts:
        try:
            dialog.getControl("accounts").selectItemPos(0, True)
        except Exception:
            pass
    else:
        dialog.getControl("accounts").setVisible(False)
    if trusted_signers:
        try:
            dialog.getControl("trusted").selectItemPos(0, True)
        except Exception:
            pass
    else:
        dialog.getControl("trusted").setVisible(False)
    for name, _, _, _, _, _ in actions:
        callback = lambda selected=name: state.update(action=selected)
        dialog.getControl(name).addActionListener(
            _listener(dialog, callback, context, frame, "trusted signer manager {}".format(name))
        )
    dialog.execute()
    try:
        account_index = dialog.getControl("accounts").getSelectedItemPos()
    except Exception:
        account_index = -1
    try:
        trusted_index = dialog.getControl("trusted").getSelectedItemPos()
    except Exception:
        trusted_index = -1
    dialog.dispose()
    return state["action"], account_index, trusted_index


def open_trusted_signer_manager(context, frame, client):
    """Run the explicitly confirmed trust-manager loop through the local Rust bridge."""
    while True:
        try:
            account_result = client.request("account_list")
            trust_result = client.request("trust_signer_list")
            accounts = account_result.get("accounts") or []
            trusted_signers = trust_result.get("signers") or []
            action, account_index, trusted_index = _manager_dialog(
                context, frame, accounts, trusted_signers
            )
            if action in ("done", None):
                return
            if action == "refresh":
                continue
            if action == "trust":
                if not 0 <= account_index < len(accounts):
                    _show(context, frame, "Select an account", "Choose a local Majik Key account to pin as a trusted signer.")
                    continue
                account = accounts[account_index]
                fingerprint = str(account.get("fingerprint") or "")
                label = str(account.get("label") or "Majik Key")
                available = ", ".join(str(item) for item in account.get("available_keys") or [])
                details = (
                    "Account: {}\nFingerprint: {}\nAvailable key IDs: {}\n\n"
                    "Only public keys for algorithms supported by Majik Signature will be saved. "
                    "Private keys, recovery phrases, and passphrases are never copied. "
                    "This action remains valid if the account is locked or later removed."
                ).format(label, fingerprint, available or "none")
                if not _confirm(
                    context, frame, "Trust this signer?", "PIN SIGNER IDENTITY",
                    details, "Trust signer",
                ):
                    continue
                result = client.request("trust_signer_add", fingerprint=fingerprint)
                signer = result.get("signer") or {}
                _show(
                    context, frame, "Trusted signer added",
                    "The public signing keys for {} were pinned locally.\nFingerprint: {}\nAlgorithms: {}".format(
                        signer.get("label") or label,
                        signer.get("signer_id") or fingerprint,
                        ", ".join(signer.get("algorithms") or []),
                    ),
                )
            elif action == "remove":
                if not 0 <= trusted_index < len(trusted_signers):
                    _show(context, frame, "Select a trusted signer", "Choose a pinned signer to remove.")
                    continue
                signer = trusted_signers[trusted_index]
                signer_id = str(signer.get("signer_id") or "")
                details = (
                    "Remove the local trust decision for {}?\nFingerprint: {}\n\n"
                    "The corresponding Majik Key account, if present, will not be changed."
                ).format(signer.get("label") or "Trusted signer", signer_id)
                if not _confirm(
                    context, frame, "Remove trusted signer?", "REMOVE TRUST DECISION",
                    details, "Remove",
                ):
                    continue
                client.request("trust_signer_remove", signer_id=signer_id)
                _show(
                    context, frame, "Trusted signer removed",
                    "The signer is no longer pinned in this local trust store. "
                    "Its signatures may still pass integrity-only verification.",
                )
        except BridgeError as error:
            code = stable_error_code("bridge", error.code)
            log_exception("error code={} operation=ManageTrust".format(code), error)
            open_error(
                context, frame, "Trusted signer operation failed", code,
                error.message,
                "Subsystem: local Rust bridge\n"
                "Operation: ManageTrust\n"
                "Bridge response code: {}\n"
                "Trusted-signer changes are delegated to the bundled Rust helper; "
                "Python only presents the local UI.".format(error.code),
            )

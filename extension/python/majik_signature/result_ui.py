"""Compact signing and verification result cards with expandable technical details."""

import json
import os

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
    _listener,
)
from .uno_helpers import log_exception


def _text(value, maximum=84):
    rendered = str(value or "—").replace("\n", " ")
    if len(rendered) > maximum:
        return rendered[: maximum - 1] + "…"
    return rendered


def _technical_payload(value):
    try:
        rendered = json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True)
    except Exception:
        rendered = str(value)
    return rendered[:14000]


def _live_listener(callback, operation):
    """A non-modal listener used for show/hide controls without closing the result."""
    import unohelper
    from com.sun.star.awt import XActionListener

    class ActionListener(unohelper.Base, XActionListener):
        def actionPerformed(self, event):
            try:
                callback()
            except Exception as error:
                log_exception("ui.result_toggle.failure operation={!r}".format(operation), error)

        def disposing(self, event):
            return None

    return ActionListener()


def _result_dialog(context, frame, title, status, rows, technical, action_label=None):
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, title, width=408, height=310
    )
    _add_control(
        model, "brand", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 8, 382, 14, "MAJIK SIGNATURE  ·  WRITER",
        TextColor=BRAND_ORANGE, FontDescriptor=_font_descriptor(10, True),
    )
    _add_control(
        model, "status", "com.sun.star.awt.UnoControlFixedTextModel",
        12, 27, 382, 18, status,
        TextColor=INK, FontDescriptor=_font_descriptor(12, True),
    )

    row_y = 51
    for index, (label, value) in enumerate(rows[:7]):
        y = row_y + index * 19
        _add_control(
            model, "field_label_{}".format(index),
            "com.sun.star.awt.UnoControlFixedTextModel",
            14, y, 108, 15, str(label).upper(),
            TextColor=MUTED_INK, FontDescriptor=_font_descriptor(8, True),
        )
        _add_control(
            model, "field_value_{}".format(index),
            "com.sun.star.awt.UnoControlFixedTextModel",
            124, y, 268, 15, _text(value, 78),
            TextColor=INK, FontDescriptor=_font_descriptor(9, False),
        )

    technical_text = _technical_payload(technical)
    _add_control(
        model, "technical", "com.sun.star.awt.UnoControlEditModel",
        14, 188, 378, 82, "",
        Text=technical_text,
        TextColor=INK,
        BackgroundColor=WARM_SURFACE,
        Border=1,
        MultiLine=True,
        ReadOnly=True,
        HScroll=True,
        VScroll=True,
        AutoHScroll=False,
        AutoVScroll=True,
    )
    _add_control(
        model, "show_technical", "com.sun.star.awt.UnoControlButtonModel",
        12, 278, 150, 19, "Show technical details",
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _add_control(
        model, "hide_technical", "com.sun.star.awt.UnoControlButtonModel",
        12, 278, 150, 19, "Hide technical details",
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    if action_label:
        _add_control(
            model, "action", "com.sun.star.awt.UnoControlButtonModel",
            190, 278, 118, 19, action_label,
            BackgroundColor=BRAND_ORANGE, TextColor=WHITE,
        )
    _add_control(
        model, "close", "com.sun.star.awt.UnoControlButtonModel",
        326, 278, 66, 19, "Close", DefaultButton=True,
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )

    _activate_dialog(dialog, model, toolkit, parent)
    dialog.getControl("technical").setVisible(False)
    dialog.getControl("hide_technical").setVisible(False)
    state = {"action": "close"}

    def show_technical():
        dialog.getControl("technical").setVisible(True)
        dialog.getControl("show_technical").setVisible(False)
        dialog.getControl("hide_technical").setVisible(True)

    def hide_technical():
        dialog.getControl("technical").setVisible(False)
        dialog.getControl("show_technical").setVisible(True)
        dialog.getControl("hide_technical").setVisible(False)

    dialog.getControl("show_technical").addActionListener(
        _live_listener(show_technical, "show technical details")
    )
    dialog.getControl("hide_technical").addActionListener(
        _live_listener(hide_technical, "hide technical details")
    )
    dialog.getControl("close").addActionListener(
        _listener(dialog, lambda: state.update(action="close"), context, frame, "result close")
    )
    if action_label:
        dialog.getControl("action").addActionListener(
            _listener(dialog, lambda: state.update(action="action"), context, frame, "result action")
        )

    try:
        dialog.execute()
        return state["action"]
    finally:
        dialog.dispose()


def open_signing_result(context, frame, result, account, contacts):
    """Show the concise signing summary and optionally offer a post-sign seal action."""
    contact_by_id = {
        str(contact.get("id") or ""): contact
        for contact in (contacts or [])
    }
    expected_ids = result.get("expected_contact_ids") or []
    expected_names = [
        str(contact_by_id[item].get("label") or item)
        for item in expected_ids
        if item in contact_by_id
    ]
    pending = int(result.get("pending_signer_count") or 0)
    signed = int(result.get("signed_signer_count") or 0)
    expected = int(result.get("expected_signer_count") or 0)
    expiry = result.get("valid_until") or "No expiration"
    signer = "{} · {}".format(
        account.get("label") or "Majik Key",
        str(result.get("signer_id") or account.get("fingerprint") or "")[:22],
    )
    seal_state = (
        "Ready to seal"
        if result.get("can_seal") is True
        else (
            "Waiting for {} expected signer(s)".format(pending)
            if pending else "Complete · original issuer can seal"
        )
    )
    rows = [
        ("Document", os.path.basename(result.get("signed_output_path") or result.get("source_path") or "Signed_ document")),
        ("Issuer", signer),
        ("Profile", "Ed25519 + ML-DSA-87"),
        ("Signed at", result.get("signature_timestamp") or "Timestamp recorded in the envelope"),
        ("Expires", expiry),
        ("Signers", "{} signed · {} pending".format(signed, pending) if expected else "Issuer only"),
        ("Seal", seal_state),
    ]
    technical = {
        "signing_result": result,
        "selected_expected_contacts": expected_names,
    }
    action_label = "Seal signature" if result.get("can_seal") is True else None
    return _result_dialog(
        context,
        frame,
        "Signature created",
        "SIGNING SUCCEEDED",
        rows,
        technical,
        action_label=action_label,
    )


def open_sealing_result(context, frame, result):
    """Show the newly created sealed sidecar without hiding the original sidecar path."""
    rows = [
        ("Document signature", os.path.basename(result.get("input_sidecar_path") or "Original .mjksig")),
        ("Sealed output", os.path.basename(result.get("sealed_sidecar_path") or "Sealed_ sidecar")),
        ("Sealed by", str(result.get("sealed_by") or "Unknown")[:24]),
        ("Sealed at", result.get("seal_timestamp") or "Timestamp recorded in seal"),
        ("Seal hash", str(result.get("seal_hash") or "Recorded in the envelope")[:70]),
        ("Signatures", result.get("signature_count") or "—"),
        ("Original", "Preserved; not overwritten"),
    ]
    return _result_dialog(
        context,
        frame,
        "Signature sealed",
        "ENVELOPE SEALED",
        rows,
        result.get("technical") or result,
    )


def open_verification_result(context, frame, title, lead, identity_line, result):
    """Show the high-value verification outcome and keep cryptographic detail collapsed."""
    signatures = result.get("signatures") or []
    valid_count = sum(1 for signer in signatures if signer.get("valid") is True)
    invalid_count = len(signatures) - valid_count
    total = len(signatures)
    integrity = result.get("integrity_valid") is True
    trusted = result.get("identity_trusted") is True
    mode = result.get("verification_mode") or "tofu"
    trust_label = "Identity trusted" if trusted else ("TOFU / integrity only" if mode == "tofu" else "Identity not fully matched")
    status = "INTEGRITY VERIFIED" if integrity else "INTEGRITY CHECK FAILED"
    expiry_values = [
        signer.get("valid_until")
        for signer in signatures
        if signer.get("valid_until")
    ]
    expiry = ", ".join(str(item) for item in expiry_values[:2]) if expiry_values else "No expiration recorded"
    if result.get("seal_present") is True:
        seal_label = "Valid" if result.get("seal_integrity_valid") is True else "Present · check failed"
    else:
        seal_label = "Not sealed"
    rows = [
        ("Verdict", status),
        ("Identity", trust_label),
        ("Selected identity", identity_line or mode.upper()),
        ("Signatures", "{} valid · {} invalid of {}".format(valid_count, invalid_count, total)),
        ("Document bytes", result.get("bytes_checked") or "—"),
        ("Expiration", expiry),
        ("Seal", seal_label),
    ]
    technical = {
        "summary": lead,
        "verification_result": result,
    }
    return _result_dialog(
        context,
        frame,
        title,
        status,
        rows,
        technical,
    )

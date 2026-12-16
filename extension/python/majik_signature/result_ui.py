"""Compact signing and verification result cards with expandable technical details."""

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
from .time_format import format_relative_datetime
from .uno_helpers import log_exception


def _text(value, maximum=84):
    rendered = ("—" if value is None else str(value)).replace("\n", " ")
    if len(rendered) > maximum:
        return rendered[: maximum - 1] + "…"
    return rendered


def _display_value(value, maximum=118):
    """Render an ISO timestamp relatively and expose its localized absolute form as a tooltip."""
    temporal = format_relative_datetime(value)
    if temporal is not None:
        relative, absolute = temporal
        return _text(relative, maximum), absolute
    return _text(value, maximum), ""


def _technical_table_rows(value, prefix="", maximum=16):
    """Flatten bounded technical metadata into human-readable field/value rows."""
    rows = []

    def visit(item, path, depth=0):
        if len(rows) >= maximum:
            return
        if isinstance(item, dict):
            if not item:
                rows.append((path or "Details", "No fields"))
                return
            for key, child in item.items():
                if len(rows) >= maximum:
                    break
                name = str(key).replace("_", " ").strip().title()
                next_path = "{} · {}".format(path, name) if path else name
                if isinstance(child, (dict, list)):
                    visit(child, next_path, depth + 1)
                else:
                    rows.append((next_path, _text(child, 96)))
        elif isinstance(item, (list, tuple)):
            rows.append((path or "Items", "{} item(s)".format(len(item))))
        else:
            rows.append((path or "Value", _text(item, 96)))

    visit(value, prefix)
    if not rows:
        rows.append(("Details", "No technical metadata available"))
    return rows[:maximum]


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


def _result_dialog(
    context, frame, title, status, rows, technical, action_label=None, signer_rows=None
):
    """Render concise result fields, optional signer status, and structured technical tables."""
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, title, width=620, height=590
    )
    _add_control(
        model, "brand", "com.sun.star.awt.UnoControlFixedTextModel",
        14, 8, 592, 14, "MAJIK SIGNATURE",
        TextColor=BRAND_ORANGE, FontDescriptor=_font_descriptor(10, True),
    )
    _add_control(
        model, "status", "com.sun.star.awt.UnoControlFixedTextModel",
        14, 27, 592, 18, status,
        TextColor=INK, FontDescriptor=_font_descriptor(12, True),
    )

    for index, row in enumerate(rows[:7]):
        label, value = row[:2]
        explicit_tooltip = row[2] if len(row) > 2 else ""
        rendered_value, detected_tooltip = _display_value(value, 118)
        value_tooltip = explicit_tooltip or detected_tooltip
        y = 52 + index * 18
        _add_control(
            model, "field_label_{}".format(index),
            "com.sun.star.awt.UnoControlFixedTextModel",
            14, y, 130, 15, str(label).upper(),
            TextColor=MUTED_INK, FontDescriptor=_font_descriptor(8, True),
        )
        _add_control(
            model, "field_value_{}".format(index),
            "com.sun.star.awt.UnoControlFixedTextModel",
            150, y, 456, 15, rendered_value,
            TextColor=INK, FontDescriptor=_font_descriptor(9, False),
            HelpText=value_tooltip,
        )

    table_top = 190
    technical_names = []
    signer_names = []
    signer_rows = list(signer_rows or [])
    if signer_rows:
        _add_control(
            model, "signer_table_heading", "com.sun.star.awt.UnoControlFixedTextModel",
            14, table_top, 592, 15, "SIGNER STATUS",
            TextColor=INK, FontDescriptor=_font_descriptor(9, True),
        )
        signer_names.append("signer_table_heading")
        header_specs = (
            ("signer_header", 14, 232, "SIGNER"),
            ("status_header", 252, 74, "STATUS"),
            ("signed_at_header", 332, 156, "SIGNED AT"),
            ("timestamp_source_header", 496, 110, "TIME SOURCE"),
        )
        for name, x, width, label in header_specs:
            _add_control(
                model, name, "com.sun.star.awt.UnoControlFixedTextModel",
                x, table_top + 20, width, 14, label,
                TextColor=MUTED_INK, FontDescriptor=_font_descriptor(7, True),
                BackgroundColor=WARM_SURFACE,
            )
            signer_names.append(name)
        for index, item in enumerate(signer_rows[:14]):
            y = table_top + 38 + index * 18
            signer, signer_status, signed_at, source = item
            background = WARM_SURFACE if index % 2 == 0 else 0xFFFFFF
            signed_at_display, signed_at_tooltip = _display_value(signed_at, 27)
            values = (
                ("signer", 14, 232, _text(signer, 38), ""),
                ("state", 252, 74, _text(signer_status, 12), ""),
                ("time", 332, 156, signed_at_display, signed_at_tooltip),
                ("source", 496, 110, _text(source, 18), ""),
            )
            for suffix, x, width, value, tooltip in values:
                name = "signer_{}_{}".format(suffix, index)
                _add_control(
                    model, name, "com.sun.star.awt.UnoControlFixedTextModel",
                    x, y, width, 16, value,
                    TextColor=BRAND_ORANGE if suffix == "state" and signer_status == "PENDING" else INK,
                    FontDescriptor=_font_descriptor(8, suffix == "state"),
                    BackgroundColor=background,
                    HelpText=tooltip,
                )
                signer_names.append(name)
        if len(signer_rows) > 14:
            _add_control(
                model, "signer_table_more", "com.sun.star.awt.UnoControlFixedTextModel",
                14, table_top + 38 + 14 * 18, 592, 15,
                "{} additional signer(s) omitted from this view.".format(len(signer_rows) - 14),
                TextColor=MUTED_INK,
            )
            signer_names.append("signer_table_more")

    technical = _technical_table_rows(technical)
    _add_control(
        model, "technical_table_heading", "com.sun.star.awt.UnoControlFixedTextModel",
        14, table_top, 592, 15, "TECHNICAL DETAILS",
        TextColor=INK, FontDescriptor=_font_descriptor(9, True),
    )
    technical_names.append("technical_table_heading")
    for name, x, width, label in (
        ("technical_field_header", 14, 232, "FIELD"),
        ("technical_value_header", 252, 354, "VALUE"),
    ):
        _add_control(
            model, name, "com.sun.star.awt.UnoControlFixedTextModel",
            x, table_top + 20, width, 14, label,
            TextColor=MUTED_INK, FontDescriptor=_font_descriptor(7, True),
            BackgroundColor=WARM_SURFACE,
        )
        technical_names.append(name)
    for index, (label, value) in enumerate(technical):
        y = table_top + 38 + index * 18
        background = WARM_SURFACE if index % 2 == 0 else 0xFFFFFF
        for suffix, x, width, rendered in (
            ("field", 14, 232, _text(label, 38)),
            ("value", 252, 354, _text(value, 64)),
        ):
            name = "technical_{}_{}".format(suffix, index)
            value_display, value_tooltip = _display_value(rendered, 64) if suffix == "value" else (rendered, "")
            _add_control(
                model, name, "com.sun.star.awt.UnoControlFixedTextModel",
                x, y, width, 16, value_display,
                TextColor=INK,
                FontDescriptor=_font_descriptor(8, suffix == "field"),
                BackgroundColor=background,
                HelpText=value_tooltip,
            )
            technical_names.append(name)

    _add_control(
        model, "show_technical", "com.sun.star.awt.UnoControlButtonModel",
        14, 548, 160, 22, "Show technical details",
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    _add_control(
        model, "hide_technical", "com.sun.star.awt.UnoControlButtonModel",
        14, 548, 160, 22, "Hide technical details",
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    if action_label:
        _add_control(
            model, "action", "com.sun.star.awt.UnoControlButtonModel",
            392, 548, 112, 22, action_label,
            BackgroundColor=BRAND_ORANGE, TextColor=WHITE,
        )
    _add_control(
        model, "close", "com.sun.star.awt.UnoControlButtonModel",
        520, 548, 86, 22, "Close", DefaultButton=True,
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )

    _activate_dialog(dialog, model, toolkit, parent)
    for name in technical_names:
        dialog.getControl(name).setVisible(False)
    dialog.getControl("hide_technical").setVisible(False)
    state = {"action": "close"}

    def show_technical():
        for name in signer_names:
            dialog.getControl(name).setVisible(False)
        for name in technical_names:
            dialog.getControl(name).setVisible(True)
        dialog.getControl("show_technical").setVisible(False)
        dialog.getControl("hide_technical").setVisible(True)

    def hide_technical():
        for name in technical_names:
            dialog.getControl(name).setVisible(False)
        for name in signer_names:
            dialog.getControl(name).setVisible(True)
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
    formatted_expiries = [
        format_relative_datetime(item)
        for item in expiry_values[:2]
    ]
    expiry = ", ".join(
        item[0] if item is not None else str(raw)
        for item, raw in zip(formatted_expiries, expiry_values[:2])
    ) if expiry_values else "No expiration recorded"
    expiry_tooltip = " · ".join(
        item[1] for item in formatted_expiries if item is not None
    )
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
        ("Expiration", expiry, expiry_tooltip),
        ("Seal", seal_label),
    ]
    signer_rows = []
    for item in result.get("signer_status_rows") or []:
        signer_rows.append((
            _text(item.get("label") or item.get("signer_id") or "Unknown signer", 42),
            _text(item.get("status") or "UNKNOWN", 12),
            _text(item.get("signed_at") or "—", 28),
            _text(item.get("timestamp_source") or "—", 18),
        ))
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
        signer_rows=signer_rows,
    )

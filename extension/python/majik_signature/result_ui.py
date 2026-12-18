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
    _DIALOG_LAYOUT_SCALES,
    _DIALOG_THEMES,
    _resize_dialog,
)
from .field_ui import (
    add_field_value_pair,
    format_file_size,
    format_technical_value,
    format_timestamp_source,
    readable_font_descriptor as _readable_font_descriptor,
)
from .time_format import format_relative_datetime
from .uno_helpers import log_exception, open_directory
from .ui_components import add_button, add_text, add_title, add_heading, add_description


def _result_font_descriptor(height=10, scale=1.0, weight=100.0):
    """Scale the visible signing-success summary independently from its technical table."""
    descriptor = _readable_font_descriptor(height, False)
    try:
        descriptor.Height = max(10, int(round(descriptor.Height * max(1.0, float(scale)))))
        descriptor.Weight = float(weight)
    except Exception:
        pass
    return descriptor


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


def signature_output_directory(result):
    """Prefer the detached sidecar's location, which may differ from the document folder."""
    for key in ("sidecar_path", "sealed_sidecar_path", "input_sidecar_path", "signed_output_path"):
        path = result.get(key)
        if isinstance(path, str) and path.strip():
            return os.path.dirname(os.path.abspath(path))
    return None


def signing_algorithm_summary(result, signing_capabilities=None):
    """Render the algorithms recorded in the resulting envelope with presentation names."""
    algorithms = result.get("algorithms") or []
    catalog = (signing_capabilities or {}).get("supported_signing_algorithms") or []
    names_by_id = {
        str(item.get("id") or ""): str(item.get("name") or "").strip()
        for item in catalog
        if isinstance(item, dict) and item.get("id")
    }

    def friendly_fallback(identifier):
        value = str(identifier or "").strip()
        if ":" in value:
            value = value.split(":", 1)[1]
        normalized = value.casefold().replace("_", "-")
        if normalized == "ed25519":
            return "Ed25519"
        if normalized.startswith("ml-dsa-"):
            return "ML-DSA-" + value[len("ml-dsa-"):]
        if normalized.startswith("slh-dsa-"):
            return "SLH-DSA-" + value[len("slh-dsa-"):].upper()
        if normalized.startswith("falcon-"):
            return "Falcon-" + value[len("falcon-"):]
        return value.replace("-", " ").replace("_", " ").title() or "Unknown algorithm"

    labels = []
    for item in algorithms:
        if isinstance(item, dict):
            algorithm_id = str(item.get("id") or "")
            inline_name = str(item.get("name") or "").strip()
        else:
            algorithm_id = str(item or "")
            inline_name = ""
        label = names_by_id.get(algorithm_id) or inline_name or friendly_fallback(algorithm_id)
        if label and label not in labels:
            labels.append(label)

    return " + ".join(labels) if labels else "Not reported"


def _technical_table_rows(value, prefix="", maximum=16):
    """Flatten metadata without redundant result wrappers or opaque list counts."""
    rows = []
    wrappers = {"signing_result", "verification_result", "sealing_result", "technical", "result"}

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
                normalized_key = str(key).strip().lower()
                name = str(key).replace("_", " ").strip().title()
                if depth == 0 and normalized_key in wrappers and isinstance(child, dict):
                    visit(child, path, depth + 1)
                    continue
                next_path = "{} · {}".format(path, name) if path else name
                if isinstance(child, dict):
                    visit(child, next_path, depth + 1)
                elif normalized_key in ("timestamp_source", "time_source"):
                    rows.append((next_path, format_timestamp_source(child)))
                elif isinstance(child, (list, tuple, set)):
                    rows.append((next_path, format_technical_value(child)))
                else:
                    if isinstance(child, (int, float)) and not isinstance(child, bool):
                        if "byte" in normalized_key or normalized_key.endswith("_size"):
                            from .field_ui import format_file_size
                            rendered = format_file_size(child)
                        else:
                            rendered = format_technical_value(child)
                    else:
                        rendered = format_technical_value(child)
                    rows.append((next_path, _text(rendered, 96)))
        elif isinstance(item, (list, tuple, set)):
            rows.append((path or "Items", format_technical_value(item)))
        else:
            rows.append((path or "Value", format_technical_value(item)))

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



def result_dialog_geometry(
    row_count, signer_row_count, technical_row_count,
    technical_visible=False, typography_scale=1.0,
):
    """Compute result geometry from visible summary, signer, or technical rows."""
    scaled = max(1.0, float(typography_scale)) > 1.0
    summary_top = 70 if scaled else 52
    summary_step = 29 if scaled else 18
    summary_height = 26 if scaled else 15
    summary_rows = min(7, max(0, int(row_count)))
    summary_bottom = summary_top + max(0, summary_rows - 1) * summary_step + summary_height
    content_bottom = summary_bottom

    if technical_visible:
        technical_top = 100 if scaled else 190
        technical_step = 22 if scaled else 18
        visible_rows = min(16, max(0, int(technical_row_count)))
        content_bottom = max(content_bottom, technical_top + 38 + visible_rows * technical_step)
    else:
        visible_rows = min(7 if scaled else 14, max(0, int(signer_row_count)))
        if visible_rows:
            signer_top = summary_bottom + 22 if scaled else 190
            if scaled:
                content_bottom = max(content_bottom, signer_top + 38 + visible_rows * 22)
            else:
                content_bottom = max(content_bottom, signer_top + 36 + visible_rows * 18)
        if int(signer_row_count) > visible_rows:
            content_bottom += 16

    footer_cap = 570 if scaled else 548
    footer_y = min(footer_cap, max(200, content_bottom + 22))
    height_cap = 640 if scaled else 590
    height = min(height_cap, footer_y + 56)
    return footer_y, height


def _result_dialog(
    context, frame, title, status, rows, technical,
    action_label=None, signer_rows=None, folder_path=None, typography_scale=1.0,
):
    """Render concise result fields, optional signer status, and structured technical tables."""
    signer_rows = list(signer_rows or [])
    technical = _technical_table_rows(technical)
    compact_footer_y, compact_height = result_dialog_geometry(
        len(rows), len(signer_rows), len(technical), False, typography_scale
    )
    expanded_footer_y, expanded_height = result_dialog_geometry(
        len(rows), len(signer_rows), len(technical), True, typography_scale
    )
    stable_footer_y = max(compact_footer_y, expanded_footer_y)
    stable_height = max(compact_height, expanded_height)
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, title, width=620, height=stable_height
    )
    scaled_summary = max(1.0, float(typography_scale)) > 1.0
    brand_height = 14 if not scaled_summary else 22
    status_y = 27 if not scaled_summary else 34
    status_height = 18 if not scaled_summary else 29
    summary_top = 52 if not scaled_summary else 70
    add_title(
        model, "brand", "MAJIK SIGNATURE",
        14, 8, 592, brand_height, color=BRAND_ORANGE,
        font=_result_font_descriptor(10, typography_scale, 150.0),
    )
    add_heading(
        model, "status", status,
        14, status_y, 592, status_height, color=INK,
        font=_result_font_descriptor(12, typography_scale, 150.0),
    )

    summary_names = []
    summary_row_step = 29 if scaled_summary else 18
    summary_row_height = 26 if scaled_summary else 15
    for index, row in enumerate(rows[:7]):
        label, value = row[:2]
        explicit_tooltip = row[2] if len(row) > 2 else ""
        rendered_value, detected_tooltip = _display_value(value, 118)
        value_tooltip = explicit_tooltip or detected_tooltip
        y = summary_top + index * summary_row_step
        names = add_field_value_pair(
            model,
            "field_{}".format(index),
            str(label).upper(),
            rendered_value,
            14, y, 592, summary_row_height,
            label_width=136,
            label_font=_result_font_descriptor(8, typography_scale, 150.0),
            value_font=_result_font_descriptor(9, typography_scale, 125.0),
            surface_color=WARM_SURFACE,
            help_text=value_tooltip,
            horizontal_padding=10,
            multiline=False,
        )
        summary_names.extend(names)

    table_top = 190
    summary_bottom = summary_top + max(0, len(rows[:7]) - 1) * summary_row_step + summary_row_height
    signer_table_top = summary_bottom + 22 if scaled_summary else table_top
    signer_row_step = 22 if scaled_summary else 18
    signer_row_height = 20 if scaled_summary else 16
    signer_row_limit = 7 if scaled_summary else 14
    technical_top = 100 if scaled_summary else table_top
    technical_row_step = 22 if scaled_summary else 18
    technical_row_height = 20 if scaled_summary else 16
    technical_names = []
    signer_names = []
    if signer_rows:
        add_heading(
            model, "signer_table_heading", "SIGNER STATUS",
            14, signer_table_top, 592, 18, color=INK,
            font=_result_font_descriptor(9, typography_scale, 150.0),
        )
        signer_names.append("signer_table_heading")
        header_specs = (
            ("signer_header", 14, 232, "SIGNER"),
            ("status_header", 252, 74, "STATUS"),
            ("signed_at_header", 332, 156, "SIGNED AT"),
            ("timestamp_source_header", 496, 110, "TIME SOURCE"),
        )
        for name, x, width, label in header_specs:
            add_text(
                model, name, label,
                x, signer_table_top + 20, width, 16,
                role="caption", color=MUTED_INK,
                font=_result_font_descriptor(7, typography_scale, 150.0),
                BackgroundColor=WARM_SURFACE,
            )
            signer_names.append(name)
        for index, item in enumerate(signer_rows[:signer_row_limit]):
            y = signer_table_top + 38 + index * signer_row_step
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
                add_text(
                    model, name, value, x, y, width, signer_row_height,
                    role="body",
                    color=BRAND_ORANGE if suffix == "state" and signer_status == "PENDING" else INK,
                    font=_result_font_descriptor(8, typography_scale, 150.0 if suffix == "state" else 125.0),
                    BackgroundColor=background,
                    HelpText=tooltip,
                )
                signer_names.append(name)
        if len(signer_rows) > signer_row_limit:
            add_description(
                model, "signer_table_more",
                "{} additional signer(s) are available in technical details.".format(len(signer_rows) - signer_row_limit),
                14, signer_table_top + 38 + signer_row_limit * signer_row_step, 592, 16,
                color=MUTED_INK,
                font=_result_font_descriptor(8, typography_scale, 100.0),
            )
            signer_names.append("signer_table_more")

    add_heading(
        model, "technical_table_heading", "TECHNICAL DETAILS",
        14, technical_top, 592, 18, color=INK,
        font=_result_font_descriptor(9, typography_scale, 150.0),
    )
    technical_names.append("technical_table_heading")
    for name, x, width, label in (
        ("technical_field_header", 14, 232, "FIELD"),
        ("technical_value_header", 252, 354, "VALUE"),
    ):
        add_text(
            model, name, label, x, technical_top + 20, width, 16,
            role="caption", color=MUTED_INK,
            font=_result_font_descriptor(8, typography_scale, 150.0),
            BackgroundColor=WARM_SURFACE,
        )
        technical_names.append(name)

    for index, (label, value) in enumerate(technical[:16]):
        y = technical_top + 38 + index * technical_row_step
        rendered = _text(value, 54 if scaled_summary else 64)
        value_display, detected_tooltip = _display_value(rendered, 54 if scaled_summary else 64)
        tooltip = detected_tooltip or (str(value) if rendered != str(value) else "")
        names = add_field_value_pair(
            model,
            "technical_{}".format(index),
            _text(label, 38),
            value_display,
            14, y, 592, technical_row_height,
            label_width=238,
            label_font=_result_font_descriptor(8, typography_scale, 150.0),
            value_font=_result_font_descriptor(8, typography_scale, 125.0),
            surface_color=WARM_SURFACE if index % 2 == 0 else WHITE,
            help_text=tooltip,
            horizontal_padding=8,
            multiline=False,
        )
        technical_names.extend(names)

    result_button_font = _result_font_descriptor(12, typography_scale, 100.0)
    add_button(
        model, "show_technical", "Show technical details",
        14, 548, 160, 22, variant="secondary", font=result_button_font,
    )
    add_button(
        model, "hide_technical", "Hide technical details",
        14, 548, 160, 22, variant="secondary", font=result_button_font,
    )
    if folder_path:
        add_button(
            model, "open_signature_folder", "Open Signature Folder",
            184, 548, 190, 22, variant="secondary", font=result_button_font,
            help_text="Open the folder containing the signed document and detached signature.",
        )
    if action_label:
        add_button(
            model, "action", action_label, 392, 548, 112, 22,
            variant="primary", font=result_button_font,
        )
    add_button(
        model, "close", "Close", 520, 548, 86, 22,
        variant="secondary", default=True, font=result_button_font,
    )

    layout_scale = float(_DIALOG_LAYOUT_SCALES.get(id(model), 1.0))
    _activate_dialog(dialog, model, toolkit, parent)
    for name in technical_names:
        dialog.getControl(name).setVisible(False)
    dialog.getControl("hide_technical").setVisible(False)
    state = {"action": "close"}

    def apply_result_layout():
        # The dialog is created at the maximum height needed by either view.
        # Only child visibility changes when technical details are expanded.
        button_height = 26 if not scaled_summary else 36
        bounds = {
            "show_technical": (14, stable_footer_y, 160, button_height),
            "hide_technical": (14, stable_footer_y, 160, button_height),
            "close": (520, stable_footer_y, 86, button_height),
        }
        if folder_path:
            bounds["open_signature_folder"] = (184, stable_footer_y, 190, button_height)
        if action_label:
            bounds["action"] = (392, stable_footer_y, 112, button_height)
        _resize_dialog(
            dialog, toolkit, parent, 620, stable_height,
            layout_scale, bounds, resize_window=False,
        )

    apply_result_layout()

    def show_technical():
        for name in signer_names:
            dialog.getControl(name).setVisible(False)
        if scaled_summary:
            for name in summary_names:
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
        if scaled_summary:
            for name in summary_names:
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
    if folder_path:
        def open_signature_folder():
            state["action"] = "open_folder"
            open_directory(folder_path)

        dialog.getControl("open_signature_folder").addActionListener(
            _listener(
                dialog, open_signature_folder, context, frame,
                "open signature output folder",
            )
        )

    try:
        dialog.execute()
        return state["action"]
    finally:
        try:
            _DIALOG_LAYOUT_SCALES.pop(id(model), None)
            _DIALOG_THEMES.pop(id(model), None)
        except Exception:
            pass
        dialog.dispose()

def open_signing_result(context, frame, result, account, contacts, signing_capabilities=None):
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
        ("Profile", signing_algorithm_summary(result, signing_capabilities)),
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
    folder_path = signature_output_directory(result)
    return _result_dialog(
        context,
        frame,
        "Signature created",
        "SIGNING SUCCEEDED",
        rows,
        technical,
        action_label=action_label,
        folder_path=folder_path,
        typography_scale=1.6,
    )


def open_sealing_result(context, frame, result):
    """Show the newly created sealed sidecar without hiding the original sidecar path."""
    seal_hash = result.get("seal_hash")
    if isinstance(seal_hash, dict):
        seal_hash = seal_hash.get("hash")
    rows = [
        ("Document signature", os.path.basename(result.get("input_sidecar_path") or "Original .mjksig")),
        ("Sealed output", os.path.basename(result.get("sealed_sidecar_path") or "Sealed_ sidecar")),
        ("Sealed by", str(result.get("sealed_by") or "Unknown")[:24]),
        ("Sealed at", result.get("seal_timestamp") or "Timestamp recorded in seal"),
        ("Seal hash", str(seal_hash or "Recorded in the envelope")[:70]),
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
        folder_path=signature_output_directory(result),
        typography_scale=1.6,
    )


def signature_summary_label(signatures, signer_status_rows=None):
    """Summarize signer state in plain language instead of raw counters."""
    signatures = [
        item for item in (signatures or [])
        if isinstance(item, dict)
    ]
    invalid_count = sum(1 for item in signatures if item.get("valid") is False)
    pending_count = sum(
        1 for item in (signer_status_rows or [])
        if str(item.get("status") or "").strip().casefold() == "pending"
    )
    parts = []
    all_valid = bool(signatures) and all(
        item.get("valid") is True for item in signatures
    )
    if all_valid:
        parts.append("ALL VALID")
    elif invalid_count:
        parts.append(
            "{} invalid signature{}".format(
                invalid_count, "" if invalid_count == 1 else "s"
            )
        )
    if pending_count:
        parts.append(
            "{} pending signature{}".format(
                pending_count, "" if pending_count == 1 else "s"
            )
        )
    if parts:
        return " · ".join(parts)
    if signatures and all(item.get("valid") is True for item in signatures):
        return "ALL VALID"
    if not signatures:
        return "No signatures found"
    return "Verification incomplete"


def open_verification_result(context, frame, title, lead, identity_line, result):
    """Show the high-value verification outcome and keep cryptographic detail collapsed."""
    signatures = result.get("signatures") or []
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
        ("Signatures", signature_summary_label(
            signatures, result.get("signer_status_rows") or []
        )),
        ("Document size", format_file_size(result.get("bytes_checked")) if isinstance(result.get("bytes_checked"), (int, float)) else "—"),
        ("Expiration", expiry, expiry_tooltip),
        ("Seal", seal_label),
    ]
    signer_rows = []
    for item in result.get("signer_status_rows") or []:
        signer_rows.append((
            _text(item.get("label") or item.get("signer_id") or "Unknown signer", 42),
            _text(item.get("status") or "UNKNOWN", 12),
            _text(item.get("signed_at") or "—", 28),
            format_timestamp_source(item.get("timestamp_source")),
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
        folder_path=signature_output_directory(result),
        typography_scale=1.6,
    )

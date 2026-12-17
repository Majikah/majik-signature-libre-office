"""Reusable, theme-aware field/value controls and display formatters for native UNO screens."""

from .ui import INK, MUTED_INK, WARM_SURFACE, _add_control, _font_descriptor


def readable_font_descriptor(height=10, bold=False, weight=None):
    """Create a readable Fira Sans descriptor with an optional explicit UNO weight."""
    descriptor = _font_descriptor(height, bold)
    try:
        descriptor.Height = max(10, int(descriptor.Height))
        if weight is not None:
            descriptor.Weight = float(weight)
    except Exception:
        pass
    return descriptor


def semibold_font_descriptor(height=10):
    """Use semibold rather than full bold for values inside field surfaces."""
    return readable_font_descriptor(height, False, weight=125.0)


def format_field_value(value, horizontal_padding=10):
    """Keep breathing room inside the filled value control using native text spacing."""
    rendered = "" if value is None else str(value)
    if not rendered:
        return ""
    try:
        appfont_padding = max(0.0, float(horizontal_padding))
    except (TypeError, ValueError, OverflowError):
        appfont_padding = 10.0
    # Roughly five AppFont units are one narrow no-break-space at the UI font size.
    inset = max(1, min(4, int(round(appfont_padding / 5.0))))
    spaces = "\u00a0" * inset
    return "{}{}{}".format(spaces, rendered, spaces)


def set_field_value(control, value, horizontal_padding=10):
    """Update a field/value control while preserving its built-in text padding."""
    control.setText(format_field_value(value, horizontal_padding))


def add_field_value_pair(
    dialog_model,
    name,
    label,
    value,
    x,
    y,
    width,
    height,
    label_width=132,
    label_font=None,
    value_font=None,
    label_color=MUTED_INK,
    value_color=INK,
    surface_color=WARM_SURFACE,
    help_text="",
    horizontal_padding=10,
    multiline=False,
    word_wrap=False,
    label_vertical_align=1,
    value_vertical_align=1,
):
    """Add one aligned label/value pair using only two non-overlapping native controls.

    The value control itself owns the secondary background. Horizontal insets are
    rendered as non-breaking spaces inside its Label so a separate background
    rectangle cannot cover the text on LibreOffice's control z-order.
    """
    label_name = "{}_label".format(name)
    value_name = "{}_value".format(name)
    value_x = int(x) + int(label_width)
    value_width = max(1, int(width) - int(label_width))
    fixed_text = "com.sun.star.awt.UnoControlFixedTextModel"

    _add_control(
        dialog_model,
        label_name,
        fixed_text,
        x,
        y,
        max(1, int(label_width) - 8),
        height,
        str(label),
        TextColor=label_color,
        FontDescriptor=label_font or readable_font_descriptor(9, True),
        VerticalAlign=label_vertical_align,
        MultiLine=True,
        WordBreak=True,
    )
    _add_control(
        dialog_model,
        value_name,
        fixed_text,
        value_x,
        y,
        value_width,
        height,
        format_field_value(value, horizontal_padding),
        TextColor=value_color,
        FontDescriptor=value_font or semibold_font_descriptor(10),
        BackgroundColor=surface_color,
        Border=0,
        MultiLine=bool(multiline),
        WordBreak=bool(word_wrap),
        VerticalAlign=value_vertical_align,
        HelpText=help_text or "",
    )
    return label_name, value_name


def format_file_size(size_bytes):
    """Format byte counts in the closest KB, MB or GB unit, with at most two decimals."""
    if isinstance(size_bytes, bool):
        return "Size unavailable"
    try:
        if isinstance(size_bytes, float) and not size_bytes.is_integer():
            return "Size unavailable"
        byte_count = int(size_bytes)
        if byte_count < 0:
            return "Size unavailable"
    except (TypeError, ValueError, OverflowError):
        return "Size unavailable"

    value = float(byte_count) / 1024.0
    unit_index = 0
    units = ("KB", "MB", "GB")
    while value >= 1024.0 and unit_index < len(units) - 1:
        value /= 1024.0
        unit_index += 1
    if byte_count > 0 and value < 0.01:
        rendered = "<0.01"
    else:
        rendered = "{:.2f}".format(value).rstrip("0").rstrip(".")
    return "{} {}".format(rendered or "0", units[unit_index])


def pad_list_item(value):
    """Give native list/dropdown choices predictable horizontal breathing room."""
    inset = "\u00a0\u00a0"
    return "{}{}{}".format(inset, str(value), inset)


def format_timestamp_source(value):
    """Collapse verbose timestamp provenance into the two user-facing source names."""
    if value is None:
        return "—"
    normalized = str(value).strip().casefold()
    if not normalized:
        return "—"
    if "local" in normalized or "system clock" in normalized:
        return "Local Clock"
    return "Majikah Timestamp"


def clamp_numeric_text(value, minimum, maximum, zero_pad=0):
    """Clamp a committed numeric entry; return None for blank or non-numeric edits."""
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        numeric = int(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    numeric = max(int(minimum), min(int(maximum), numeric))
    if int(zero_pad) > 0:
        return str(numeric).zfill(int(zero_pad))
    return str(numeric)


def _technical_scalar(value):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, bytes):
        return "{} bytes".format(len(value))
    return str(value)


def _compact_technical_record(value):
    """Summarize a record using human-readable identity/status fields first."""
    preferred = (
        "label", "name", "signer", "signer_id", "contact_id",
        "status", "state", "valid", "timestamp_source", "time_source",
        "fingerprint", "algorithm", "type",
    )
    parts = []
    seen = set()
    for key in preferred:
        if key not in value or key in seen:
            continue
        child = value[key]
        if key == "valid":
            child = "Valid" if child is True else ("Invalid" if child is False else child)
        elif key in ("timestamp_source", "time_source"):
            child = format_timestamp_source(child)
        if child is None or child == "":
            continue
        parts.append(_technical_scalar(child))
        seen.add(key)
        if len(parts) >= 3:
            break
    if not parts:
        for key, child in value.items():
            if child is None or isinstance(child, (dict, list, tuple)):
                continue
            parts.append("{}: {}".format(str(key).replace("_", " "), _technical_scalar(child)))
            if len(parts) >= 2:
                break
    return " · ".join(parts) or "Record"


def format_technical_value(value, maximum_items=4):
    """Render arrays and records as readable values instead of opaque item counts."""
    if isinstance(value, dict):
        return _compact_technical_record(value)
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        if not items:
            return "None"
        visible = items[:max(1, int(maximum_items))]
        formatted = [
            _compact_technical_record(item) if isinstance(item, dict)
            else _technical_scalar(item)
            for item in visible
        ]
        remainder = len(items) - len(visible)
        rendered = ", ".join(formatted)
        if remainder:
            rendered += " + {} more".format(remainder)
        return rendered
    return _technical_scalar(value)

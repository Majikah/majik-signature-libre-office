"""Native UNO dialogs with a restrained Majik Signature visual theme.

Fira Sans is requested on a best-effort basis; LibreOffice falls back to an installed font
when the family is unavailable. The extension never installs fonts system-wide.
"""

BRAND_ORANGE = 0xEA7F05
WARM_BACKGROUND = 0xF8EEE2
WARM_SURFACE = 0xF2E0CB
INK = 0x272525
MUTED_INK = 0x514F4F
WHITE = 0xFFFFFF
FONT_NAME = "Fira Sans"
EXTENSION_VERSION = "1.0.0"
HOME_HIGHLIGHT_COLOR = 0xD9944D
HOME_HIGHLIGHT_TEXT_COLOR = 0xFFF5E8
DESKTOP_DOWNLOAD_URL = "https://majikah.solutions/products/majik-signature/download"
DIALOG_MAX_WORK_AREA_RATIO = 0.80
_DIALOG_LAYOUT_SCALES = {}
_DIALOG_THEMES = {}
_DIALOG_FONT_SCALES = {}

import os
from copy import copy

from .uno_helpers import (
    diagnostic_log_path,
    diagnostic_log_text,
    log_diagnostic,
    log_exception,
    open_diagnostic_log_directory,
    open_url,
    stable_error_code,
    window_peer_from_frame,
)


def _set(model, name, value):
    """Set an optional UNO model property without breaking older control implementations."""
    try:
        model.setPropertyValue(name, value)
    except Exception:
        try:
            setattr(model, name, value)
        except Exception:
            return False
    return True


def _style_value(style_settings, name, fallback=None):
    """Read an optional XStyleSettings value without requiring a particular LO version."""
    if style_settings is None:
        return fallback
    try:
        return getattr(style_settings, name)
    except Exception:
        try:
            return style_settings.getPropertyValue(name)
        except Exception:
            return fallback


def _style_color(style_settings, name, fallback):
    value = _style_value(style_settings, name, fallback)
    try:
        color = int(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    if color < 0:
        return fallback
    return color & 0xFFFFFF


def _relative_luminance(color):
    """Return WCAG relative luminance for an RGB integer."""
    channels = ((color >> 16) & 255, (color >> 8) & 255, color & 255)
    linear = []
    for channel in channels:
        value = channel / 255.0
        linear.append(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(foreground, background):
    """Return the WCAG contrast ratio for two RGB integers."""
    first = _relative_luminance(int(foreground) & 0xFFFFFF)
    second = _relative_luminance(int(background) & 0xFFFFFF)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def _blend_color(color, target, amount):
    channels = []
    for shift in (16, 8, 0):
        source_channel = (color >> shift) & 255
        target_channel = (target >> shift) & 255
        channels.append(int(round(source_channel + (target_channel - source_channel) * amount)))
    return (channels[0] << 16) | (channels[1] << 8) | channels[2]


def ensure_text_contrast(foreground, background, minimum=4.5):
    """Keep a brand/system hue where possible while meeting WCAG AA text contrast."""
    foreground = int(foreground) & 0xFFFFFF
    background = int(background) & 0xFFFFFF
    if contrast_ratio(foreground, background) >= minimum:
        return foreground

    candidates = []
    for target in (0x000000, 0xFFFFFF):
        for step in range(1, 101):
            amount = step / 100.0
            candidate = _blend_color(foreground, target, amount)
            if contrast_ratio(candidate, background) >= minimum:
                candidates.append((amount, candidate))
                break
    if candidates:
        return min(candidates, key=lambda item: item[0])[1]
    return max((0x000000, 0xFFFFFF), key=lambda item: contrast_ratio(item, background))


def _default_dialog_theme():
    """Majik brand fallback used when the host exposes no style-settings supplier."""
    return {
        "dialog_background": WARM_BACKGROUND,
        "dialog_text": INK,
        "muted_text": MUTED_INK,
        "surface_background": WARM_SURFACE,
        "field_background": WHITE,
        "field_text": INK,
        "accent_background": BRAND_ORANGE,
        "accent_text": 0x272525,
        "accent_label_text": ensure_text_contrast(BRAND_ORANGE, WARM_BACKGROUND),
        "selection_background": HOME_HIGHLIGHT_COLOR,
        "selection_text": HOME_HIGHLIGHT_TEXT_COLOR,
        "error_text": ensure_text_contrast(0x9B3426, WARM_BACKGROUND),
        "high_contrast": False,
        "font_scale": 1.0,
        "host_theme": False,
    }


def dialog_theme_from_style_settings(style_settings=None):
    """Map LibreOffice's resolved theme palette to semantic extension UI roles.

    XStyleSettings reflects LibreOffice's active light, dark, automatic, or custom
    appearance. If the API is unavailable, the established Majik palette is retained.
    """
    theme = _default_dialog_theme()
    if style_settings is None:
        return theme

    theme.update({
        "dialog_background": _style_color(style_settings, "DialogColor", theme["dialog_background"]),
        "dialog_text": _style_color(style_settings, "DialogTextColor", theme["dialog_text"]),
        "muted_text": _style_color(style_settings, "LabelTextColor", theme["muted_text"]),
        "surface_background": _style_color(style_settings, "FaceColor", theme["surface_background"]),
        "field_background": _style_color(style_settings, "FieldColor", theme["field_background"]),
        "field_text": _style_color(style_settings, "FieldTextColor", theme["field_text"]),
        "selection_background": _style_color(style_settings, "HighlightColor", theme["selection_background"]),
        "selection_text": _style_color(style_settings, "HighlightTextColor", theme["selection_text"]),
        "high_contrast": bool(_style_value(style_settings, "HighContrastMode", False)),
        "host_theme": True,
    })

    application_font = _style_value(style_settings, "ApplicationFont")
    try:
        application_height = float(application_font.Height)
        if 0 < application_height <= 40:
            # Increase UI text when the LibreOffice application font is larger than
            # the 10 pt design baseline; never shrink it below the user's setting.
            theme["font_scale"] = max(1.0, min(1.6, application_height / 10.0))
    except Exception:
        pass

    if theme["high_contrast"]:
        # In high-contrast mode, use the host's selected/highlight palette rather
        # than imposing Majik orange or muted branded text on the user's scheme.
        theme["accent_background"] = theme["selection_background"]
        theme["accent_text"] = theme["selection_text"]
        theme["accent_label_text"] = theme["dialog_text"]
        theme["muted_text"] = theme["dialog_text"]
        theme["error_text"] = theme["dialog_text"]
    else:
        theme["accent_background"] = BRAND_ORANGE
        theme["accent_text"] = max(
            (0x000000, 0xFFFFFF),
            key=lambda color: contrast_ratio(color, BRAND_ORANGE),
        )
        theme["accent_label_text"] = ensure_text_contrast(
            BRAND_ORANGE, theme["dialog_background"]
        )
        theme["dialog_text"] = ensure_text_contrast(
            theme["dialog_text"], theme["dialog_background"]
        )
        theme["muted_text"] = ensure_text_contrast(
            theme["muted_text"], theme["dialog_background"]
        )
        theme["field_text"] = ensure_text_contrast(
            theme["field_text"], theme["field_background"]
        )
        theme["error_text"] = ensure_text_contrast(
            0x9B3426, theme["dialog_background"]
        )
    return theme


def _dialog_theme_from_peer(parent, toolkit):
    """Read the current LibreOffice theme from a window peer, with safe fallbacks."""
    candidates = [parent]
    try:
        candidates.append(toolkit.getDesktopWindow())
    except Exception:
        pass
    for candidate in candidates:
        getter = getattr(candidate, "getStyleSettings", None) if candidate is not None else None
        if not callable(getter):
            continue
        try:
            settings = getter()
            if settings is not None:
                return dialog_theme_from_style_settings(settings)
        except Exception as error:
            log_exception("ui.dialog.style_settings_unavailable", error)
    return _default_dialog_theme()


def _themed_control_properties(theme, properties):
    """Translate legacy palette values into per-dialog host-theme semantic colors."""
    result = dict(properties)
    original_background = properties.get("BackgroundColor")
    if original_background == WARM_BACKGROUND:
        resolved_background = theme["dialog_background"]
    elif original_background == WARM_SURFACE:
        resolved_background = theme["surface_background"]
    elif original_background == WHITE:
        resolved_background = theme["field_background"]
    elif original_background == BRAND_ORANGE:
        resolved_background = theme["accent_background"]
    else:
        resolved_background = theme["dialog_background"]

    for name, value in properties.items():
        if name == "BackgroundColor":
            if value == WARM_BACKGROUND:
                result[name] = theme["dialog_background"]
            elif value == WARM_SURFACE:
                result[name] = theme["surface_background"]
            elif value == WHITE:
                result[name] = theme["field_background"]
            elif value == BRAND_ORANGE:
                result[name] = theme["accent_background"]
        elif name == "TextColor":
            if value == INK:
                candidate = theme["field_text"] if original_background == WHITE else theme["dialog_text"]
                result[name] = candidate if theme["high_contrast"] else ensure_text_contrast(candidate, resolved_background)
            elif value == MUTED_INK:
                candidate = theme["muted_text"]
                result[name] = candidate if theme["high_contrast"] else ensure_text_contrast(candidate, resolved_background)
            elif value == BRAND_ORANGE:
                result[name] = theme["accent_label_text"]
            elif value == WHITE:
                result[name] = theme["accent_text"] if original_background == BRAND_ORANGE else (
                    theme["selection_text"] if theme["high_contrast"] else ensure_text_contrast(WHITE, resolved_background)
                )
            elif value == 0x9B3426:
                result[name] = theme["error_text"]
        elif name == "HighlightColor":
            result[name] = theme["selection_background"]
        elif name == "HighlightTextColor":
            result[name] = theme["selection_text"]
    return result


def apply_dialog_theme(dialog_model, control_model):
    """Apply the dialog's active theme to a UNO model created outside _add_control."""
    theme = _DIALOG_THEMES.get(id(dialog_model), _default_dialog_theme())
    properties = {}
    for name in ("BackgroundColor", "TextColor", "HighlightColor", "HighlightTextColor"):
        try:
            properties[name] = control_model.getPropertyValue(name)
        except Exception:
            try:
                properties[name] = getattr(control_model, name)
            except Exception:
                pass
    for name, value in _themed_control_properties(theme, properties).items():
        _set(control_model, name, value)

    try:
        descriptor = control_model.getPropertyValue("FontDescriptor")
        scale = float(_DIALOG_LAYOUT_SCALES.get(id(dialog_model), 1.0))
        _set(control_model, "FontDescriptor", _scaled_font_descriptor(
            descriptor, scale, theme.get("font_scale", 1.0),
            _DIALOG_FONT_SCALES.get(id(dialog_model), 1.0)
        ))
    except Exception:
        pass
    return control_model


def _font_descriptor(height=10, bold=False):
    import uno
    descriptor = uno.createUnoStruct("com.sun.star.awt.FontDescriptor")
    descriptor.Name = FONT_NAME
    descriptor.Height = max(8, int(height))
    descriptor.Weight = 150.0 if bold else 100.0
    return descriptor


def _scaled_font_descriptor(descriptor, scale, font_scale=1.0, dialog_font_scale=1.0):
    """Scale a copy of a font descriptor without mutating reusable caller-owned values."""
    if descriptor is None:
        return descriptor

    # UNO FontDescriptor is a mutable struct. Result dialogs reuse one descriptor
    # across several buttons, so scaling the caller's struct in place compounds
    # the shrink on every subsequent control.
    scaled_descriptor = None
    try:
        scaled_descriptor = copy(descriptor)
    except Exception:
        pass
    if scaled_descriptor is descriptor or scaled_descriptor is None:
        try:
            import uno
            scaled_descriptor = uno.createUnoStruct("com.sun.star.awt.FontDescriptor")
            for name in (
                "Name", "Height", "Width", "StyleName", "Family", "CharSet",
                "Pitch", "CharacterWidth", "Weight", "Slant", "Underline",
                "Strikeout", "Orientation", "Kerning", "WordLineMode", "Type",
            ):
                try:
                    setattr(scaled_descriptor, name, getattr(descriptor, name))
                except Exception:
                    pass
        except Exception:
            # Preserve the caller's descriptor rather than mutating it when a
            # safe copy cannot be made; scaling is preferable to compounding.
            return descriptor

    try:
        original_height = max(8.0, float(scaled_descriptor.Height))
        effective_scale = (
            max(0.1, float(scale))
            * max(1.0, float(font_scale))
            * max(1.0, float(dialog_font_scale))
        )
        minimum = 7 if float(scale) < 1.0 else 8
        scaled_descriptor.Height = max(
            minimum, int(round(original_height * effective_scale))
        )
    except Exception:
        pass
    return scaled_descriptor


MAX_TEXT_INPUT_LENGTH = 4096


def _add_control(dialog_model, name, service, x, y, width, height, label="", **properties):
    # Bound every editable UNO text control, including secret fields and search inputs.
    # Preserve stricter per-control limits while refusing unreasonably large overrides.
    if service == "com.sun.star.awt.UnoControlEditModel":
        requested_limit = properties.get("MaxTextLen", MAX_TEXT_INPUT_LENGTH)
        try:
            requested_limit = int(requested_limit)
        except (TypeError, ValueError):
            requested_limit = MAX_TEXT_INPUT_LENGTH
        properties["MaxTextLen"] = max(1, min(requested_limit, MAX_TEXT_INPUT_LENGTH))

    scale = float(_DIALOG_LAYOUT_SCALES.get(id(dialog_model), 1.0))
    theme = _DIALOG_THEMES.get(id(dialog_model), _default_dialog_theme())
    dialog_font_scale = _DIALOG_FONT_SCALES.get(id(dialog_model), 1.0)
    properties = _themed_control_properties(theme, properties)
    control = dialog_model.createInstance(service)
    _set(control, "Name", name)
    required_geometry = (
        ("PositionX", x),
        ("PositionY", y),
        ("Width", width),
        ("Height", height),
    )
    for property_name, property_value in required_geometry:
        if scale < 1.0:
            property_value = int(round(float(property_value) * scale))
            if property_name in ("Width", "Height"):
                property_value = max(1, property_value)
        if not _set(control, property_name, property_value):
            raise RuntimeError(
                "LibreOffice rejected required dialog control geometry property {!r}.".format(
                    property_name
                )
            )
    if label:
        _set(control, "Label", label)
    for key, value in properties.items():
        if key == "FontDescriptor":
            value = _scaled_font_descriptor(
                value, scale, theme.get("font_scale", 1.0), dialog_font_scale
            )
        _set(control, key, value)
    if "FontDescriptor" not in properties:
        _set(
            control,
            "FontDescriptor",
            _scaled_font_descriptor(
                _font_descriptor(), scale, theme.get("font_scale", 1.0), dialog_font_scale
            ),
        )
    dialog_model.insertByName(name, control)
    return control


def _brand_logo_url(context):
    """Resolve optional packaged assets/icon.png without relying on a local machine path."""
    try:
        import uno

        provider = context.getValueByName(
            "/singletons/com.sun.star.deployment.PackageInformationProvider"
        )
        if provider is None:
            log_diagnostic("ui.brand_logo.package_provider_unavailable")
            return None
        package_url = provider.getPackageLocation("org.majikah.signature.libreoffice")
        if not package_url:
            log_diagnostic("ui.brand_logo.package_location_unavailable")
            return None
        package_root = os.path.realpath(uno.fileUrlToSystemPath(package_url))
        candidate_path = os.path.join(package_root, "assets", "icon.png")
        if os.path.islink(candidate_path):
            log_diagnostic("ui.brand_logo.symlink_rejected")
            return None
        logo_path = os.path.realpath(candidate_path)
        if os.path.commonpath((package_root, logo_path)) != package_root:
            log_diagnostic("ui.brand_logo.path_rejected")
            return None
        if not os.path.isfile(logo_path):
            log_diagnostic("ui.brand_logo.asset_unavailable")
            return None
        return uno.systemPathToFileUrl(logo_path)
    except Exception as error:
        log_exception("ui.brand_logo.resolve_failed", error)
        return None


def _add_brand_logo(dialog_model, context, name, x, y, size):
    """Add the packaged Majik logo when the OXT contains it."""
    image_url = _brand_logo_url(context)
    if not image_url:
        return False
    _add_control(
        dialog_model, name, "com.sun.star.awt.UnoControlImageControlModel",
        x, y, size, size, ImageURL=image_url, ScaleImage=True, Border=0,
    )
    log_diagnostic("ui.brand_logo.added")
    return True


def _insert_list_items(list_model, items):
    """Populate a UNO list-box model through its XItemList interface."""
    insert_item_text = getattr(list_model, "insertItemText", None)
    if not callable(insert_item_text):
        raise RuntimeError("LibreOffice list-box model does not expose XItemList.insertItemText().")
    for index, item in enumerate(items):
        insert_item_text(index, str(item))


def _appfont_size_to_pixels(toolkit, width, height):
    """Convert dialog-model AppFont dimensions to native XWindow pixel dimensions."""
    import uno

    device = toolkit.createScreenCompatibleDevice(1, 1)
    try:
        appfont_size = uno.createUnoStruct("com.sun.star.awt.Size")
        appfont_size.Width = int(width)
        appfont_size.Height = int(height)
        appfont_unit = uno.getConstantByName("com.sun.star.util.MeasureUnit.APPFONT")
        pixel_size = device.convertSizeToPixel(appfont_size, appfont_unit)
        pixel_width = int(pixel_size.Width)
        pixel_height = int(pixel_size.Height)
    finally:
        try:
            device.dispose()
        except Exception:
            pass

    if pixel_width <= 0 or pixel_height <= 0:
        raise RuntimeError(
            "LibreOffice returned invalid pixel dimensions ({}x{}) for AppFont size {}x{}.".format(
                pixel_width, pixel_height, width, height
            )
        )
    return pixel_width, pixel_height



def _resize_dialog(
    dialog, toolkit, parent, width, height, layout_scale=1.0,
    control_bounds=None, resize_window=True,
):
    """Resize a dialog and/or reposition children using AppFont-to-pixel conversion.

    During live wizard or collapsible-panel updates, callers can reposition child
    controls without resizing/recentering the native top-level window. This avoids
    VCL peer reflow and the brief window flash it can produce.
    """
    scale = max(0.1, min(1.0, float(layout_scale)))
    scaled_width = max(1, int(round(float(width) * scale)))
    scaled_height = max(1, int(round(float(height) * scale)))
    if resize_window:
        pixel_width, pixel_height = _appfont_size_to_pixels(
            toolkit, scaled_width, scaled_height
        )
        dialog_model = dialog.getModel()
        _set(dialog_model, "Width", scaled_width)
        _set(dialog_model, "Height", scaled_height)
        dialog.setPosSize(0, 0, pixel_width, pixel_height, 15)

    for name, bounds in (control_bounds or {}).items():
        try:
            x, y, control_width, control_height = bounds
            scaled_x = int(round(float(x) * scale))
            scaled_y = int(round(float(y) * scale))
            scaled_control_width = max(1, int(round(float(control_width) * scale)))
            scaled_control_height = max(1, int(round(float(control_height) * scale)))
            pixel_x, pixel_y = _appfont_size_to_pixels(toolkit, scaled_x, scaled_y)
            control_pixel_width, control_pixel_height = _appfont_size_to_pixels(
                toolkit, scaled_control_width, scaled_control_height
            )
            dialog.getControl(name).setPosSize(
                pixel_x, pixel_y, control_pixel_width, control_pixel_height, 15
            )
        except Exception as error:
            log_exception("ui.dialog.resize_control_failed name={!r}".format(name), error)

    if resize_window:
        _center_dialog(dialog, toolkit, parent)
        log_diagnostic(
            "ui.dialog.resized appfont={}x{} pixels={}x{} scale={:.3f}".format(
                scaled_width, scaled_height, pixel_width, pixel_height, scale
            )
        )
    else:
        log_diagnostic(
            "ui.dialog.controls_repositioned count={} fixed_window=True scale={:.3f}".format(
                len(control_bounds or {}), scale
            )
        )
    return scaled_width, scaled_height


def dialog_layout_scale(work_area, pixel_width, pixel_height, max_ratio=DIALOG_MAX_WORK_AREA_RATIO):
    """Return a downscale factor that leaves a margin inside the usable desktop area."""
    if work_area is None or pixel_width <= 0 or pixel_height <= 0:
        return 1.0
    area_width = int(getattr(work_area, "Width", 0) or 0)
    area_height = int(getattr(work_area, "Height", 0) or 0)
    if area_width <= 0 or area_height <= 0:
        return 1.0
    ratio = min(1.0, max(0.1, float(max_ratio)))
    max_width = area_width * ratio
    max_height = area_height * ratio
    return max(0.1, min(1.0, max_width / float(pixel_width), max_height / float(pixel_height)))


def _report_action_error(context, frame, operation, error):
    """Show a user-visible report when a nested UNO control callback fails."""
    code = stable_error_code("ui", "ACTION_CALLBACK")
    log_exception("error code={} operation={!r}".format(code, operation), error)
    try:
        open_error(
            context,
            frame,
            "Majik Signature encountered an unexpected error",
            code,
            "Majik Signature couldn't complete this action. No successful result "
            "should be assumed. Close this message to open the diagnostic folder.",
            "Subsystem: LibreOffice Python/UNO control callback\n"
            "Action: {}\n"
            "Exception type: {}\n"
            "The complete traceback and recent lifecycle checkpoints are recorded "
            "in the diagnostic log.".format(operation, type(error).__name__),
            auto_open_log_folder=True,
        )
    except Exception as report_error:
        log_exception("error_dialog.failed while reporting {}".format(code), report_error)
        try:
            open_diagnostic_log_directory()
        except Exception as folder_error:
            log_exception("diagnostic_folder.fallback_open_failed", folder_error)


def _listener(dialog, callback, context=None, frame=None, operation="UI action"):
    """Create a guarded listener; STANDARD buttons are closed exactly once here."""
    import unohelper
    from com.sun.star.awt import XActionListener

    class ActionListener(unohelper.Base, XActionListener):
        def actionPerformed(self, event):
            log_diagnostic("ui.action.enter operation={!r}".format(operation))
            try:
                dialog.endExecute()
                log_diagnostic("ui.action.dialog_end_execute.complete operation={!r}".format(operation))
                callback()
                log_diagnostic("ui.action.callback.complete operation={!r}".format(operation))
            except Exception as error:
                log_exception("ui.action.failure operation={!r}".format(operation), error)
                if context is not None:
                    _report_action_error(context, frame, operation, error)

        def disposing(self, event):
            return None

    return ActionListener()


def _create_dialog(context, frame, title, width=190, height=142):
    log_diagnostic("ui.create_dialog.begin title={!r}".format(title))
    manager = context.ServiceManager
    toolkit = manager.createInstanceWithContext("com.sun.star.awt.Toolkit", context)
    parent = window_peer_from_frame(frame, toolkit)
    if parent is None:
        # XControl.createPeer explicitly accepts a null parent and uses the
        # toolkit desktop window. This is the supported fallback when the
        # frame container is exposed only as XWindow, or no peer is available.
        log_diagnostic("ui.create_dialog.parent_default=toolkit_desktop")
    else:
        log_diagnostic("ui.create_dialog.parent_resolved source=frame_container")

    dialog_model = manager.createInstanceWithContext("com.sun.star.awt.UnoControlDialogModel", context)
    theme = _dialog_theme_from_peer(parent, toolkit)
    _DIALOG_THEMES[id(dialog_model)] = theme
    log_diagnostic("ui.dialog.theme source={} high_contrast={} font_scale={:.2f}".format(
        "libreoffice" if theme["host_theme"] else "majik_fallback",
        theme["high_contrast"],
        theme["font_scale"],
    ))
    _set(dialog_model, "Title", title)

    # Dialog-model dimensions use Map AppFont units. Compute the layout scale
    # from the taskbar-aware desktop work area before creating any controls.
    layout_scale = 1.0
    try:
        work_area = toolkit.getWorkArea()
        requested_pixels = _appfont_size_to_pixels(toolkit, width, height)
        layout_scale = dialog_layout_scale(work_area, *requested_pixels)
    except Exception as error:
        log_exception("ui.dialog.work_area_scale_unavailable", error)
    scaled_width = max(1, int(round(width * layout_scale)))
    scaled_height = max(1, int(round(height * layout_scale)))
    _DIALOG_LAYOUT_SCALES[id(dialog_model)] = layout_scale

    if not _set(dialog_model, "Width", scaled_width):
        raise RuntimeError("LibreOffice rejected the required dialog width.")
    if not _set(dialog_model, "Height", scaled_height):
        raise RuntimeError("LibreOffice rejected the required dialog height.")

    model_width = int(dialog_model.getPropertyValue("Width"))
    model_height = int(dialog_model.getPropertyValue("Height"))
    if model_width <= 0 or model_height <= 0:
        raise RuntimeError(
            "LibreOffice returned invalid dialog model dimensions ({}x{}).".format(
                model_width, model_height
            )
        )
    log_diagnostic(
        "ui.dialog.model_size verified={}x{}".format(model_width, model_height)
    )

    _set(dialog_model, "BackgroundColor", theme["dialog_background"])
    _set(dialog_model, "Closeable", True)
    _set(dialog_model, "Moveable", True)
    dialog = manager.createInstanceWithContext("com.sun.star.awt.UnoControlDialog", context)
    log_diagnostic(
        "ui.create_dialog.services_ready parent_peer={} requested_size={}x{} layout_scale={:.3f} actual_size={}x{}".format(
            parent is not None,
            width,
            height,
            layout_scale,
            scaled_width,
            scaled_height,
        )
    )
    return dialog, dialog_model, toolkit, parent


def _activate_dialog(dialog, dialog_model, toolkit, parent):
    # Per the XControl.createPeer contract, a null parent selects the
    # toolkit's desktop window. Do not reject that documented fallback.
    parent_mode = "frame_peer" if parent is not None else "toolkit_desktop_default"
    log_diagnostic("ui.dialog.parent_mode={}".format(parent_mode))

    log_diagnostic("ui.dialog.set_model.begin")
    if not dialog.setModel(dialog_model):
        raise RuntimeError("LibreOffice rejected the Majik Signature dialog model.")

    # Dialog-model and child-control geometry is expressed in Map AppFont units.
    # XWindow.setPosSize uses pixels, so convert with LibreOffice's own virtual
    # screen device rather than passing AppFont values directly or multiplying
    # by an assumed DPI-dependent factor.
    model_width = int(dialog_model.getPropertyValue("Width"))
    model_height = int(dialog_model.getPropertyValue("Height"))
    if model_width <= 0 or model_height <= 0:
        raise RuntimeError(
            "LibreOffice returned invalid dialog model dimensions ({}x{}).".format(
                model_width, model_height
            )
        )
    pixel_width, pixel_height = _appfont_size_to_pixels(
        toolkit, model_width, model_height
    )

    log_diagnostic(
        "ui.dialog.bounds.pre_peer.begin appfont={}x{} pixels={}x{}".format(
            model_width, model_height, pixel_width, pixel_height
        )
    )
    dialog.setPosSize(0, 0, pixel_width, pixel_height, 15)
    configured_bounds = dialog.getPosSize()
    if (
        configured_bounds.Width != pixel_width
        or configured_bounds.Height != pixel_height
    ):
        raise RuntimeError(
            "LibreOffice did not retain the requested pre-peer pixel bounds "
            "({}x{} instead of {}x{}).".format(
                configured_bounds.Width,
                configured_bounds.Height,
                pixel_width,
                pixel_height,
            )
        )
    log_diagnostic(
        "ui.dialog.bounds.pre_peer.complete pixels={}x{}".format(
            configured_bounds.Width, configured_bounds.Height
        )
    )

    log_diagnostic(
        "ui.dialog.create_peer.begin parent_peer={} mode={}".format(
            parent is not None, parent_mode
        )
    )
    dialog.createPeer(toolkit, parent)

    peer = dialog.getPeer()
    if peer is None:
        raise RuntimeError("LibreOffice did not create a native peer for the dialog.")

    bounds = dialog.getPosSize()
    if bounds.Width != pixel_width or bounds.Height != pixel_height:
        log_diagnostic(
            "ui.dialog.peer_size.mismatch native={}x{} expected_pixels={}x{}".format(
                bounds.Width, bounds.Height, pixel_width, pixel_height
            )
        )
        # Repair once after peer creation, but never allow an unverified size
        # to enter the modal paint loop.
        dialog.setPosSize(0, 0, pixel_width, pixel_height, 15)
        bounds = dialog.getPosSize()

    if bounds.Width != pixel_width or bounds.Height != pixel_height:
        raise RuntimeError(
            "LibreOffice created a dialog with unexpected native pixel bounds "
            "({}x{}; expected {}x{}).".format(
                bounds.Width, bounds.Height, pixel_width, pixel_height
            )
        )

    log_diagnostic(
        "ui.dialog.create_peer.complete native_peer=True pixels={}x{} appfont={}x{}".format(
            bounds.Width, bounds.Height, model_width, model_height
        )
    )
    _center_dialog(dialog, toolkit, parent)
    _DIALOG_LAYOUT_SCALES.pop(id(dialog_model), None)
    _DIALOG_THEMES.pop(id(dialog_model), None)


def centered_dialog_position(area, window_width, window_height):
    """Return a centered native-window origin for an (x, y, width, height) work area."""
    if area is None:
        return 0, 0
    area_x = int(getattr(area, "X", 0))
    area_y = int(getattr(area, "Y", 0))
    area_width = int(getattr(area, "Width", 0))
    area_height = int(getattr(area, "Height", 0))
    if area_width <= 0 or area_height <= 0:
        return area_x, area_y
    x = area_x + max(0, (area_width - int(window_width)) // 2)
    y = area_y + max(0, (area_height - int(window_height)) // 2)
    return x, y


def _center_dialog(dialog, toolkit, parent):
    """Center dialogs within the usable desktop area, excluding reserved taskbar space."""
    bounds = dialog.getPosSize()
    area = None
    try:
        area = toolkit.getWorkArea()
    except Exception as error:
        log_exception("ui.dialog.work_area_unavailable", error)
    if area is None and parent is not None:
        try:
            parent_bounds = parent.getPosSize()
            if parent_bounds.Width > 0 and parent_bounds.Height > 0:
                area = parent_bounds
        except Exception as error:
            log_exception("ui.dialog.center_parent_unavailable", error)
    if area is None:
        # Preserve verified native bounds when the headless or older toolkit
        # does not expose a usable owner/work area.
        return
    x, y = centered_dialog_position(area, bounds.Width, bounds.Height)
    dialog.setPosSize(x, y, bounds.Width, bounds.Height, 15)
    log_diagnostic("ui.dialog.centered x={} y={}".format(x, y))


def _show(context, frame, title, message):
    """Show a branded information dialog; center the About panel."""
    from .ui_components import add_button, add_title, add_heading, add_description, add_text

    is_about = title == "About Majik Signature"
    if is_about:
        dialog, model, toolkit, parent = _create_dialog(
            context, frame, title, width=276, height=260
        )
        logo_size = 32
        logo_x = (276 - logo_size) // 2
        _add_brand_logo(model, context, "brand_logo", logo_x, 8, logo_size)
        add_title(
            model, "brand", "MAJIK SIGNATURE", 12, 44, 252, 16,
            color=BRAND_ORANGE, font=_font_descriptor(12, True), Align=1,
        )
        add_description(
            model, "tagline", "Sign. Verify. Trust the Chain.",
            12, 62, 252, 13, color=INK, Align=1,
        )
        add_description(
            model, "brand_tagline", "Just like Majik", 12, 77, 252, 12,
            color=BRAND_ORANGE, Align=1,
        )
        _add_control(
            model, "message", "com.sun.star.awt.UnoControlEditModel",
            14, 95, 248, 132, Text=message, ReadOnly=True, MultiLine=True,
            Border=1, HScroll=False, VScroll=True, BackgroundColor=WARM_SURFACE,
            TextColor=INK, FontDescriptor=_font_descriptor(9),
        )
        add_button(
            model, "desktop_download", "Get Majik Signature for Desktop",
            12, 234, 194, 17, variant="secondary",
        )
        add_button(
            model, "close", "Close", 214, 234, 50, 17,
            variant="primary", default=True,
        )
    else:
        dialog, model, toolkit, parent = _create_dialog(
            context, frame, title, width=178, height=104
        )
        add_title(
            model, "brand", "MAJIK SIGNATURE", 12, 10, 150, 13,
            color=BRAND_ORANGE, font=_font_descriptor(12, True),
        )
        add_description(
            model, "message", message, 12, 31, 152, 43,
            color=INK, VerticalAlign=1,
        )
        add_button(
            model, "close", "Close", 118, 78, 46, 16,
            variant="primary", default=True,
        )

    _activate_dialog(dialog, model, toolkit, parent)
    dialog.getControl("close").addActionListener(_listener(
        dialog, lambda: None, context, frame, "information close"
    ))
    if is_about:
        dialog.getControl("desktop_download").addActionListener(_listener(
            dialog,
            lambda: open_url(DESKTOP_DOWNLOAD_URL),
            context,
            frame,
            "About desktop download link",
        ))
    try:
        log_diagnostic("ui.information.execute.begin about={}".format(is_about))
        dialog.execute()
        log_diagnostic("ui.information.execute.complete about={}".format(is_about))
    finally:
        dialog.dispose()
def open_information(context, frame, title, message):
    """Show a small branded information dialog."""
    _show(context, frame, title, message)


def choose_signed_output_conflict(
    context, frame, signed_output_path, sidecar_path, sidecar_exists
):
    """Ask how to resolve an existing Signed_ document without overwriting it silently."""
    from .ui_components import add_button, add_title, add_heading, add_description, add_text
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Signed output already exists", width=340, height=176
    )
    action_text = (
        "Replace only the existing .mjksig sidecar. The Signed_ document itself will remain "
        "unchanged, and the new signature will cover its current bytes."
        if sidecar_exists
        else "Create a new .mjksig sidecar for the existing Signed_ document. The document "
        "itself will remain unchanged."
    )
    message = (
        "A Signed_ document already exists:\n{}\n\n{}\n\n"
        "Or choose another folder to create a fresh Signed_ copy from the currently saved "
        "Writer document."
    ).format(signed_output_path, action_text)
    add_heading(
        model, "brand", "MAJIK SIGNATURE  ·  OUTPUT CONFLICT",
        12, 10, 316, 14, color=BRAND_ORANGE,
        font=_font_descriptor(11, True),
    )
    add_description(
        model, "message", message, 12, 31, 316, 64,
        color=INK, VerticalAlign=1,
    )
    replace_label = "Overwrite .mjksig" if sidecar_exists else "Create .mjksig"
    add_button(model, "replace", replace_label, 12, 111, 112, 20, variant="secondary")
    add_button(
        model, "different_folder", "Choose Different Folder",
        132, 111, 148, 20, variant="primary",
    )
    add_button(model, "cancel", "Cancel", 288, 111, 40, 20, variant="secondary")
    _activate_dialog(dialog, model, toolkit, parent)
    selection = {"value": "cancel"}
    dialog.getControl("replace").addActionListener(_listener(
        dialog, lambda: selection.update(value="replace"),
        context, frame, "signed output replace sidecar choice",
    ))
    dialog.getControl("different_folder").addActionListener(_listener(
        dialog, lambda: selection.update(value="folder"),
        context, frame, "signed output choose folder choice",
    ))
    dialog.getControl("cancel").addActionListener(_listener(
        dialog, lambda: selection.update(value="cancel"),
        context, frame, "signed output conflict cancel",
    ))
    try:
        log_diagnostic("ui.signed_output_conflict.execute.begin sidecar_exists={}".format(sidecar_exists))
        dialog.execute()
        return selection["value"]
    finally:
        dialog.dispose()


def choose_sealed_output_conflict(context, frame, sealed_output_path):
    """Ask before replacing an existing Sealed_ sidecar or choosing another folder."""
    from .ui_components import add_button, add_title, add_heading, add_description, add_text
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Sealed output already exists", width=360, height=176
    )
    message = (
        "A sealed signature file already exists:\n{}\n\n"
        "Overwrite this Sealed_ file, or choose a different folder. "
        "The original .mjksig file will always be preserved."
    ).format(sealed_output_path)
    add_heading(
        model, "brand", "MAJIK SIGNATURE  ·  SEAL OUTPUT",
        12, 10, 336, 14, color=BRAND_ORANGE,
        font=_font_descriptor(11, True),
    )
    add_description(
        model, "message", message, 12, 31, 336, 62,
        color=INK, VerticalAlign=1,
    )
    add_button(model, "replace", "Overwrite Sealed File", 12, 111, 132, 20, variant="secondary")
    add_button(
        model, "different_folder", "Choose Different Folder",
        152, 111, 148, 20, variant="primary",
    )
    add_button(model, "cancel", "Cancel", 308, 111, 40, 20, variant="secondary")
    _activate_dialog(dialog, model, toolkit, parent)
    selection = {"value": "cancel"}
    dialog.getControl("replace").addActionListener(_listener(
        dialog, lambda: selection.update(value="replace"),
        context, frame, "sealed output replace choice",
    ))
    dialog.getControl("different_folder").addActionListener(_listener(
        dialog, lambda: selection.update(value="folder"),
        context, frame, "sealed output choose folder choice",
    ))
    dialog.getControl("cancel").addActionListener(_listener(
        dialog, lambda: selection.update(value="cancel"),
        context, frame, "sealed output conflict cancel",
    ))
    try:
        log_diagnostic("ui.sealed_output_conflict.execute.begin")
        dialog.execute()
        return selection["value"]
    finally:
        dialog.dispose()


def open_information_action(context, frame, title, message, action_label, action_callback):
    """Show a success message with one explicit follow-up action and a close button."""
    from .ui_components import add_button, add_title, add_heading, add_description, add_text
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, title, width=280, height=126
    )
    add_title(
        model, "brand", "MAJIK SIGNATURE", 12, 8, 256, 13,
        color=BRAND_ORANGE, font=_font_descriptor(12, True),
    )
    add_description(
        model, "message", str(message)[:1200], 12, 27, 256, 56,
        color=INK, VerticalAlign=1,
    )
    add_button(model, "action", action_label, 12, 94, 176, 18, variant="secondary")
    add_button(
        model, "close", "Close", 208, 94, 60, 18,
        variant="primary", default=True,
    )
    _activate_dialog(dialog, model, toolkit, parent)
    dialog.getControl("action").addActionListener(
        _listener(dialog, action_callback, context, frame, "success dialog action")
    )
    dialog.getControl("close").addActionListener(
        _listener(dialog, lambda: None, context, frame, "success dialog close")
    )
    try:
        log_diagnostic("ui.success_action.execute.begin title={!r}".format(title))
        dialog.execute()
    finally:
        dialog.dispose()


def confirm_save_before_signing(context, frame, document_title=None):
    """Ask permission to save a new document before opening the signing wizard."""
    from .ui_components import add_button, add_title, add_heading, add_description

    rendered_title = str(document_title or "Untitled document").strip() or "Untitled document"
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Save document before signing", width=350, height=148
    )
    add_title(
        model, "brand", "MAJIK SIGNATURE",
        12, 8, 326, 14, color=BRAND_ORANGE,
        font=_font_descriptor(11, True),
    )
    add_heading(
        model, "heading", "SAVE BEFORE SIGNING",
        12, 29, 326, 14, color=INK,
    )
    add_description(
        model,
        "message",
        (
            "“{}” has not been saved to a local file yet. Save it now before "
            "opening the signing wizard? Signing will continue only after "
            "LibreOffice confirms a local save."
        ).format(rendered_title),
        12, 49, 326, 46,
        color=INK,
    )
    add_button(
        model, "save", "Save and continue",
        142, 112, 126, 22, variant="primary", default=True,
    )
    add_button(
        model, "cancel", "Cancel",
        276, 112, 62, 22, variant="secondary",
    )
    _activate_dialog(dialog, model, toolkit, parent)
    state = {"save": False}
    dialog.getControl("save").addActionListener(
        _listener(
            dialog, lambda: state.update(save=True),
            context, frame, "save document before signing",
        )
    )
    dialog.getControl("cancel").addActionListener(
        _listener(
            dialog, lambda: state.update(save=False),
            context, frame, "cancel save before signing",
        )
    )
    try:
        dialog.execute()
        return state["save"]
    finally:
        dialog.dispose()


def _copy_diagnostic_log_to_clipboard(context):
    """Copy the bounded diagnostic text using LibreOffice's system clipboard service."""
    import uno
    import unohelper
    from com.sun.star.datatransfer import XTransferable

    text = diagnostic_log_text()
    flavor = uno.createUnoStruct("com.sun.star.datatransfer.DataFlavor")
    flavor.MimeType = "text/plain;charset=utf-16"
    flavor.HumanPresentableName = "Unicode Text"
    flavor.DataType = uno.getTypeByName("string")

    class TextTransferable(unohelper.Base, XTransferable):
        def getTransferData(self, requested_flavor):
            if not self.isDataFlavorSupported(requested_flavor):
                raise ValueError("Unsupported clipboard data flavor")
            return text

        def getTransferDataFlavors(self):
            return (flavor,)

        def isDataFlavorSupported(self, requested_flavor):
            return getattr(requested_flavor, "MimeType", "") == flavor.MimeType

    clipboard = context.ServiceManager.createInstanceWithContext(
        "com.sun.star.datatransfer.clipboard.SystemClipboard", context
    )
    clipboard.setContents(TextTransferable(), None)


def open_error(
    context,
    frame,
    title,
    error_code,
    message,
    technical_details,
    auto_open_log_folder=False,
):
    """Show a structured error with support code, explanation, and log access.

    Unexpected internal errors may request automatic log-folder opening after
    the dialog closes. Expected operation failures leave that action explicit.
    """
    from .ui_components import add_button, add_title, add_heading, add_description, add_text
    log_path = diagnostic_log_path()
    state = {"open_logs": False, "copy_logs": False}
    dialog = None

    try:
        dialog, model, toolkit, parent = _create_dialog(
            context, frame, title, width=290, height=207
        )
        add_title(
            model, "brand", "MAJIK SIGNATURE  ·  ERROR REPORT",
            12, 8, 266, 13, color=BRAND_ORANGE,
            font=_font_descriptor(12, True),
        )
        add_heading(
            model, "heading", "WE COULDN'T COMPLETE THIS ACTION",
            12, 27, 266, 12, color=INK, font=_font_descriptor(10, True),
        )
        add_text(
            model, "code", "ERROR CODE   {}".format(error_code),
            12, 42, 266, 13, role="caption", color=0x9B3426,
            font=_font_descriptor(10, True),
        )
        add_description(
            model, "message", str(message)[:900], 12, 59, 266, 32,
            color=INK, VerticalAlign=1,
        )
        add_heading(
            model, "technical_heading", "TECHNICAL EXPLANATION",
            12, 96, 266, 11, color=BRAND_ORANGE,
            font=_font_descriptor(9, True),
        )
        add_description(
            model, "technical", str(technical_details)[:1100],
            12, 109, 266, 40, color=MUTED_INK, VerticalAlign=1,
        )
        add_description(
            model, "log_path", "DIAGNOSTIC LOG\\n{}".format(log_path),
            12, 153, 266, 20, color=MUTED_INK,
        )
        if auto_open_log_folder:
            add_description(
                model, "auto_open_note",
                "The diagnostics folder will open after you close this message.",
                12, 175, 226, 10, color=MUTED_INK,
            )
        add_button(model, "open_logs", "Open Log Folder", 12, 184, 92, 16, variant="secondary")
        add_button(model, "copy_logs", "Copy Log Text", 112, 184, 92, 16, variant="secondary")
        add_button(
            model, "close", "Close", 224, 184, 54, 16,
            variant="primary", default=True,
        )
        _activate_dialog(dialog, model, toolkit, parent)
        dialog.getControl("open_logs").addActionListener(
            _listener(dialog, lambda: state.update(open_logs=True))
        )
        dialog.getControl("copy_logs").addActionListener(
            _listener(dialog, lambda: state.update(copy_logs=True))
        )
        dialog.getControl("close").addActionListener(
            _listener(dialog, lambda: None)
        )
        log_diagnostic("ui.error_dialog.execute.begin code={}".format(error_code))
        dialog.execute()
        log_diagnostic("ui.error_dialog.execute.complete code={}".format(error_code))
    finally:
        if dialog is not None:
            try:
                dialog.dispose()
            except Exception as error:
                log_exception("ui.error_dialog.dispose_failed", error)

    if state["copy_logs"]:
        try:
            _copy_diagnostic_log_to_clipboard(context)
            log_diagnostic("diagnostic_log.copied_to_clipboard")
        except Exception as error:
            log_exception("diagnostic_log.copy_failed", error)
            _show(
                context,
                frame,
                "Could not copy diagnostic log",
                "LibreOffice could not place the diagnostic text on the clipboard. "
                "Use Open Log Folder to access the file directly.",
            )

    if state["open_logs"] or auto_open_log_folder:
        try:
            opened_directory = open_diagnostic_log_directory()
            log_diagnostic("diagnostic_folder.opened path={!r}".format(opened_directory))
        except Exception as error:
            log_exception("diagnostic_folder.open_failed", error)


def _home_selected_index(accounts, selected_fingerprint):
    """Prefer the persisted account; otherwise highlight the first account without unlocking it."""
    if selected_fingerprint:
        for index, account in enumerate(accounts):
            if account.get("fingerprint") == selected_fingerprint:
                return index
    return 0 if accounts else -1


def _home_account_label(account):
    """Return a compact display label for the home-panel key selector."""
    label = str(account.get("label") or "Majik Key").strip() or "Majik Key"
    if len(label) > 32:
        label = label[:29].rstrip() + "…"
    if account.get("locked"):
        state = "LOCKED"
    elif account.get("can_sign_with_default_hybrid_profile"):
        state = "READY"
    else:
        state = "SETUP NEEDED"
    return "{}  ·  {}".format(label, state)


def _home_account_status(account, fallback_status=None):
    """Explain the currently selected key state in language suitable for the dashboard."""
    if account is None:
        return fallback_status or (
            "NO LOCAL KEY ACCOUNT\nCreate or import a Majik Key to begin signing."
        )
    label = str(account.get("label") or "Majik Key")
    if account.get("locked"):
        return (
            "SELECTED KEY  ·  {}\nLOCKED  ·  Your passphrase will be requested when you sign."
        ).format(label)
    if account.get("can_sign_with_default_hybrid_profile"):
        return (
            "SELECTED KEY  ·  {}\nREADY TO SIGN  ·  Your hybrid signing keys are available."
        ).format(label)
    missing = ", ".join(account.get("missing_hybrid_signing_keys") or [])
    detail = "Missing required keys: {}.".format(missing) if missing else (
        "This account is not ready for the default hybrid signing profile."
    )
    return "SELECTED KEY  ·  {}\nSETUP NEEDED  ·  {}".format(label, detail)


def about_message():
    """Return concise product and company information for the native About panel."""
    return (
        "Majik Signature is a free desktop platform for signing and verifying digital files. "
        "It helps people verify signatures and detect whether signed "
        "content has changed—from contracts and PDFs to photographs, videos, source code, "
        "and software releases. Signer identity can be compared against a separately trusted key.\n\n"
        "Hybrid digital signatures combine Ed25519 with ML-DSA-87 (NIST FIPS 204). Core signing "
        "and verification run locally and can work offline. Your private signing keys stay on "
        "your device, and detached .mjksig signatures preserve the original file bytes.\n\n"
        "This LibreOffice extension brings local detached signing and verification to Writer.\n\n"
        "Powered by the Majikah SDK.\n\n"
        "Majikah Solutions OPC is a Philippine software and cryptographic technology company "
        "building privacy-first products, practical security infrastructure, and digital "
        "solutions for individuals, creators, professionals, businesses, and organizations. "
        "Its ecosystem includes products for digital signing, private communication, "
        "cryptographic identity, verifiable ownership, and business workflows.\n\n"
        "Founded by Josef Elijah \"Zelijah\" Fabian.\n\n"
        "Version {}  ·  Apache 2.0\n"
        "© 2026 Majikah Solutions OPC. All rights reserved.\n"
        "signature.majikah.solutions"
    ).format(EXTENSION_VERSION)

def open_home(
    context,
    frame,
    status_text=None,
    manage_keys_callback=None,
    sign_document_callback=None,
    verify_document_callback=None,
    seal_document_callback=None,
    manage_trust_callback=None,
    about_callback=None,
    accounts=None,
    selected_fingerprint=None,
    account_select_callback=None,
    account_setup_available=True,
):
    """Show the Majik command center with one primary action row and stacked utilities."""
    from .ui_components import (
        add_button, add_description, add_heading, add_list_item_selector, add_title,
    )

    accounts = list(accounts or [])
    width, height = 302, 282
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Majik Signature", width=width, height=height
    )
    has_logo = _add_brand_logo(model, context, "brand_logo", 12, 8, 36)
    brand_x = 58 if has_logo else 12
    brand_width = 232 if has_logo else 278
    add_title(
        model, "brand", "MAJIK SIGNATURE",
        brand_x, 12, brand_width, 15, color=BRAND_ORANGE,
        font=_font_descriptor(13, True),
    )
    add_description(
        model, "tagline", "Sign. Verify. Trust the Chain.",
        brand_x, 30, brand_width, 12, color=INK,
    )
    add_description(
        model, "brand_tagline", "Just like Majik.",
        brand_x, 43, brand_width, 11, color=BRAND_ORANGE,
    )

    add_heading(
        model, "key_selector_label", "SELECT AN ACCOUNT",
        12, 58, 278, 11, font=_font_descriptor(9, True),
    )

    add_list_item_selector(
        model, "accounts", (_home_account_label(item) for item in accounts),
        12, 72, 278, max_height=44, max_visible_items=2,
        help_text="Choose the local Majik Key used by Sign and Seal.",
        HighlightColor=HOME_HIGHLIGHT_COLOR,
        HighlightTextColor=HOME_HIGHLIGHT_TEXT_COLOR,
    )

    add_description(
        model, "status_panel", status_text or (
            "LOCAL SIGNING  ·  PRIVATE KEYS STAY ON THIS DEVICE"
        ),
        12, 122, 278, 32, BackgroundColor=WARM_SURFACE,
    )

    show_setup = not accounts and bool(account_setup_available)
    if accounts:
        actions = (
            ("sign_document", "Sign", 12, 165, 88, 24, sign_document_callback is not None),
            ("verify_document", "Verify", 107, 165, 88, 24, verify_document_callback is not None),
            ("seal_document", "Seal", 202, 165, 88, 24, seal_document_callback is not None),
            ("manage_keys", "Manage Keys", 12, 198, 133, 22, True),
            ("manage_trust", "Manage Contacts", 157, 198, 133, 22, manage_trust_callback is not None),
            ("about", "About", 101, 229, 100, 22, True),
        )
    else:
        empty_actions = []
        if show_setup:
            empty_actions.append(
                ("setup_account", "Click here to setup your account", 12, 72, 278, 30, True)
            )
            verify_y, utility_y = 116, 150
        else:
            verify_y, utility_y = 165, 198
        if verify_document_callback is not None:
            empty_actions.append(
                ("verify_document", "Verify", 12, verify_y, 278, 24, True)
            )
        if manage_trust_callback is not None:
            empty_actions.append(
                ("manage_trust", "Manage Contacts", 12, utility_y, 133, 22, True)
            )
        empty_actions.append(("about", "About", 157, utility_y, 133, 22, True))
        actions = tuple(empty_actions)
    callbacks = {
        "manage_keys": manage_keys_callback or (lambda fingerprint=None: open_information(
            context, frame, "Key management", "The local key service is not connected."
        )),
        "about": about_callback or (lambda: open_information(
            context, frame, "About Majik Signature", about_message()
        )),
    }
    if show_setup:
        callbacks["setup_account"] = lambda: callbacks["manage_keys"](None)
    if sign_document_callback is not None:
        callbacks["sign_document"] = sign_document_callback
    if verify_document_callback is not None:
        callbacks["verify_document"] = verify_document_callback
    if seal_document_callback is not None:
        callbacks["seal_document"] = seal_document_callback
    if manage_trust_callback is not None:
        callbacks["manage_trust"] = manage_trust_callback

    for name, label, x, y, button_width, button_height, enabled in actions:
        add_button(
            model, name, label, x, y, button_width, button_height,
            variant="primary" if name in ("sign_document", "setup_account") and enabled else "secondary",
            enabled=enabled,
            default=name in ("sign_document", "setup_account"),
        )

    add_description(
        model, "footer", "YOUR KEYS STAY LOCAL  ·  VERIFY ANYWHERE",
        12, 260 if accounts else 204, 278, 11, Align=1,
    )

    try:
        _activate_dialog(dialog, model, toolkit, parent)
        account_control = dialog.getControl("accounts")
        status_control = dialog.getControl("status_panel")
        setup_control = dialog.getControl("setup_account") if show_setup else None
        selected_index = _home_selected_index(accounts, selected_fingerprint)

        def current_account():
            try:
                index = int(account_control.getSelectedItemPos())
            except Exception:
                index = -1
            return accounts[index] if 0 <= index < len(accounts) else None

        def sync_account_status():
            account = current_account()
            status_control.setText(_home_account_status(account, status_text))

        if accounts:
            account_control.setVisible(True)
            dialog.getControl("key_selector_label").setVisible(True)
            status_control.setVisible(True)
            account_control.selectItemPos(selected_index, True)
            sync_account_status()
            try:
                import unohelper
                from com.sun.star.awt import XItemListener

                class HomeAccountSelectionListener(unohelper.Base, XItemListener):
                    def itemStateChanged(self, event):
                        account = current_account()
                        if account is not None and account_select_callback is not None:
                            fingerprint = account.get("fingerprint")
                            try:
                                account_select_callback(fingerprint)
                                log_diagnostic(
                                    "ui.home.account.selected fingerprint={!r}".format(
                                        fingerprint
                                    )
                                )
                            except Exception as error:
                                log_exception("ui.home.account.select_failed", error)
                                _report_action_error(
                                    context, frame, "home account selection", error
                                )
                        sync_account_status()

                    def disposing(self, event):
                        return None

                account_selection_listener = HomeAccountSelectionListener()
                account_control.addItemListener(account_selection_listener)
            except Exception as error:
                log_exception("ui.home.account_listener_registration_failed", error)
        else:
            account_control.setVisible(False)
            dialog.getControl("key_selector_label").setVisible(False)
            if setup_control is not None:
                setup_control.setVisible(True)
            status_control.setVisible(not show_setup)

        def selected_fingerprint_for_action():
            account = current_account()
            return account.get("fingerprint") if account else None

        def require_selected_key(action):
            fingerprint = selected_fingerprint_for_action()
            if not fingerprint:
                open_information(
                    context, frame, "Select a Majik Key",
                    "Create or import a local Majik Key, then select it before {}.".format(action),
                )
                return None
            return fingerprint

        def run_manage_keys():
            callbacks["manage_keys"](selected_fingerprint_for_action())

        def run_setup_account():
            callbacks["setup_account"]()

        def run_sign():
            fingerprint = require_selected_key("signing")
            if fingerprint:
                callbacks["sign_document"](fingerprint)

        def run_seal():
            fingerprint = require_selected_key("sealing")
            if fingerprint:
                callbacks["seal_document"](fingerprint)

        action_callbacks = {
            "sign_document": run_sign,
            "verify_document": callbacks.get("verify_document"),
            "seal_document": run_seal,
            "manage_keys": run_manage_keys,
            "setup_account": run_setup_account if show_setup else None,
            "manage_trust": callbacks.get("manage_trust"),
            "about": callbacks["about"],
        }
        for name, _, _, _, _, _, _ in actions:
            callback = action_callbacks.get(name)
            if callback is not None:
                dialog.getControl(name).addActionListener(
                    _listener(
                        dialog, callback, context, frame,
                        "dashboard button {}".format(name),
                    )
                )
        log_diagnostic(
            "ui.dashboard.execute.begin account_count={} selected_index={}".format(
                len(accounts), selected_index
            )
        )
        dialog.execute()
        log_diagnostic("ui.dashboard.execute.complete")
    finally:
        log_diagnostic("ui.dashboard.dispose.begin")
        dialog.dispose()
        log_diagnostic("ui.dashboard.dispose.complete")

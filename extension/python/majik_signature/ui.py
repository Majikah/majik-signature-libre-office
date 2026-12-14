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

from .uno_helpers import log_diagnostic, window_peer_from_frame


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


def _font_descriptor(height=10, bold=False):
    import uno
    descriptor = uno.createUnoStruct("com.sun.star.awt.FontDescriptor")
    descriptor.Name = FONT_NAME
    descriptor.Height = height
    descriptor.Weight = 150.0 if bold else 100.0
    return descriptor


def _add_control(dialog_model, name, service, x, y, width, height, label="", **properties):
    control = dialog_model.createInstance(service)
    _set(control, "Name", name)
    _set(control, "PositionX", x * 100)
    _set(control, "PositionY", y * 100)
    _set(control, "Width", width * 100)
    _set(control, "Height", height * 100)
    if label:
        _set(control, "Label", label)
    for key, value in properties.items():
        _set(control, key, value)
    if "FontDescriptor" not in properties:
        _set(control, "FontDescriptor", _font_descriptor())
    dialog_model.insertByName(name, control)
    return control


def _listener(dialog, callback):
    """Create a real UNO XActionListener without importing UNO during unit tests."""
    import unohelper
    from com.sun.star.awt import XActionListener

    class ActionListener(unohelper.Base, XActionListener):
        def actionPerformed(self, event):
            dialog.endExecute()
            callback()

        def disposing(self, event):
            return None

    return ActionListener()


def _create_dialog(context, frame, title, width=190, height=142):
    log_diagnostic("ui.create_dialog.begin title={!r}".format(title))
    manager = context.ServiceManager
    dialog_model = manager.createInstanceWithContext("com.sun.star.awt.UnoControlDialogModel", context)
    _set(dialog_model, "Title", title)
    _set(dialog_model, "Width", width * 100)
    _set(dialog_model, "Height", height * 100)
    _set(dialog_model, "BackgroundColor", WARM_BACKGROUND)
    _set(dialog_model, "Closeable", True)
    _set(dialog_model, "Moveable", True)
    dialog = manager.createInstanceWithContext("com.sun.star.awt.UnoControlDialog", context)
    toolkit = manager.createInstanceWithContext("com.sun.star.awt.Toolkit", context)
    parent = window_peer_from_frame(frame)
    log_diagnostic("ui.create_dialog.services_ready parent_peer={}".format(parent is not None))
    return dialog, dialog_model, toolkit, parent


def _activate_dialog(dialog, dialog_model, toolkit, parent):
    log_diagnostic("ui.dialog.set_model.begin")
    dialog.setModel(dialog_model)
    log_diagnostic("ui.dialog.create_peer.begin parent_peer={}".format(parent is not None))
    dialog.createPeer(toolkit, parent)
    log_diagnostic("ui.dialog.create_peer.complete")


def _show(context, frame, title, message):
    dialog, model, toolkit, parent = _create_dialog(context, frame, title, width=178, height=104)
    _add_control(model, "brand", "com.sun.star.awt.UnoControlFixedTextModel", 12, 10, 150, 13,
        "MAJIK SIGNATURE", TextColor=BRAND_ORANGE, FontDescriptor=_font_descriptor(12, True))
    _add_control(model, "message", "com.sun.star.awt.UnoControlFixedTextModel", 12, 31, 152, 43,
        message, TextColor=INK, MultiLine=True, VerticalAlign=1)
    _add_control(model, "close", "com.sun.star.awt.UnoControlButtonModel", 118, 78, 46, 16,
        "Close", DefaultButton=True, PushButtonType=1, BackgroundColor=BRAND_ORANGE, TextColor=WHITE)
    _activate_dialog(dialog, model, toolkit, parent)
    dialog.getControl("close").addActionListener(_listener(dialog, lambda: None))
    try:
        log_diagnostic("ui.information.execute.begin")
        dialog.execute()
        log_diagnostic("ui.information.execute.complete")
    finally:
        dialog.dispose()


def open_information(context, frame, title, message):
    """Show a small branded information dialog."""
    _show(context, frame, title, message)


def open_home(context, frame, status_text=None, manage_keys_callback=None, sign_document_callback=None, verify_document_callback=None, manage_trust_callback=None):
    """Show the initial Majik Signature command center."""
    dialog, model, toolkit, parent = _create_dialog(context, frame, "Majik Signature", width=206, height=194)
    _add_control(model, "brand", "com.sun.star.awt.UnoControlFixedTextModel", 12, 9, 180, 15,
        "MAJIK SIGNATURE", TextColor=BRAND_ORANGE, FontDescriptor=_font_descriptor(13, True))
    _add_control(model, "tagline", "com.sun.star.awt.UnoControlFixedTextModel", 12, 27, 180, 12,
        "Sign. Verify. Trust the Chain.", TextColor=INK)
    _add_control(model, "status_panel", "com.sun.star.awt.UnoControlFixedTextModel", 12, 47, 180, 37,
        status_text or "RUST BRIDGE  ·  NOT CONNECTED\nInstall the platform-matched extension package to enable local key management.",
        BackgroundColor=WARM_SURFACE, TextColor=MUTED_INK, MultiLine=True)
    actions = (
        ("manage_keys", "Manage Keys", 12, 94, 84, 19, True),
        ("sign_document", "Sign Document", 104, 94, 88, 19, sign_document_callback is not None),
        ("verify_document", "Verify Document", 12, 119, 88, 19, verify_document_callback is not None),
        ("about", "About", 104, 119, 88, 19, True),
        ("manage_trust", "Manage Trusted Signers", 12, 145, 180, 19, manage_trust_callback is not None),
    )
    callbacks = {
        "manage_keys": manage_keys_callback or (lambda: open_information(
            context, frame, "Key management", "The local Rust bridge is not connected.")),
        "about": lambda: open_information(context, frame, "About Majik Signature",
            "Majik Signature for LibreOffice\n\nLocal-first document signing and verification, "
            "powered by Majikah's Rust SDKs.\n\nPre-alpha · Apache-2.0"),
    }
    if sign_document_callback is not None:
        callbacks["sign_document"] = sign_document_callback
    if verify_document_callback is not None:
        callbacks["verify_document"] = verify_document_callback
    if manage_trust_callback is not None:
        callbacks["manage_trust"] = manage_trust_callback
    for name, label, x, y, width, height, enabled in actions:
        _add_control(model, name, "com.sun.star.awt.UnoControlButtonModel", x, y, width, height, label,
            Enabled=enabled, BackgroundColor=BRAND_ORANGE if enabled else WARM_SURFACE,
            TextColor=WHITE if enabled else MUTED_INK)
    _add_control(model, "footer", "com.sun.star.awt.UnoControlFixedTextModel", 12, 171, 180, 10,
        "MAJIKAH  ·  LOCAL-FIRST  ·  PRE-ALPHA", TextColor=MUTED_INK)
    _activate_dialog(dialog, model, toolkit, parent)
    for name in ("manage_keys", "sign_document", "verify_document", "manage_trust", "about"):
        if name in callbacks:
            dialog.getControl(name).addActionListener(_listener(dialog, callbacks[name]))
    dialog.execute()
    dialog.dispose()

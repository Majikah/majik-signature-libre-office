"""Non-blocking branded startup overlay for cold Rust bridge initialization."""

import threading

from .ui import (
    BRAND_ORANGE,
    INK,
    MUTED_INK,
    WARM_BACKGROUND,
    _activate_dialog,
    _add_brand_logo,
    _add_control,
    _create_dialog,
    _font_descriptor,
)
from .ui_thread import post_to_main_thread
from .uno_helpers import log_diagnostic, log_exception


def start_startup_overlay(context, frame, initializer, on_complete):
    """Show a native spinner while the initializer runs off the LibreOffice UI thread.

    The on_complete(result, error) callback is always invoked through LibreOffice's
    UI callback queue. The worker never creates or manipulates UNO controls.
    """
    if not callable(initializer) or not callable(on_complete):
        raise TypeError("initializer and on_complete must be callable")

    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Starting Majik Signature", width=320, height=212
    )
    _add_control(
        model, "background", "com.sun.star.awt.UnoControlFixedTextModel",
        0, 0, 320, 212, "", BackgroundColor=WARM_BACKGROUND,
    )
    _add_brand_logo(model, context, "brand_logo", 134, 14, 52)
    _add_control(
        model, "brand", "com.sun.star.awt.UnoControlFixedTextModel",
        16, 76, 288, 18, "MAJIK SIGNATURE",
        TextColor=BRAND_ORANGE, FontDescriptor=_font_descriptor(12, True), Align=1,
    )
    _add_control(
        model, "headline", "com.sun.star.awt.UnoControlFixedTextModel",
        16, 99, 288, 16, "Preparing your local key service",
        TextColor=INK, FontDescriptor=_font_descriptor(10, True), Align=1,
    )
    _add_control(
        model, "detail", "com.sun.star.awt.UnoControlFixedTextModel",
        16, 119, 288, 28, "Loading encrypted account metadata.\nYour keys remain on this device.",
        TextColor=MUTED_INK, FontDescriptor=_font_descriptor(8), MultiLine=True, Align=1,
    )
    _add_control(
        model, "spinner", "com.sun.star.awt.SpinningProgressControlModel",
        140, 158, 40, 40, "",
        StepTime=90, AutoRepeat=True,
    )
    model.setPropertyValue("Closeable", False)
    model.setPropertyValue("Moveable", False)

    _activate_dialog(dialog, model, toolkit, parent)
    dialog.setVisible(True)
    log_diagnostic("ui.startup_splash.visible")

    state = {"closed": False}

    def complete(result, error):
        if state["closed"]:
            return
        state["closed"] = True
        try:
            dialog.setVisible(False)
        except Exception:
            pass
        try:
            dialog.dispose()
        finally:
            log_diagnostic("ui.startup_splash.disposed")
        on_complete(result, error)

    def worker():
        try:
            result = initializer()
            error = None
        except Exception as caught:
            result = None
            error = caught
        try:
            post_to_main_thread(
                context,
                lambda: complete(result, error),
            )
        except Exception as callback_error:
            log_exception("ui.startup_splash.callback_queue_failed", callback_error)
            if error is not None:
                log_exception("ui.startup_splash.initialization_failed", error)

    threading.Thread(
        target=worker,
        name="majik-signature-startup",
        daemon=True,
    ).start()

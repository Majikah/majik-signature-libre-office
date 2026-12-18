"""Non-blocking branded startup overlay for cold Rust bridge initialization."""

import threading

from .ui import (
    _activate_dialog,
    _add_brand_logo,
    _add_control,
    _create_dialog,
)
from .ui_components import add_title, add_heading, add_description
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
    _add_brand_logo(model, context, "brand_logo", 134, 14, 52)
    add_title(
        model, "brand", "MAJIK SIGNATURE",
        16, 76, 288, 18, Align=1,
    )
    add_heading(
        model, "headline", "Preparing your local key service",
        16, 99, 288, 16, Align=1,
    )
    add_description(
        model, "detail",
        "Loading encrypted account metadata.\nYour keys remain on this device.",
        16, 119, 288, 28, Align=1,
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

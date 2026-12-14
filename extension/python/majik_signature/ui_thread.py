"""Marshal UNO callbacks onto LibreOffice's VCL/UI event loop.

UNO UI controls and modal dialogs must be created and executed on the office UI
thread. Protocol-handler callbacks may arrive on a remote UNO dispatch thread,
so this module uses the built-in AsyncCallback service to defer UI work safely.
"""

import threading


_PENDING_CALLBACKS = []
_PENDING_LOCK = threading.Lock()


def post_to_main_thread(context, callback):
    """Schedule *callback* on LibreOffice's main UI thread without blocking dispatch."""
    if not callable(callback):
        raise TypeError("callback must be callable")

    import unohelper
    from com.sun.star.awt import XCallback

    service = context.ServiceManager.createInstanceWithContext(
        "com.sun.star.awt.AsyncCallback", context
    )
    if service is None:
        raise RuntimeError("LibreOffice did not provide the AsyncCallback service")

    class _MainThreadCallback(unohelper.Base, XCallback):
        """Keep the Python callback and UNO service alive until notification."""

        def __init__(self, target, async_service):
            self._target = target
            self._async_service = async_service

        def notify(self, data):
            target = self._target
            try:
                if target is not None:
                    target()
            finally:
                self._target = None
                self._async_service = None
                with _PENDING_LOCK:
                    try:
                        _PENDING_CALLBACKS.remove(self)
                    except ValueError:
                        pass

    pending = _MainThreadCallback(callback, service)
    with _PENDING_LOCK:
        _PENDING_CALLBACKS.append(pending)
    try:
        # None is passed as the optional UNO Any payload; the callback closes over
        # the command and does not need an additional cross-thread data object.
        service.addCallback(pending, None)
    except Exception:
        pending._target = None
        pending._async_service = None
        with _PENDING_LOCK:
            try:
                _PENDING_CALLBACKS.remove(pending)
            except ValueError:
                pass
        raise

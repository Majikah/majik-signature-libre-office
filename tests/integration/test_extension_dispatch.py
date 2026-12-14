"""Verify the registered Majik Signature protocol handler through a live UNO session."""

import sys
import time

import uno


UNO_URL = "uno:socket,host=127.0.0.1,port=2002;urp;StarOffice.ComponentContext"
COMMAND_URL = "org.majikah.majiksignature:Home"


def connect():
    local_context = uno.getComponentContext()
    resolver = local_context.ServiceManager.createInstanceWithContext(
        "com.sun.star.bridge.UnoUrlResolver", local_context
    )
    deadline = time.monotonic() + 30
    last_error = None
    while time.monotonic() < deadline:
        try:
            return resolver.resolve(UNO_URL)
        except Exception as error:
            last_error = error
            time.sleep(0.5)
    raise RuntimeError("LibreOffice UNO listener did not become available: {}".format(last_error))


def main():
    context = connect()
    service_manager = context.ServiceManager
    desktop = service_manager.createInstanceWithContext(
        "com.sun.star.frame.Desktop", context
    )
    document = desktop.loadComponentFromURL(
        "private:factory/swriter", "_blank", 0, tuple()
    )
    if document is None:
        raise RuntimeError("LibreOffice did not create a Writer document")

    try:
        frame = document.getCurrentController().getFrame()
        transformer = service_manager.createInstanceWithContext(
            "com.sun.star.util.URLTransformer", context
        )
        command = uno.createUnoStruct("com.sun.star.util.URL")
        command.Complete = COMMAND_URL
        # PyUNO returns updated inout parameters as tuple values; assigning the
        # return is required to retain the parsed URL fields.
        _, command = transformer.parseStrict(command)
        expected_protocol = "org.majikah.majiksignature:"
        if command.Protocol != expected_protocol:
            raise RuntimeError(
                "URLTransformer parsed an unexpected protocol: {!r}".format(command.Protocol)
            )
        dispatch = frame.queryDispatch(command, "_self", 0)
        if dispatch is None:
            raise RuntimeError(
                "Majik Signature protocol handler was not registered for {}".format(COMMAND_URL)
            )
        if dispatch.getImplementationName() != "org.majikah.majiksignature.ProtocolHandler":
            raise RuntimeError("The resolved dispatch object is not the Majik Signature component")
        print("UNO protocol handler resolved:", dispatch.getImplementationName())
    finally:
        document.close(True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("UNO extension smoke test failed:", error, file=sys.stderr)
        raise

"""Tests for marshalling UNO work onto LibreOffice's UI event loop."""

import sys
import types
import unittest

from majik_signature.ui_thread import post_to_main_thread


class _FakeBase:
    pass


class _FakeXCallback:
    pass


class _FakeAsyncCallback:
    def __init__(self):
        self.callback = None
        self.data = None

    def addCallback(self, callback, data):
        self.callback = callback
        self.data = data

    def notify(self):
        if self.callback is None:
            raise AssertionError("No callback was registered")
        self.callback.notify(self.data)


class _FakeServiceManager:
    def __init__(self, service):
        self.service = service

    def createInstanceWithContext(self, service_name, context):
        if service_name != "com.sun.star.awt.AsyncCallback":
            raise AssertionError("Unexpected UNO service: {}".format(service_name))
        return self.service


class _FakeContext:
    def __init__(self, service):
        self.ServiceManager = _FakeServiceManager(service)


class UiThreadDispatchTests(unittest.TestCase):
    def setUp(self):
        self._original_modules = {
            name: sys.modules.get(name)
            for name in ("unohelper", "com", "com.sun", "com.sun.star", "com.sun.star.awt")
        }

        unohelper = types.ModuleType("unohelper")
        unohelper.Base = _FakeBase

        com = types.ModuleType("com")
        com.__path__ = []
        sun = types.ModuleType("com.sun")
        sun.__path__ = []
        star = types.ModuleType("com.sun.star")
        star.__path__ = []
        awt = types.ModuleType("com.sun.star.awt")
        awt.XCallback = _FakeXCallback

        sys.modules.update({
            "unohelper": unohelper,
            "com": com,
            "com.sun": sun,
            "com.sun.star": star,
            "com.sun.star.awt": awt,
        })

    def tearDown(self):
        for name, original in self._original_modules.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original

    def test_callback_is_deferred_until_async_service_notifies(self):
        service = _FakeAsyncCallback()
        context = _FakeContext(service)
        calls = []

        post_to_main_thread(context, lambda: calls.append("ran"))

        self.assertEqual(calls, [])
        self.assertIsNotNone(service.callback)
        service.notify()
        self.assertEqual(calls, ["ran"])

    def test_callback_releases_pending_reference_when_target_raises(self):
        service = _FakeAsyncCallback()
        context = _FakeContext(service)

        def fail():
            raise RuntimeError("expected test failure")

        post_to_main_thread(context, fail)
        with self.assertRaisesRegex(RuntimeError, "expected test failure"):
            service.notify()

        self.assertIsNone(service.callback._target)
        self.assertIsNone(service.callback._async_service)

    def test_missing_async_callback_service_is_reported(self):
        class MissingServiceManager:
            def createInstanceWithContext(self, service_name, context):
                return None

        context = types.SimpleNamespace(ServiceManager=MissingServiceManager())
        with self.assertRaisesRegex(RuntimeError, "AsyncCallback service"):
            post_to_main_thread(context, lambda: None)


if __name__ == "__main__":
    unittest.main()

"""Tests for local Writer document validation and save-before-sign behavior."""

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from majik_signature.document_actions import (
    DocumentActionError,
    sign_active_writer_document,
)


class FakeDocument:
    def __init__(
        self,
        path,
        url="file:///tmp/report.odt",
        writer=True,
        located=True,
        readonly=False,
        store_error=False,
    ):
        self.path = path
        self.url = url
        self.writer = writer
        self.located = located
        self.readonly = readonly
        self.store_error = store_error
        self.store_calls = 0

    def supportsService(self, name):
        return self.writer and name == "com.sun.star.text.TextDocument"

    def hasLocation(self):
        return self.located

    def isReadonly(self):
        return self.readonly

    def store(self):
        self.store_calls += 1
        if self.store_error:
            raise RuntimeError("test save failure")

    def getURL(self):
        return self.url


class FakeController:
    def __init__(self, document):
        self.document = document

    def getModel(self):
        return self.document


class FakeFrame:
    def __init__(self, document):
        self.document = document

    def getController(self):
        return FakeController(self.document)


class FakeClient:
    def __init__(self, result=None):
        self.calls = []
        self.result = result or {
            "signed": True,
            "sidecar_path": "/tmp/report.odt.mjksig",
            "bytes_processed": 123,
        }

    def request(self, operation, **parameters):
        self.calls.append((operation, parameters))
        return self.result


class DocumentActionsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.document_path = self.root / "report.odt"
        self.document_path.write_bytes(b"writer test document")
        self.client = FakeClient()
        self.uno = types.SimpleNamespace(
            fileUrlToSystemPath=lambda _url: str(self.document_path)
        )

    def tearDown(self):
        self.temporary.cleanup()

    def call(self, document):
        with patch.dict(sys.modules, {"uno": self.uno}):
            return sign_active_writer_document(FakeFrame(document), self.client)

    def test_saves_writer_before_requesting_detached_signing(self):
        document = FakeDocument(self.document_path)
        result = self.call(document)

        self.assertEqual(document.store_calls, 1)
        self.assertTrue(result["signed"])
        self.assertEqual(len(self.client.calls), 1)
        operation, parameters = self.client.calls[0]
        self.assertEqual(operation, "sign_document_detached")
        self.assertEqual(parameters["source_path"], str(self.document_path))

    def test_rejects_unsaved_writer_before_storing_or_signing(self):
        document = FakeDocument(self.document_path, located=False)
        with self.assertRaises(DocumentActionError) as caught:
            self.call(document)
        self.assertEqual(caught.exception.code, "unsaved_document")
        self.assertEqual(document.store_calls, 0)
        self.assertEqual(self.client.calls, [])

    def test_rejects_read_only_writer_before_storing_or_signing(self):
        document = FakeDocument(self.document_path, readonly=True)
        with self.assertRaises(DocumentActionError) as caught:
            self.call(document)
        self.assertEqual(caught.exception.code, "read_only_document")
        self.assertEqual(document.store_calls, 0)
        self.assertEqual(self.client.calls, [])

    def test_rejects_non_writer_document(self):
        document = FakeDocument(self.document_path, writer=False)
        with self.assertRaises(DocumentActionError) as caught:
            self.call(document)
        self.assertEqual(caught.exception.code, "unsupported_document_module")
        self.assertEqual(document.store_calls, 0)
        self.assertEqual(self.client.calls, [])

    def test_rejects_remote_document_url_after_save(self):
        document = FakeDocument(self.document_path, url="https://example.invalid/report.odt")
        with self.assertRaises(DocumentActionError) as caught:
            self.call(document)
        self.assertEqual(caught.exception.code, "local_file_required")
        self.assertEqual(document.store_calls, 1)
        self.assertEqual(self.client.calls, [])

    def test_save_error_does_not_start_signing(self):
        document = FakeDocument(self.document_path, store_error=True)
        with self.assertRaises(DocumentActionError) as caught:
            self.call(document)
        self.assertEqual(caught.exception.code, "save_failed")
        self.assertEqual(self.client.calls, [])

    def test_rejects_symbolic_link_source_before_bridge_call(self):
        alias = self.root / "alias.odt"
        try:
            alias.symlink_to(self.document_path)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are unavailable")
        self.uno.fileUrlToSystemPath = lambda _url: str(alias)
        document = FakeDocument(alias)
        with self.assertRaises(DocumentActionError) as caught:
            self.call(document)
        self.assertEqual(caught.exception.code, "document_not_regular")
        self.assertEqual(self.client.calls, [])

    def test_rejects_bridge_response_without_success_flag(self):
        self.client.result = {"sidecar_path": "/tmp/missing.mjksig"}
        document = FakeDocument(self.document_path)
        with self.assertRaises(DocumentActionError) as caught:
            self.call(document)
        self.assertEqual(caught.exception.code, "signing_failed")


if __name__ == "__main__":
    unittest.main()

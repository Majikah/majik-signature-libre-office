"""Tests for local Writer document validation and save-before-sign behavior."""

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from majik_signature.bridge_client import BridgeError
from majik_signature.document_actions import (
    DocumentActionError,
    _same_file_identity,
    _validate_existing_signed_output,
    can_sign_active_writer_document,
    can_seal_active_writer_document,
    can_verify_active_writer_document,
    ensure_local_document_saved_for_signing,
    create_signed_output_copy,

    sign_active_writer_document,
    verify_active_writer_document,
)


class FakeDocument:
    def __init__(
        self,
        path,
        url="file:///tmp/report.odt",
        writer=True,
        module=None,
        located=True,
        readonly=False,
        store_error=False,
        modified=False,
    ):
        self.path = path
        self.url = url
        self.writer = writer
        self.module = module or ("writer" if writer else None)
        self.located = located
        self.readonly = readonly
        self.store_error = store_error
        self.modified = modified
        self.store_calls = 0

    def supportsService(self, name):
        services = {
            "writer": "com.sun.star.text.TextDocument",
            "calc": "com.sun.star.sheet.SpreadsheetDocument",
            "impress": "com.sun.star.presentation.PresentationDocument",
            "draw": "com.sun.star.drawing.DrawingDocument",
        }
        return self.module is not None and services.get(self.module) == name

    def hasLocation(self):
        return self.located

    def isReadonly(self):
        return self.readonly

    def isModified(self):
        return self.modified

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
        self.responses = {}
        self.errors = {}
        self.result = result or {
            "signed": True,
            "sidecar_path": "/tmp/report.odt.mjksig",
            "bytes_processed": 123,
        }

    def request(self, operation, **parameters):
        self.calls.append((operation, parameters))
        error = self.errors.pop(operation, None)
        if error is not None:
            raise error
        response = self.responses.get(operation, self.result)
        if isinstance(response, list):
            return response.pop(0)
        return response


class FileIdentityTests(unittest.TestCase):
    def test_path_and_handle_identity_ignores_windows_timestamp_precision(self):
        # Windows may expose slightly different timestamp precision/semantics
        # through lstat(path) and fstat(open_handle) for the same file.
        path_stat = types.SimpleNamespace(
            st_dev=7,
            st_ino=12345,
            st_size=128,
            st_mtime_ns=1_700_000_000_123_456_700,
            st_ctime_ns=1_700_000_000_123_456_700,
        )
        handle_stat = types.SimpleNamespace(
            st_dev=7,
            st_ino=12345,
            st_size=128,
            st_mtime_ns=1_700_000_000_123_456_000,
            st_ctime_ns=1_700_000_000_123_456_000,
        )
        self.assertTrue(_same_file_identity(handle_stat, path_stat))

    def test_path_and_handle_identity_rejects_a_replaced_file(self):
        first = types.SimpleNamespace(st_dev=7, st_ino=12345)
        replacement = types.SimpleNamespace(st_dev=7, st_ino=54321)
        self.assertFalse(_same_file_identity(first, replacement))


class DocumentActionsTests(unittest.TestCase):
    def test_sign_eligibility_does_not_require_an_existing_file_location(self):
        self.assertTrue(
            can_sign_active_writer_document(
                FakeFrame(FakeDocument(self.document_path, located=False))
            )
        )

    def test_sign_eligibility_rejects_read_only_and_unsupported_documents(self):
        self.assertFalse(
            can_sign_active_writer_document(
                FakeFrame(FakeDocument(self.document_path, readonly=True))
            )
        )
        self.assertFalse(
            can_sign_active_writer_document(
                FakeFrame(FakeDocument(self.document_path, writer=False, module=None))
            )
        )

    def test_unsaved_document_requires_confirmation_before_save_as(self):
        document = FakeDocument(self.document_path, located=False)
        calls = []
        allowed = ensure_local_document_saved_for_signing(
            FakeFrame(document),
            lambda current: calls.append(("confirm", current)) or False,
            lambda: calls.append(("save_as", None)),
        )
        self.assertFalse(allowed)
        self.assertEqual(calls, [("confirm", document)])

    def test_confirmed_unsaved_document_proceeds_only_after_local_save(self):
        document = FakeDocument(self.document_path, located=False)
        calls = []

        def save_as():
            calls.append("save_as")
            document.located = True
            document.url = self.document_path.as_uri()

        allowed = ensure_local_document_saved_for_signing(
            FakeFrame(document),
            lambda current: calls.append("confirm") or True,
            save_as,
        )
        self.assertTrue(allowed)
        self.assertEqual(calls, ["confirm", "save_as"])

    def test_cancelled_save_as_does_not_proceed_to_signing(self):
        document = FakeDocument(self.document_path, located=False)
        allowed = ensure_local_document_saved_for_signing(
            FakeFrame(document),
            lambda _current: True,
            lambda: None,
        )
        self.assertFalse(allowed)

    def test_existing_local_document_does_not_get_an_extra_save_prompt(self):
        document = FakeDocument(self.document_path, located=True, modified=True)
        calls = []
        allowed = ensure_local_document_saved_for_signing(
            FakeFrame(document),
            lambda _current: calls.append("confirm") or True,
            lambda: calls.append("save_as"),
        )
        self.assertTrue(allowed)
        self.assertEqual(calls, [])

    def test_new_document_saved_to_remote_url_is_not_eligible(self):
        document = FakeDocument(self.document_path, located=False)
        document.url = "https://example.invalid/document.odt"
        with self.assertRaises(DocumentActionError) as caught:
            ensure_local_document_saved_for_signing(
                FakeFrame(document),
                lambda _current: True,
                lambda: setattr(document, "located", True),
            )
        self.assertEqual(caught.exception.code, "local_file_required")

    def test_seal_menu_eligibility_requires_current_issuer_and_completed_envelope(self):
        sidecar = Path(str(self.document_path) + ".mjksig")
        sidecar.write_bytes(b"sidecar fixture")
        self.client.is_ready = True
        self.client.responses["account_list"] = {
            "selected_fingerprint": "issuer-fingerprint",
            "accounts": [{
                "fingerprint": "issuer-fingerprint",
                "locked": False,
            }],
        }
        self.client.responses["account_readiness"] = {
            "account": {
                "locked": False,
                "can_sign_with_default_hybrid_profile": True,
            },
        }
        self.client.responses["inspect_document_detached"] = {
            "can_be_sealed": True,
            "is_sealed": False,
            "issuer_signer_id": "issuer-fingerprint",
            "pending_signer_count": 0,
        }
        document = FakeDocument(self.document_path)
        with patch.dict(sys.modules, {"uno": self.uno}):
            self.assertTrue(
                can_seal_active_writer_document(FakeFrame(document), self.client)
            )

        self.client.responses["inspect_document_detached"] = {
            "can_be_sealed": True,
            "is_sealed": False,
            "issuer_signer_id": "issuer-fingerprint",
            "pending_signer_count": 1,
        }
        with patch.dict(sys.modules, {"uno": self.uno}):
            self.assertFalse(
                can_seal_active_writer_document(FakeFrame(document), self.client)
            )

        # Without a local issuer account, an eligible sidecar still enables the
        # menu command so dispatch can open onboarding and the user can restore it.
        self.client.responses["account_list"] = {
            "selected_fingerprint": None,
            "accounts": [],
        }
        self.client.responses["inspect_document_detached"] = {
            "can_be_sealed": True,
            "is_sealed": False,
            "issuer_signer_id": "issuer-fingerprint",
            "pending_signer_count": 0,
        }
        with patch.dict(sys.modules, {"uno": self.uno}):
            self.assertTrue(
                can_seal_active_writer_document(FakeFrame(document), self.client)
            )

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

    def call(self, document, **options):
        with patch.dict(sys.modules, {"uno": self.uno}):
            return sign_active_writer_document(
                FakeFrame(document), self.client, **options
            )


    def test_forwards_expected_signer_contacts_and_expiration(self):
        expected_ids = ["contact-alice", "contact-bob"]
        expiry = "2027-01-15T08:30:00.000Z"
        result = self.call(
            FakeDocument(self.document_path),
            expected_contact_ids=expected_ids,
            valid_until=expiry,
        )
        self.assertTrue(result["signed"])
        operation, parameters = self.client.calls[0]
        self.assertEqual(operation, "sign_document_detached")
        self.assertEqual(parameters["expected_contact_ids"], expected_ids)
        self.assertEqual(parameters["valid_until"], expiry)
        self.assertEqual(parameters["signature_algorithms"], [])

    def test_forwards_custom_signature_algorithm_selection(self):
        selected = ["classic:ed25519", "pq:ml-dsa-65", "pq:slh-dsa-sha2-192f"]
        result = self.call(
            FakeDocument(self.document_path),
            signature_algorithms=selected,
        )
        self.assertTrue(result["signed"])
        operation, parameters = self.client.calls[0]
        self.assertEqual(operation, "sign_document_detached")
        self.assertEqual(parameters["signature_algorithms"], selected)

    def test_seal_helper_requires_a_regular_absolute_sidecar(self):
        from majik_signature.document_actions import seal_detached_writer_sidecar

        with self.assertRaises(DocumentActionError) as caught:
            seal_detached_writer_sidecar(self.client, "relative.mjksig")
        self.assertEqual(caught.exception.code, "invalid_signature_sidecar_path")

    def test_seal_helper_inspects_issuer_and_pending_signers_before_sealing(self):
        from majik_signature.document_actions import seal_detached_writer_sidecar

        sidecar = self.root / "Signed_report.odt.mjksig"
        sidecar.write_bytes(b"fixture")
        self.client.responses["inspect_document_detached"] = {
            "inspected": True,
            "is_sealed": False,
            "issuer_signer_id": "issuer-fingerprint",
            "pending_signer_count": 0,
            "can_be_sealed": True,
        }
        self.client.responses["seal_document_detached"] = {
            "sealed": True,
            "sealed_sidecar_path": str(self.root / "Sealed_Signed_report.odt.mjksig"),
        }
        result = seal_detached_writer_sidecar(
            self.client, str(sidecar), "issuer-fingerprint"
        )
        self.assertTrue(result["sealed"])
        self.assertEqual(
            self.client.calls,
            [
                ("inspect_document_detached", {"sidecar_path": str(sidecar)}),
                ("seal_document_detached", {"sidecar_path": str(sidecar)}),
            ],
        )

    def test_seal_helper_forwards_an_alternate_folder_and_explicit_overwrite(self):
        from majik_signature.document_actions import seal_detached_writer_sidecar

        sidecar = self.root / "Signed_report.odt.mjksig"
        sidecar.write_bytes(b"fixture")
        output_directory = self.root / "alternate"
        output_directory.mkdir()
        self.client.responses["inspect_document_detached"] = {
            "is_sealed": False,
            "issuer_signer_id": "issuer-fingerprint",
            "pending_signer_count": 0,
            "can_be_sealed": True,
        }
        self.client.responses["seal_document_detached"] = {
            "sealed": True,
            "sealed_sidecar_path": str(output_directory / "Sealed_Signed_report.odt.mjksig"),
        }
        result = seal_detached_writer_sidecar(
            self.client,
            str(sidecar),
            "issuer-fingerprint",
            output_directory=str(output_directory),
            overwrite_output=True,
        )
        self.assertTrue(result["sealed"])
        self.assertEqual(
            self.client.calls[-1],
            (
                "seal_document_detached",
                {
                    "sidecar_path": str(sidecar),
                    "output_directory": str(output_directory),
                    "overwrite_output": True,
                },
            ),
        )

    def test_sealed_sidecar_output_path_uses_selected_folder(self):
        from majik_signature.document_actions import sealed_sidecar_output_path

        sidecar = self.root / "Signed_report.odt.mjksig"
        output_directory = self.root / "alternate"
        self.assertEqual(
            sealed_sidecar_output_path(str(sidecar), str(output_directory)),
            str(output_directory / "Sealed_Signed_report.odt.mjksig"),
        )

    def test_seal_helper_explains_non_issuer_and_pending_signers(self):
        from majik_signature.document_actions import seal_detached_writer_sidecar

        sidecar = self.root / "Signed_report.odt.mjksig"
        sidecar.write_bytes(b"fixture")
        self.client.responses["inspect_document_detached"] = {
            "is_sealed": False,
            "issuer_signer_id": "issuer-fingerprint",
            "pending_signer_count": 1,
            "can_be_sealed": False,
        }
        with self.assertRaises(DocumentActionError) as caught:
            seal_detached_writer_sidecar(self.client, str(sidecar), "other-fingerprint")
        self.assertEqual(caught.exception.code, "seal_issuer_required")

        with self.assertRaises(DocumentActionError) as caught:
            seal_detached_writer_sidecar(self.client, str(sidecar), "issuer-fingerprint")
        self.assertEqual(caught.exception.code, "seal_signers_pending")

    def test_seal_helper_explains_already_sealed_envelope(self):
        from majik_signature.document_actions import seal_detached_writer_sidecar

        sidecar = self.root / "Signed_report.odt.mjksig"
        sidecar.write_bytes(b"fixture")
        self.client.responses["inspect_document_detached"] = {"is_sealed": True}
        with self.assertRaises(DocumentActionError) as caught:
            seal_detached_writer_sidecar(self.client, str(sidecar), "issuer-fingerprint")
        self.assertEqual(caught.exception.code, "signature_already_sealed")

    def test_saves_writer_before_requesting_detached_signing(self):
        document = FakeDocument(self.document_path)
        result = self.call(document)

        self.assertEqual(document.store_calls, 1)
        self.assertTrue(result["signed"])
        self.assertEqual(len(self.client.calls), 1)
        operation, parameters = self.client.calls[0]
        self.assertEqual(operation, "sign_document_detached")
        self.assertEqual(parameters["source_path"], str(self.root / "Signed_report.odt"))
        self.assertFalse(parameters["overwrite_sidecar"])

    def test_creates_and_signs_byte_identical_signed_output_copy(self):
        original_bytes = self.document_path.read_bytes()
        document = FakeDocument(self.document_path)
        result = self.call(document)

        signed_path = self.root / "Signed_report.odt"
        self.assertEqual(signed_path.read_bytes(), original_bytes)
        self.assertEqual(self.document_path.read_bytes(), original_bytes)
        self.assertEqual(result["signed_output_path"], str(signed_path))
        self.assertEqual(result["copy_bytes"], len(original_bytes))
        operation, parameters = self.client.calls[0]
        self.assertEqual(operation, "sign_document_detached")
        self.assertEqual(parameters["source_path"], str(signed_path))
        self.assertFalse(parameters["overwrite_sidecar"])

    def test_appends_to_adjacent_sidecar_without_creating_nested_signed_copy(self):
        document = FakeDocument(self.document_path)
        sidecar = str(self.document_path) + ".mjksig"
        Path(sidecar).write_bytes(b"existing envelope")

        result = self.call(
            document,
            existing_sidecar_path=sidecar,
            valid_until="2027-01-15T08:30:00.000Z",
        )

        self.assertEqual(result["signed_output_path"], str(self.document_path))
        self.assertTrue(result["output_reused_existing"])
        self.assertEqual(
            self.client.calls[0],
            ("sign_document_detached", {
                "source_path": str(self.document_path),
                "overwrite_sidecar": False,
                "expected_contact_ids": [],
                "valid_until": "2027-01-15T08:30:00.000Z",
                "existing_sidecar_path": sidecar,
                "signature_algorithms": [],
            }),
        )

    def test_expected_signer_can_append_from_a_saved_read_only_document(self):
        sidecar = self.root / "received" / "issuer-signature.mjksig"
        sidecar.parent.mkdir()
        sidecar.write_bytes(b"existing envelope")
        document = FakeDocument(self.document_path, readonly=True)
        result = self.call(document, existing_sidecar_path=str(sidecar))
        self.assertTrue(result["signed"])
        self.assertEqual(document.store_calls, 0)
        self.assertEqual(self.client.calls[0][1]["existing_sidecar_path"], str(sidecar))

    def test_expected_signer_must_save_or_discard_edits_before_append(self):
        sidecar = self.root / "issuer-signature.mjksig"
        sidecar.write_bytes(b"existing envelope")
        document = FakeDocument(self.document_path, modified=True)
        with self.assertRaises(DocumentActionError) as caught:
            self.call(document, existing_sidecar_path=str(sidecar))
        self.assertEqual(caught.exception.code, "unsaved_changes")
        self.assertEqual(document.store_calls, 0)
        self.assertEqual(self.client.calls, [])

    def test_appends_to_an_explicit_non_adjacent_mjksig_sidecar(self):
        document = FakeDocument(self.document_path)
        separate_folder = self.root / "received"
        separate_folder.mkdir()
        sidecar = separate_folder / "issuer-signature.mjksig"
        sidecar.write_bytes(b"existing envelope")
        result = self.call(document, existing_sidecar_path=str(sidecar))
        self.assertEqual(result["signed_output_path"], str(self.document_path))
        self.assertEqual(
            self.client.calls[0][1]["existing_sidecar_path"],
            str(sidecar),
        )
        self.assertFalse((self.root / "Signed_report.odt").exists())

    def test_refuses_to_overwrite_existing_signed_output_copy(self):
        signed_path = self.root / "Signed_report.odt"
        signed_path.write_bytes(b"keep this existing file")
        document = FakeDocument(self.document_path)

        with self.assertRaises(DocumentActionError) as caught:
            self.call(document)

        self.assertEqual(caught.exception.code, "signed_output_exists")
        self.assertEqual(caught.exception.details["signed_output_path"], str(signed_path))
        self.assertEqual(
            caught.exception.details["sidecar_path"],
            str(signed_path) + ".mjksig",
        )
        self.assertFalse(caught.exception.details["sidecar_exists"])
        self.assertEqual(signed_path.read_bytes(), b"keep this existing file")
        self.assertEqual(self.client.calls, [])

    def test_existing_signed_output_can_be_reused_only_for_explicit_sidecar_replacement(self):
        signed_path = self.root / "Signed_report.odt"
        original_signed_bytes = b"the existing Signed_ document remains unchanged"
        signed_path.write_bytes(original_signed_bytes)
        document = FakeDocument(self.document_path)

        result = self.call(
            document,
            existing_output_path=str(signed_path),
            overwrite_sidecar=True,
        )

        self.assertTrue(result["output_reused_existing"])
        self.assertEqual(result["signed_output_path"], str(signed_path))
        self.assertEqual(signed_path.read_bytes(), original_signed_bytes)
        self.assertEqual(document.store_calls, 1)
        self.assertEqual(
            self.client.calls,
            [(
                "sign_document_detached",
                {"source_path": str(signed_path), "overwrite_sidecar": True, "expected_contact_ids": [], "valid_until": None, "existing_sidecar_path": None, "signature_algorithms": []},
            )],
        )

    def test_creates_signed_copy_in_a_user_chosen_existing_directory(self):
        output_directory = self.root / "alternate"
        output_directory.mkdir()
        original_bytes = self.document_path.read_bytes()
        result = self.call(
            FakeDocument(self.document_path),
            output_directory=str(output_directory),
        )

        signed_path = output_directory / "Signed_report.odt"
        self.assertTrue(signed_path.is_file())
        self.assertEqual(signed_path.read_bytes(), original_bytes)
        self.assertEqual(result["signed_output_path"], str(signed_path))
        self.assertFalse(result["output_reused_existing"])
        self.assertEqual(
            self.client.calls[0],
            ("sign_document_detached", {
                "source_path": str(signed_path),
                "overwrite_sidecar": False,
                "expected_contact_ids": [],
                "valid_until": None,
                "existing_sidecar_path": None,
                "signature_algorithms": [],
            }),
        )

    def test_validates_existing_signed_output_is_not_a_symlink(self):
        signed_path = self.root / "Signed_report.odt"
        try:
            signed_path.symlink_to(self.document_path)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are unavailable")
        with self.assertRaises(DocumentActionError) as caught:
            _validate_existing_signed_output(str(signed_path))
        self.assertEqual(caught.exception.code, "signed_output_not_regular")

    def test_refuses_to_create_signed_copy_in_a_symlinked_output_directory(self):
        real_directory = self.root / "real"
        real_directory.mkdir()
        alias = self.root / "alias"
        try:
            alias.symlink_to(real_directory, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are unavailable")
        with self.assertRaises(DocumentActionError) as caught:
            create_signed_output_copy(str(self.document_path), str(alias))
        self.assertEqual(caught.exception.code, "output_directory_invalid")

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

    def test_signs_writer_calc_impress_and_draw_documents(self):
        signed_copy = self.root / "Signed_report.odt"
        for module in ("writer", "calc", "impress", "draw"):
            with self.subTest(module=module):
                if signed_copy.exists():
                    signed_copy.unlink()
                self.client = FakeClient()
                document = FakeDocument(self.document_path, writer=False, module=module)
                result = self.call(document)
                self.assertTrue(result["signed"])
                self.assertEqual(document.store_calls, 1)
                self.assertEqual(self.client.calls[0][0], "sign_document_detached")

    def test_rejects_unsupported_document_module(self):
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

    def verify(self, document, context=None, **verification_options):
        with patch.dict(sys.modules, {"uno": self.uno}):
            return verify_active_writer_document(
                FakeFrame(document),
                self.client,
                context,
                **verification_options
            )

    def test_verifies_unchanged_local_writer_without_saving(self):
        self.client.result = {
            "verification_completed": True,
            "integrity_valid": True,
            "identity_trusted": False,
            "trust_status": "integrity_only",
            "signatures": [],
        }
        document = FakeDocument(self.document_path)
        result = self.verify(document)

        self.assertTrue(result["integrity_valid"])
        self.assertEqual(document.store_calls, 0)
        self.assertEqual(len(self.client.calls), 1)
        operation, parameters = self.client.calls[0]
        self.assertEqual(operation, "verify_document_detached")
        self.assertEqual(parameters["source_path"], str(self.document_path))
        self.assertEqual(parameters["verification_mode"], "tofu")
        self.assertNotIn("account_fingerprint", parameters)
        self.assertNotIn("contact_id", parameters)

    def test_self_mode_requires_and_uses_only_the_selected_account(self):
        self.client.result = {
            "verification_completed": True,
            "integrity_valid": True,
            "identity_trusted": True,
            "trust_status": "identity_pinned",
            "signatures": [],
        }
        with self.assertRaises(DocumentActionError) as caught:
            self.verify(FakeDocument(self.document_path), verification_mode="account")
        self.assertEqual(caught.exception.code, "verify_account_required")
        self.assertEqual(self.client.calls, [])

        fingerprint = "selected-account-fingerprint"
        self.verify(
            FakeDocument(self.document_path),
            verification_mode="account",
            account_fingerprint=fingerprint,
        )
        operation, parameters = self.client.calls[0]
        self.assertEqual(operation, "verify_document_detached")
        self.assertEqual(parameters["verification_mode"], "account")
        self.assertEqual(parameters["account_fingerprint"], fingerprint)
        self.assertNotIn("contact_id", parameters)

    def test_contact_mode_requires_and_uses_only_the_selected_contact(self):
        self.client.result = {
            "verification_completed": True,
            "integrity_valid": True,
            "identity_trusted": True,
            "trust_status": "identity_pinned",
            "signatures": [],
        }
        with self.assertRaises(DocumentActionError) as caught:
            self.verify(FakeDocument(self.document_path), verification_mode="contact")
        self.assertEqual(caught.exception.code, "verify_contact_required")
        self.assertEqual(self.client.calls, [])

        contact_id = "external-contact-id"
        self.verify(
            FakeDocument(self.document_path),
            verification_mode="contact",
            contact_id=contact_id,
        )
        operation, parameters = self.client.calls[0]
        self.assertEqual(operation, "verify_document_detached")
        self.assertEqual(parameters["verification_mode"], "contact")
        self.assertEqual(parameters["contact_id"], contact_id)
        self.assertNotIn("account_fingerprint", parameters)

    def test_rejects_unknown_verification_mode_before_bridge_call(self):
        with self.assertRaises(DocumentActionError) as caught:
            self.verify(FakeDocument(self.document_path), verification_mode="automatic")
        self.assertEqual(caught.exception.code, "verify_mode_invalid")
        self.assertEqual(self.client.calls, [])

    def test_requests_streaming_archive_verification_for_selected_prior_files(self):
        historical = self.root / "report-v1.odt"
        historical.write_bytes(b"retained first revision")
        self.client.responses = {
            "verify_document_detached": {
                "verification_completed": True,
                "integrity_valid": True,
                "identity_trusted": False,
                "trust_status": "integrity_only",
                "revision_count": 2,
                "history_verification_status": "commitment_only",
                "signatures": [],
            },
            "verify_document_revision_history": {
                "verification_completed": True,
                "integrity_valid": True,
                "identity_trusted": False,
                "trust_status": "integrity_only",
                "revision_count": 2,
                "history_verification_status": "archive_verified",
                "history_verification_complete": True,
                "signatures": [],
            },
        }
        context = object()
        with patch(
            "majik_signature.document_actions._choose_historical_revision_files",
            return_value=[str(historical)],
        ) as choose:
            result = self.verify(FakeDocument(self.document_path), context=context)

        self.assertEqual(result["history_verification_status"], "archive_verified")
        self.assertEqual(len(self.client.calls), 2)
        self.assertEqual(self.client.calls[0][0], "verify_document_detached")
        operation, parameters = self.client.calls[1]
        self.assertEqual(operation, "verify_document_revision_history")
        self.assertEqual(parameters["source_path"], str(self.document_path))
        self.assertEqual(parameters["revision_paths"], [str(historical)])
        choose.assert_called_once_with(context, str(self.document_path), 1)

    def test_cancelled_historical_file_picker_preserves_commitment_only_result(self):
        self.client.result = {
            "verification_completed": True,
            "integrity_valid": True,
            "identity_trusted": False,
            "trust_status": "integrity_only",
            "revision_count": 3,
            "history_verification_status": "commitment_only",
            "signatures": [],
        }
        with patch(
            "majik_signature.document_actions._choose_historical_revision_files",
            return_value=None,
        ) as choose:
            result = self.verify(FakeDocument(self.document_path), context=object())

        self.assertEqual(result["history_verification_status"], "commitment_only")
        self.assertEqual(len(self.client.calls), 1)
        choose.assert_called_once()

    def test_picker_rejects_current_document_as_an_archive_file(self):
        from majik_signature.document_actions import _choose_historical_revision_files

        class FakePicker:
            def initialize(self, _values):
                pass

            def setTitle(self, _title):
                pass

            def setMultiSelectionMode(self, enabled):
                self.multi_selection = enabled

            def appendFilter(self, _title, _pattern):
                pass

            def execute(self):
                return 1

            def getSelectedFiles(self):
                return ["file:///selected"]

            def dispose(self):
                pass

        picker = FakePicker()
        context = types.SimpleNamespace(
            ServiceManager=types.SimpleNamespace(
                createInstanceWithContext=lambda _service, _context: picker
            )
        )
        fake_uno = types.SimpleNamespace(
            getConstantByName=lambda _name: 0,
            fileUrlToSystemPath=lambda _url: str(self.document_path),
        )
        with patch.dict(sys.modules, {"uno": fake_uno}):
            with self.assertRaises(DocumentActionError) as caught:
                _choose_historical_revision_files(context, str(self.document_path), 1)

        self.assertEqual(caught.exception.code, "revision_archive_duplicate")
        self.assertTrue(picker.multi_selection)


    def test_recovers_when_adjacent_sidecar_is_missing(self):
        recovered_sidecar = self.root / "moved-evidence.mjksig"
        recovered_sidecar.write_bytes(b"candidate sidecar")
        self.client.errors["verify_document_detached"] = BridgeError(
            "signature_sidecar_missing",
            "No adjacent sidecar.",
        )
        self.client.responses["verify_document_detached"] = {
            "verification_completed": True,
            "integrity_valid": True,
            "identity_trusted": True,
            "trust_status": "identity_pinned",
            "sidecar_path": str(recovered_sidecar),
            "signatures": [],
        }
        with (
            patch(
                "majik_signature.document_actions._confirm_alternate_sidecar",
            ) as confirm,
            patch(
                "majik_signature.document_actions._choose_signature_sidecar",
                return_value=str(recovered_sidecar),
            ) as choose,
        ):
            result = self.verify(FakeDocument(self.document_path), context=object())

        self.assertTrue(result["integrity_valid"])
        self.assertTrue(result["sidecar_recovery_used"])
        self.assertEqual(len(self.client.calls), 2)
        self.assertEqual(self.client.calls[0][1], {"source_path": str(self.document_path), "verification_mode": "tofu"})
        self.assertEqual(
            self.client.calls[1][1],
            {
                "source_path": str(self.document_path),
                "verification_mode": "tofu",
                "sidecar_path": str(recovered_sidecar),
            },
        )
        confirm.assert_not_called()
        choose.assert_called_once()
        self.assertEqual(result["sidecar_path"], str(recovered_sidecar))

    def test_offers_recovery_for_a_sound_envelope_with_document_signature_mismatch(self):
        recovered_sidecar = self.root / "recovered-report.mjksig"
        recovered_sidecar.write_bytes(b"candidate sidecar")
        invalid_adjacent_result = {
            "verification_completed": True,
            "integrity_valid": False,
            "identity_trusted": False,
            "trust_status": "invalid",
            "policy_integrity_valid": True,
            "revision_integrity_valid": True,
            "version_chain_integrity_valid": True,
            "seal_present": False,
            "signatures": [{"valid": False}],
        }
        recovered_result = {
            "verification_completed": True,
            "integrity_valid": True,
            "identity_trusted": False,
            "trust_status": "integrity_only",
            "sidecar_path": str(recovered_sidecar),
            "signatures": [{"valid": True}],
        }
        self.client.responses["verify_document_detached"] = [
            invalid_adjacent_result,
            recovered_result,
        ]
        with (
            patch(
                "majik_signature.document_actions._confirm_alternate_sidecar",
                return_value=True,
            ) as confirm,
            patch(
                "majik_signature.document_actions._choose_signature_sidecar",
                return_value=str(recovered_sidecar),
            ) as choose,
        ):
            result = self.verify(FakeDocument(self.document_path), context=object())

        self.assertTrue(result["integrity_valid"])
        self.assertTrue(result["sidecar_recovery_used"])
        self.assertEqual(len(self.client.calls), 2)
        self.assertEqual(
            self.client.calls[1][1]["sidecar_path"],
            str(recovered_sidecar),
        )
        confirm.assert_called_once()
        choose.assert_called_once()

    def test_does_not_open_recovery_picker_when_adjacent_envelope_structure_is_invalid(self):
        invalid_result = {
            "verification_completed": True,
            "integrity_valid": False,
            "identity_trusted": False,
            "trust_status": "invalid",
            "policy_integrity_valid": False,
            "revision_integrity_valid": True,
            "version_chain_integrity_valid": True,
            "signatures": [{"valid": False}],
        }
        self.client.result = invalid_result
        with patch(
            "majik_signature.document_actions._confirm_alternate_sidecar",
            return_value=True,
        ) as confirm, patch(
            "majik_signature.document_actions._choose_signature_sidecar",
        ) as choose:
            result = self.verify(FakeDocument(self.document_path), context=object())

        self.assertFalse(result["integrity_valid"])
        confirm.assert_not_called()
        choose.assert_not_called()
        self.assertEqual(len(self.client.calls), 1)

    def test_cancelled_missing_sidecar_picker_cancels_verification_cleanly(self):
        self.client.errors["verify_document_detached"] = BridgeError(
            "signature_sidecar_missing",
            "No adjacent sidecar.",
        )
        with (
            patch(
                "majik_signature.document_actions._confirm_alternate_sidecar",
            ) as confirm,
            patch(
                "majik_signature.document_actions._choose_signature_sidecar",
                return_value=None,
            ) as choose,
        ):
            with self.assertRaises(DocumentActionError) as caught:
                self.verify(FakeDocument(self.document_path), context=object())

        self.assertEqual(caught.exception.code, "signature_sidecar_not_selected")
        confirm.assert_not_called()
        choose.assert_called_once()
        self.assertEqual(len(self.client.calls), 1)

    def test_historical_revision_verification_keeps_recovered_sidecar_path(self):
        recovered_sidecar = self.root / "moved-evidence.mjksig"
        recovered_sidecar.write_bytes(b"candidate sidecar")
        historical = self.root / "report-v1.odt"
        historical.write_bytes(b"retained first revision")
        self.client.errors["verify_document_detached"] = BridgeError(
            "signature_sidecar_missing",
            "No adjacent sidecar.",
        )
        self.client.responses = {
            "verify_document_detached": {
                "verification_completed": True,
                "integrity_valid": True,
                "identity_trusted": False,
                "trust_status": "integrity_only",
                "revision_count": 2,
                "history_verification_status": "commitment_only",
                "signatures": [],
            },
            "verify_document_revision_history": {
                "verification_completed": True,
                "integrity_valid": True,
                "identity_trusted": False,
                "trust_status": "integrity_only",
                "revision_count": 2,
                "history_verification_status": "archive_verified",
                "history_verification_complete": True,
                "signatures": [],
            },
        }
        with (
            patch(
                "majik_signature.document_actions._confirm_alternate_sidecar",
                return_value=True,
            ),
            patch(
                "majik_signature.document_actions._choose_signature_sidecar",
                return_value=str(recovered_sidecar),
            ),
            patch(
                "majik_signature.document_actions._choose_historical_revision_files",
                return_value=[str(historical)],
            ),
        ):
            result = self.verify(FakeDocument(self.document_path), context=object())

        self.assertEqual(result["history_verification_status"], "archive_verified")
        operation, parameters = self.client.calls[2]
        self.assertEqual(operation, "verify_document_revision_history")
        self.assertEqual(parameters["sidecar_path"], str(recovered_sidecar))

    def test_signature_sidecar_picker_rejects_the_current_document(self):
        from majik_signature.document_actions import _choose_signature_sidecar

        class FakePicker:
            def initialize(self, _values):
                pass

            def setTitle(self, _title):
                pass

            def setMultiSelectionMode(self, enabled):
                self.multi_selection = enabled

            def appendFilter(self, _title, _pattern):
                pass

            def execute(self):
                return 1

            def getSelectedFiles(self):
                return ["file:///selected"]

            def dispose(self):
                pass

        picker = FakePicker()
        context = types.SimpleNamespace(
            ServiceManager=types.SimpleNamespace(
                createInstanceWithContext=lambda _service, _context: picker
            )
        )
        fake_uno = types.SimpleNamespace(
            getConstantByName=lambda _name: 0,
            fileUrlToSystemPath=lambda _url: str(self.document_path),
        )
        with patch.dict(sys.modules, {"uno": fake_uno}):
            with self.assertRaises(DocumentActionError) as caught:
                _choose_signature_sidecar(context, str(self.document_path))

        self.assertEqual(caught.exception.code, "signature_sidecar_is_document")
        self.assertFalse(picker.multi_selection)

    def test_rejects_unsaved_writer_before_verification(self):
        document = FakeDocument(self.document_path, located=False)
        with self.assertRaises(DocumentActionError) as caught:
            self.verify(document)
        self.assertEqual(caught.exception.code, "unsaved_document")
        self.assertEqual(document.store_calls, 0)
        self.assertEqual(self.client.calls, [])

    def test_rejects_modified_writer_without_mutating_or_verifying(self):
        document = FakeDocument(self.document_path, modified=True)
        with self.assertRaises(DocumentActionError) as caught:
            self.verify(document)
        self.assertEqual(caught.exception.code, "unsaved_changes")
        self.assertEqual(document.store_calls, 0)
        self.assertEqual(self.client.calls, [])

    def test_verifies_calc_impress_and_draw_without_saving(self):
        for module in ("calc", "impress", "draw"):
            with self.subTest(module=module):
                self.client = FakeClient({
                    "verification_completed": True,
                    "integrity_valid": True,
                    "identity_trusted": False,
                    "trust_status": "integrity_only",
                    "signatures": [],
                })
                document = FakeDocument(self.document_path, writer=False, module=module)
                result = self.verify(document)
                self.assertTrue(result["integrity_valid"])
                self.assertEqual(document.store_calls, 0)
                self.assertEqual(self.client.calls[0][0], "verify_document_detached")

    def test_rejects_unsupported_document_module_for_verification(self):
        document = FakeDocument(self.document_path, writer=False)
        with self.assertRaises(DocumentActionError) as caught:
            self.verify(document)
        self.assertEqual(caught.exception.code, "unsupported_document_module")
        self.assertEqual(self.client.calls, [])

    def test_rejects_remote_writer_for_verification(self):
        document = FakeDocument(self.document_path, url="https://example.invalid/report.odt")
        with self.assertRaises(DocumentActionError) as caught:
            self.verify(document)
        self.assertEqual(caught.exception.code, "local_file_required")
        self.assertEqual(self.client.calls, [])

    def test_verification_is_allowed_for_read_only_writer(self):
        self.client.result = {
            "verification_completed": True,
            "integrity_valid": False,
            "identity_trusted": False,
            "trust_status": "invalid",
            "signatures": [],
        }
        document = FakeDocument(self.document_path, readonly=True)
        result = self.verify(document)
        self.assertFalse(result["integrity_valid"])
        self.assertEqual(document.store_calls, 0)

    def test_verification_requires_structured_trust_result(self):
        self.client.result = {"integrity_valid": True}
        with self.assertRaises(DocumentActionError) as caught:
            self.verify(FakeDocument(self.document_path))
        self.assertEqual(caught.exception.code, "verification_failed")

    def test_verify_button_enables_for_supported_local_modules(self):
        for module in ("writer", "calc", "impress", "draw"):
            with self.subTest(module=module):
                self.assertTrue(
                    can_verify_active_writer_document(
                        FakeFrame(FakeDocument(self.document_path, writer=False, module=module))
                    )
                )
        self.assertFalse(can_verify_active_writer_document(
            FakeFrame(FakeDocument(self.document_path, modified=True))
        ))
        self.assertFalse(can_verify_active_writer_document(
            FakeFrame(FakeDocument(self.document_path, url="https://example.invalid/report.odt"))
        ))


if __name__ == "__main__":
    unittest.main()

"""Unit tests for the public-only trusted-signer dialog presentation helpers."""

import sys
import unittest
import tempfile
from pathlib import Path

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.trusted_signer_ui import (
    _account_label,
    _read_contact_import_file,
    _trusted_signer_label,
    _write_new_json,
)


class TrustedSignerUiTests(unittest.TestCase):
    def test_account_label_shows_identity_and_lock_state_only(self):
        label = _account_label({
            "label": "Imported signer",
            "fingerprint": "fingerprint-1234567890",
            "locked": True,
            "available_keys": ["classic:ed25519", "pq:ml-dsa-87"],
            "private_key": "must-not-appear",
            "passphrase": "must-not-appear",
        })
        self.assertIn("Imported signer", label)
        self.assertIn("LOCKED", label)
        self.assertIn("fingerprint-1", label)
        self.assertNotIn("must-not-appear", label)

    def test_trusted_signer_label_shows_algorithm_metadata_not_public_key_bytes(self):
        label = _trusted_signer_label({
            "label": "External signer",
            "signer_id": "external-fingerprint-123",
            "algorithms": ["classic:ed25519", "pq:ml-dsa-87"],
            "public_key": "must-not-appear",
        })
        self.assertIn("External signer", label)
        self.assertIn("classic:ed25519", label)
        self.assertIn("pq:ml-dsa-87", label)
        self.assertNotIn("must-not-appear", label)

    def test_trusted_signer_label_bounds_algorithm_summary(self):
        label = _trusted_signer_label({
            "label": "Signer",
            "signer_id": "fingerprint",
            "algorithms": ["pq:slh-dsa-shake-256s"] * 10,
        })
        self.assertLessEqual(len(label), 100)
        self.assertIn("…", label)



    def test_contact_json_import_reads_supported_local_json_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contact.json"
            payload = b'{"schemaVersion":2}'
            path.write_bytes(payload)
            self.assertEqual(_read_contact_import_file(str(path)), payload)

    def test_contact_png_import_accepts_png_signature(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contact.png"
            payload = bytes((137, 80, 78, 71, 13, 10, 26, 10)) + b"fixture"
            path.write_bytes(payload)
            self.assertEqual(_read_contact_import_file(str(path)), payload)

    def test_contact_import_rejects_png_extension_without_png_signature(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "not-a-png.png"
            path.write_bytes(b"not a png")
            with self.assertRaisesRegex(ValueError, "PNG signature"):
                _read_contact_import_file(str(path))

    def test_single_contact_export_writes_json_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contact-export"
            saved_path = _write_new_json(str(path), '{"schemaVersion":2}')
            self.assertTrue(saved_path.endswith(".json"))
            self.assertEqual(
                Path(saved_path).read_text(encoding="utf-8"),
                '{"schemaVersion":2}',
            )
            with self.assertRaises(FileExistsError):
                _write_new_json(saved_path, '{"schemaVersion":3}')

    def test_contact_import_rejects_unsupported_file_extension(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contact.jpg"
            path.write_bytes(b"not a contact")
            with self.assertRaisesRegex(ValueError, r"\.json"):
                _read_contact_import_file(str(path))

if __name__ == "__main__":
    unittest.main()

"""Exercise installed-OXT Writer signing and verification through the real UNO and Rust bridge.

This test intentionally uses a generated, disposable Majik Key and an isolated local
data directory. It invokes the same document_actions functions used by the UNO
protocol handler, but avoids automating modal dialogs in a headless desktop session.
"""

import hashlib
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path

import uno


ROOT = Path(__file__).resolve().parents[2]
PYTHON_ROOT = ROOT / "extension" / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from majik_signature.bridge_client import BridgeClient, resolve_bridge_command
from majik_signature.document_actions import (
    sign_active_writer_document,
    verify_active_writer_document,
)


UNO_URL = "uno:socket,host=127.0.0.1,port=2002;urp;StarOffice.ComponentContext"


def connect():
    """Connect to the headless LibreOffice instance started by the package workflow."""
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
    raise RuntimeError(
        "LibreOffice UNO listener did not become available: {}".format(last_error)
    )


def property_value(name, value):
    """Build a UNO PropertyValue for a Writer store operation."""
    item = uno.createUnoStruct("com.sun.star.beans.PropertyValue")
    item.Name = name
    item.Value = value
    return item


def sha256_file(path):
    """Hash the small synthetic Writer fixture without exposing its contents."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


class SourcePreservingClient:
    """Audit that the signing bridge operation does not rewrite the saved document."""

    def __init__(self, bridge):
        self.bridge = bridge
        self.source_preserved = False

    def request(self, operation, **parameters):
        if operation != "sign_document_detached":
            return self.bridge.request(operation, **parameters)

        source_path = Path(parameters["source_path"])
        before = sha256_file(source_path)
        result = self.bridge.request(operation, **parameters)
        after = sha256_file(source_path)
        if before != after:
            raise AssertionError("The signing operation modified the Writer source file.")
        self.source_preserved = True
        return result


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    temporary = tempfile.TemporaryDirectory(prefix="majik-writer-e2e-")
    root = Path(temporary.name)
    data_home = root / "xdg-data"
    config_home = root / "xdg-config"
    data_home.mkdir()
    config_home.mkdir()

    # ProjectDirs in the bridge honors XDG_DATA_HOME on Linux. This keeps the
    # test account and trusted-signer data out of the runner's real user profile.
    os.environ["XDG_DATA_HOME"] = str(data_home)
    os.environ["XDG_CONFIG_HOME"] = str(config_home)

    bridge = None
    document = None
    try:
        context = connect()
        service_manager = context.ServiceManager
        desktop = service_manager.createInstanceWithContext(
            "com.sun.star.frame.Desktop", context
        )

        # Resolve the native helper from the installed OXT, not from PATH or
        # the source checkout's Cargo target directory.
        bridge = BridgeClient(resolve_bridge_command(context), timeout=120.0)

        generated = bridge.request(
            "mnemonic_generate", word_count=24, language="en"
        )
        mnemonic = generated.pop("mnemonic", None)
        generated.clear()
        require(isinstance(mnemonic, str) and mnemonic.strip(),
                "The Rust bridge did not generate a test recovery phrase.")

        passphrase = "ci-" + secrets.token_urlsafe(32)
        try:
            created = bridge.request(
                "account_create",
                mnemonic=mnemonic,
                passphrase=passphrase,
                label="Disposable Writer E2E",
                language="en",
            )
        finally:
            # Python strings cannot be reliably zeroized; drop references
            # immediately and never print or persist the generated phrase.
            mnemonic = None
        account = created.get("account") if isinstance(created, dict) else None
        fingerprint = account.get("fingerprint") if isinstance(account, dict) else None
        require(isinstance(fingerprint, str) and fingerprint,
                "The Rust bridge did not return the new test account fingerprint.")

        bridge.request("account_select", fingerprint=fingerprint)
        bridge.request("account_lock", fingerprint=fingerprint)
        bridge.request(
            "account_unlock", fingerprint=fingerprint, passphrase=passphrase
        )
        passphrase = None
        readiness = bridge.request("account_readiness", fingerprint=fingerprint)
        require(readiness.get("locked") is False,
                "The generated test account did not unlock.")
        require(readiness.get("can_sign_with_default_hybrid_profile") is True,
                "The generated test account is not ready for Ed25519 + ML-DSA-87 signing.")

        document_path = root / "documents" / "writer-e2e.odt"
        document_path.parent.mkdir()
        document = desktop.loadComponentFromURL(
            "private:factory/swriter", "_blank", 0, tuple()
        )
        require(document is not None, "LibreOffice could not create a Writer document.")
        document.getText().setString(
            "Majik Signature headless Writer integration test.\n"
            "This document is synthetic and contains no customer data."
        )
        document.storeAsURL(
            uno.systemPathToFileUrl(str(document_path)),
            (
                property_value("FilterName", "writer8"),
                property_value("Overwrite", True),
            ),
        )
        require(document_path.is_file(),
                "LibreOffice did not save the synthetic Writer ODT.")
        frame = document.getCurrentController().getFrame()
        action_client = SourcePreservingClient(bridge)

        signed = sign_active_writer_document(frame, action_client)
        require(signed.get("signed") is True,
                "The production Writer signing adapter did not report success.")
        require(action_client.source_preserved,
                "The signing adapter did not confirm source-byte preservation.")
        sidecar_path = Path(signed.get("sidecar_path", ""))
        expected_sidecar = Path(str(document_path) + ".mjksig")
        require(sidecar_path == expected_sidecar and sidecar_path.is_file(),
                "The bridge did not create the expected adjacent .mjksig sidecar.")

        signed_document_bytes = document_path.read_bytes()
        valid_result = verify_active_writer_document(frame, bridge)
        require(valid_result.get("verification_completed") is True,
                "The production Writer verification adapter did not complete.")
        require(valid_result.get("integrity_valid") is True,
                "The freshly signed Writer document failed integrity verification.")
        require(valid_result.get("identity_trusted") is True,
                "The selected local Majik Key did not pin the test signer identity.")
        require(document_path.read_bytes() == signed_document_bytes,
                "Verification modified the Writer document.")

        # Tamper with the exact file on disk while the open Writer model remains
        # unchanged. The verification adapter must report an integrity failure.
        with document_path.open("ab") as target:
            target.write(b"\nMAJIK-E2E-TAMPER\n")
        tampered_result = verify_active_writer_document(frame, bridge)
        require(tampered_result.get("verification_completed") is True,
                "Tampered-document verification did not complete.")
        require(tampered_result.get("integrity_valid") is False,
                "The verifier accepted a tampered Writer document.")

        # Restore the exact signed bytes, then exercise the explicit alternate
        # sidecar protocol path introduced for moved/renamed evidence. The UI
        # file-picker itself remains an interactive desktop validation item.
        document_path.write_bytes(signed_document_bytes)
        relocated_sidecar = root / "recovered-writer-evidence.mjksig"
        os.replace(sidecar_path, relocated_sidecar)
        recovered_result = bridge.request(
            "verify_document_detached",
            source_path=str(document_path),
            sidecar_path=str(relocated_sidecar),
        )
        require(recovered_result.get("verification_completed") is True,
                "Verification using an explicitly selected sidecar did not complete.")
        require(recovered_result.get("integrity_valid") is True,
                "The bridge could not verify the document using its relocated sidecar.")
        require(not sidecar_path.exists() and relocated_sidecar.is_file(),
                "The bridge unexpectedly recreated or moved the alternate sidecar.")

        print(
            "Headless Writer E2E passed: account create/lock/unlock, detached signing, "
            "identity-pinned verification, tamper rejection, and relocated-sidecar verification."
        )
    finally:
        if document is not None:
            try:
                document.close(True)
            except Exception:
                pass
        if bridge is not None:
            bridge.close()
        temporary.cleanup()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Headless Writer E2E failed: {}".format(error), file=sys.stderr)
        raise

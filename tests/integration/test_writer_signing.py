"""Exercise installed-OXT Writer signing and verification through the real UNO and Rust bridge.

This test intentionally uses a generated, disposable Majik Key and an isolated local
data directory. It invokes the same document_actions functions used by the UNO
protocol handler, but avoids automating modal dialogs in a headless desktop session.
"""

import hashlib
import os
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

import uno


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
    """Audit that bridge signing preserves both the copied input and original Writer file."""

    def __init__(self, bridge, original_path):
        self.bridge = bridge
        self.original_path = Path(original_path)
        self.original_before = sha256_file(self.original_path)
        self.signing_input_preserved = False
        self.original_preserved = False

    def request(self, operation, **parameters):
        if operation != "sign_document_detached":
            return self.bridge.request(operation, **parameters)

        source_path = Path(parameters["source_path"])
        signing_input_before = sha256_file(source_path)
        original_before = sha256_file(self.original_path)
        result = self.bridge.request(operation, **parameters)
        signing_input_after = sha256_file(source_path)
        original_after = sha256_file(self.original_path)
        if signing_input_before != signing_input_after:
            raise AssertionError("The signing operation modified the Signed_ document.")
        self.signing_input_preserved = True
        if original_before != original_after or original_after != self.original_before:
            raise AssertionError("The signing operation modified the original Writer file.")
        self.original_preserved = True
        return result


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def resolve_installed_extension_root(context):
    """Resolve the deployed OXT through LibreOffice's package-provider singleton."""
    provider = context.getValueByName(
        "/singletons/com.sun.star.deployment.PackageInformationProvider"
    )
    require(
        provider is not None,
        "LibreOffice did not provide PackageInformationProvider after startup.",
    )
    package_url = provider.getPackageLocation("org.majikah.signature.libreoffice")
    require(
        bool(package_url),
        "LibreOffice did not return an installation URL for Majik Signature.",
    )
    try:
        package_path = Path(uno.fileUrlToSystemPath(package_url)).resolve()
    except Exception as error:
        raise RuntimeError(
            "LibreOffice returned an extension location that could not be resolved: "
            "{} ({})".format(package_url, type(error).__name__)
        )
    require(
        package_path.is_dir(),
        "The deployed Majik Signature package directory is missing: {}".format(package_path),
    )
    return package_path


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
    signed_document = None
    tampered_document = None
    tampered_signed_document = None
    try:
        context = connect()
        service_manager = context.ServiceManager
        package_root = resolve_installed_extension_root(context)
        python_root = package_root / "python"
        require(
            (python_root / "majik_signature" / "component.py").is_file(),
            "The deployed OXT is missing python/majik_signature/component.py: {}".format(
                package_root
            ),
        )
        if str(python_root) not in sys.path:
            sys.path.insert(0, str(python_root))

        # Import the production adapters from the installed OXT, not the checkout.
        from majik_signature.bridge_client import BridgeClient
        from majik_signature.document_actions import (
            DocumentActionError,
            sign_active_writer_document,
            verify_active_writer_document,
        )

        desktop = service_manager.createInstanceWithContext(
            "com.sun.star.frame.Desktop", context
        )

        # Resolve the native helper from the exact installed OXT directory
        # returned by LibreOffice's PackageInformationProvider.
        bridge_binary = (
            package_root
            / "bridge"
            / "bin"
            / "linux-x86_64"
            / "majik-signature-office-bridge"
        )
        require(
            bridge_binary.is_file(),
            "The installed OXT is missing the Linux Rust bridge at: {}".format(bridge_binary),
        )
        bridge_mode = bridge_binary.stat().st_mode & 0o777
        require(
            os.access(bridge_binary, os.X_OK),
            "The installed Rust bridge is present but not executable "
            "(mode {:04o}): {}. Check its application/vnd.sun.star.executable "
            "manifest entry.".format(bridge_mode, bridge_binary),
        )
        bridge = BridgeClient([str(bridge_binary)], timeout=180.0)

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
        account_status = readiness.get("account") if isinstance(readiness, dict) else None
        account_status = account_status if isinstance(account_status, dict) else {}
        require(account_status.get("locked") is False,
                "The generated test account did not unlock.")
        require(account_status.get("can_sign_with_default_hybrid_profile") is True,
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
        document.store()
        original_document_bytes = document_path.read_bytes()
        action_client = SourcePreservingClient(bridge, document_path)

        signed = sign_active_writer_document(frame, action_client)
        require(signed.get("signed") is True,
                "The production Writer signing adapter did not report success.")
        require(action_client.signing_input_preserved,
                "The bridge modified the dedicated Signed_ document while signing.")
        require(action_client.original_preserved,
                "The signing flow modified the original Writer document.")

        signed_document_path = Path(signed.get("signed_output_path", ""))
        expected_signed_document = document_path.with_name(
            "Signed_" + document_path.name
        )
        require(signed_document_path == expected_signed_document and signed_document_path.is_file(),
                "The production Writer adapter did not create the expected Signed_ copy.")
        require(signed_document_path.read_bytes() == original_document_bytes,
                "The Signed_ output is not a byte-for-byte copy of the saved Writer document.")

        sidecar_path = Path(signed.get("sidecar_path", ""))
        expected_sidecar = Path(str(signed_document_path) + ".mjksig")
        require(sidecar_path == expected_sidecar and sidecar_path.is_file(),
                "The bridge did not create the expected adjacent Signed_ .mjksig sidecar.")

        signed_document = desktop.loadComponentFromURL(
            uno.systemPathToFileUrl(str(signed_document_path)), "_blank", 0, tuple()
        )
        require(signed_document is not None,
                "LibreOffice could not open the dedicated Signed_ document copy.")
        signed_document_bytes = signed_document_path.read_bytes()
        signed_frame = signed_document.getCurrentController().getFrame()
        valid_result = verify_active_writer_document(
            signed_frame, bridge, verification_mode="account", account_fingerprint=fingerprint
        )
        require(valid_result.get("verification_completed") is True,
                "The production Writer verification adapter did not complete.")
        require(valid_result.get("integrity_valid") is True,
                "The freshly signed Signed_ Writer document failed integrity verification.")
        require(valid_result.get("identity_trusted") is True,
                "The selected local Majik Key did not pin the test signer identity.")
        require(document_path.read_bytes() == original_document_bytes,
                "Signing or verification modified the original Writer document.")
        require(signed_document_path.read_bytes() == signed_document_bytes,
                "Verification modified the Signed_ Writer document.")

        # Signing the same active source again must not overwrite the existing
        # Signed_ copy or its matching sidecar.
        original_sidecar_bytes = sidecar_path.read_bytes()
        try:
            sign_active_writer_document(frame, action_client)
        except DocumentActionError as error:
            require(error.code == "signed_output_exists",
                    "Duplicate signing returned an unexpected output-copy error.")
        else:
            raise AssertionError("A duplicate signing request unexpectedly replaced the Signed_ copy.")
        require(sidecar_path.read_bytes() == original_sidecar_bytes,
                "The duplicate signing request modified the existing sidecar.")
        require(signed_document_path.read_bytes() == signed_document_bytes,
                "The duplicate signing request modified the existing Signed_ document.")

        # Create a second valid ODT with different content, then pair it with
        # the original sidecar. This avoids relying on trailing ZIP-byte behavior.
        tampered_path = root / "documents" / "writer-e2e-tampered.odt"
        tampered_signed_path = tampered_path.with_name("Signed_" + tampered_path.name)
        tampered_sidecar = Path(str(tampered_signed_path) + ".mjksig")
        tampered_document = desktop.loadComponentFromURL(
            "private:factory/swriter", "_blank", 0, tuple()
        )
        require(tampered_document is not None,
                "LibreOffice could not create the alternate Writer document.")
        try:
            tampered_document.getText().setString(
                "Different synthetic content; this is not the signed document."
            )
            tampered_document.storeAsURL(
                uno.systemPathToFileUrl(str(tampered_path)),
                (
                    property_value("FilterName", "writer8"),
                    property_value("Overwrite", True),
                ),
            )
            require(tampered_path.is_file(),
                    "LibreOffice did not save the alternate Writer ODT.")
            shutil.copy2(tampered_path, tampered_signed_path)
            shutil.copy2(sidecar_path, tampered_sidecar)
            tampered_signed_document = desktop.loadComponentFromURL(
                uno.systemPathToFileUrl(str(tampered_signed_path)), "_blank", 0, tuple()
            )
            require(tampered_signed_document is not None,
                    "LibreOffice could not open the alternate Signed_ document.")
            tampered_frame = tampered_signed_document.getCurrentController().getFrame()
            tampered_result = verify_active_writer_document(
                tampered_frame, bridge, verification_mode="account", account_fingerprint=fingerprint
            )
            require(tampered_result.get("verification_completed") is True,
                    "Tampered-document verification did not complete.")
            require(tampered_result.get("integrity_valid") is False,
                    "The verifier accepted a different Signed_ Writer document.")
        finally:
            if tampered_signed_document is not None:
                tampered_signed_document.close(True)
                tampered_signed_document = None
            tampered_document.close(True)
            tampered_document = None

        # Exercise the explicit alternate sidecar protocol path introduced for
        # moved/renamed evidence. The UI file-picker remains an interactive gate.
        relocated_sidecar = root / "recovered-writer-evidence.mjksig"
        os.replace(sidecar_path, relocated_sidecar)
        recovered_result = bridge.request(
            "verify_document_detached",
            source_path=str(signed_document_path),
            sidecar_path=str(relocated_sidecar),
            verification_mode="account",
            account_fingerprint=fingerprint,
        )
        require(recovered_result.get("verification_completed") is True,
                "Verification using an explicitly selected sidecar did not complete.")
        require(recovered_result.get("integrity_valid") is True,
                "The bridge could not verify the document using its relocated sidecar.")
        require(not sidecar_path.exists() and relocated_sidecar.is_file(),
                "The bridge unexpectedly recreated or moved the alternate sidecar.")

        print(
            "Headless Writer E2E passed: account create/lock/unlock, detached signing, "
            "explicit account-mode verification, tamper rejection, and relocated-sidecar verification."
        )
    finally:
        for opened_document in (
            tampered_signed_document,
            tampered_document,
            signed_document,
            document,
        ):
            if opened_document is not None:
                try:
                    opened_document.close(True)
                except Exception:
                    pass
        try:
            if bridge is not None:
                bridge.close()
        finally:
            temporary.cleanup()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Headless Writer E2E failed: {}".format(error), file=sys.stderr)
        raise

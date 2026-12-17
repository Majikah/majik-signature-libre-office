"""Tests for reproducible and safe OXT packaging."""

import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import xml.etree.ElementTree as ET

import package_oxt
from package_oxt import PackageError, SUPPORTED_TARGETS, build_package, validate_package


MANIFEST_NS = "http://openoffice.org/2001/manifest"
DESCRIPTION_NS = "http://openoffice.org/extensions/description/2006"


def _write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class PackageOxtTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.extension = self.root / "extension"
        self.extension.mkdir()
        self.project_license = "Apache License, Version 2.0\\nSynthetic packaging test license.\\n"
        _write(self.root / "LICENSE", self.project_license)
        _write(
            self.extension / "description.xml",
            '<description xmlns="{}" xmlns:xlink="http://www.w3.org/1999/xlink"><identifier value="org.majikah.signature.libreoffice"/><version value="0.1.0"/><extension-description><src lang="en" xlink:href="description/desc_en.txt"/></extension-description></description>'.format(DESCRIPTION_NS),
        )
        manifest = ET.Element("manifest:manifest", {
            "xmlns:manifest": MANIFEST_NS,
        })
        entries = [
            ("Addons.xcu", "application/vnd.sun.star.configuration-data"),
            ("ProtocolHandler.xcu", "application/vnd.sun.star.configuration-data"),
            ("description/desc_en.txt", "text/plain"),
            ("python/majik_signature/component.py", "application/vnd.sun.star.uno-component;type=Python"),
        ]
        for path, media_type in entries:
            ET.SubElement(manifest, "manifest:file-entry", {
                "manifest:full-path": path,
                "manifest:media-type": media_type,
            })
            _write(self.extension / path, "# test file\n")
        meta = self.extension / "META-INF" / "manifest.xml"
        meta.parent.mkdir(parents=True, exist_ok=True)
        ET.ElementTree(manifest).write(meta, encoding="utf-8", xml_declaration=True)
        for name in ("ui.py", "account_ui.py", "bridge_client.py", "startup_ui.py"):
            _write(self.extension / "python/majik_signature" / name, "# test module\n")

        self.bridge = self.root / "majik-signature-office-bridge"
        fake_elf = bytearray(b"\x7fELF" + b"\x00" * 2044)
        fake_elf[4] = 2
        fake_elf[5] = 1
        fake_elf[18:20] = b"\x3e\x00"
        self.bridge.write_bytes(fake_elf)
        self.bridge.chmod(0o755)
        self.output = self.root / "dist"
        self.package = self.output / "majik-signature-test.oxt"

    def tearDown(self):
        self.temp.cleanup()

    def test_builds_package_with_native_binary_and_checksum(self):
        package, checksum_path, digest = build_package(
            self.extension, self.bridge, "linux-x86_64", self.package
        )
        self.assertTrue(package.is_file())
        self.assertTrue(checksum_path.is_file())
        self.assertEqual(digest, hashlib.sha256(package.read_bytes()).hexdigest())
        with zipfile.ZipFile(package) as archive:
            name = "bridge/bin/linux-x86_64/majik-signature-office-bridge"
            self.assertIn(name, archive.namelist())
            self.assertEqual(archive.read(name), self.bridge.read_bytes())
            info = archive.getinfo(name)
            self.assertTrue(((info.external_attr >> 16) & 0o111) != 0)
            manifest_root = ET.fromstring(archive.read("META-INF/manifest.xml"))
            bridge_entries = [
                item for item in manifest_root.findall(
                    "{{{}}}file-entry".format(MANIFEST_NS)
                )
                if item.get("{{{}}}full-path".format(MANIFEST_NS)) == name
            ]
            self.assertEqual(len(bridge_entries), 1)
            self.assertEqual(
                bridge_entries[0].get("{{{}}}media-type".format(MANIFEST_NS)),
                "application/vnd.sun.star.executable",
            )
            self.assertEqual(archive.namelist()[0], "META-INF/manifest.xml")
            self.assertEqual(archive.read("LICENSE").decode("utf-8"), self.project_license)
            manifest_license_entries = [
                item for item in manifest_root.findall(
                    "{{{}}}file-entry".format(MANIFEST_NS)
                )
                if item.get("{{{}}}full-path".format(MANIFEST_NS)) == "LICENSE"
            ]
            self.assertEqual(len(manifest_license_entries), 1)
            self.assertEqual(
                manifest_license_entries[0].get("{{{}}}media-type".format(MANIFEST_NS)),
                "text/plain",
            )

    def test_packaging_requires_the_repository_project_license(self):
        (self.root / "LICENSE").unlink()
        with self.assertRaisesRegex(PackageError, "repository-level LICENSE file is missing"):
            build_package(
                self.extension, self.bridge, "linux-x86_64", self.package
            )

    def test_copies_repository_level_logo_into_oxt_and_registers_png(self):
        logo = self.root / "assets" / "icon.png"
        logo.parent.mkdir(parents=True, exist_ok=True)
        logo_bytes = bytes.fromhex("89504e470d0a1a0a") + b"logo-payload"
        logo.write_bytes(logo_bytes)

        package, _, _ = build_package(
            self.extension, self.bridge, "linux-x86_64", self.package
        )
        with zipfile.ZipFile(package) as archive:
            self.assertEqual(archive.read("assets/icon.png"), logo_bytes)
            manifest_root = ET.fromstring(archive.read("META-INF/manifest.xml"))
            logo_entries = [
                item for item in manifest_root.findall(
                    "{{{}}}file-entry".format(MANIFEST_NS)
                )
                if item.get("{{{}}}full-path".format(MANIFEST_NS)) == "assets/icon.png"
            ]
            self.assertEqual(len(logo_entries), 1)
            self.assertEqual(
                logo_entries[0].get("{{{}}}media-type".format(MANIFEST_NS)),
                "image/png",
            )

    def test_extension_manager_icon_is_declared_and_packaged(self):
        logo = self.root / "assets" / "icon.png"
        logo.parent.mkdir(parents=True, exist_ok=True)
        logo.write_bytes(bytes.fromhex("89504e470d0a1a0a") + b"extension-icon")

        descriptor_path = self.extension / "description.xml"
        descriptor = descriptor_path.read_text(encoding="utf-8")
        descriptor = descriptor.replace(
            "</description>",
            '<icon><default xlink:href="assets/icon.png"/></icon></description>',
        )
        descriptor_path.write_text(descriptor, encoding="utf-8")

        package, _, _ = build_package(
            self.extension, self.bridge, "linux-x86_64", self.package
        )
        with zipfile.ZipFile(package) as archive:
            self.assertIn("assets/icon.png", archive.namelist())
            parsed = ET.fromstring(archive.read("description.xml"))
            icon = parsed.find("{%s}icon" % DESCRIPTION_NS)
            self.assertIsNotNone(icon)
            self.assertEqual(
                icon.find("{%s}default" % DESCRIPTION_NS).get(
                    "{http://www.w3.org/1999/xlink}href"
                ),
                "assets/icon.png",
            )

    def test_rejects_extension_icon_metadata_that_references_missing_asset(self):
        descriptor_path = self.extension / "description.xml"
        descriptor = descriptor_path.read_text(encoding="utf-8")
        descriptor = descriptor.replace(
            "</description>",
            '<icon><default xlink:href="assets/missing.png"/></icon></description>',
        )
        descriptor_path.write_text(descriptor, encoding="utf-8")
        with self.assertRaisesRegex(PackageError, "missing extension icon"):
            build_package(
                self.extension, self.bridge, "linux-x86_64", self.package
            )

    def test_rejects_invalid_repository_level_logo(self):
        logo = self.root / "assets" / "icon.png"
        logo.parent.mkdir(parents=True, exist_ok=True)
        logo.write_bytes(b"not a PNG")

        with self.assertRaisesRegex(PackageError, "not a PNG image"):
            build_package(
                self.extension, self.bridge, "linux-x86_64", self.package
            )

    def test_rejects_bridge_binary_missing_executable_manifest_registration(self):
        package, _, _ = build_package(
            self.extension, self.bridge, "linux-x86_64", self.package
        )
        invalid_package = self.output / "unregistered-bridge.oxt"
        with zipfile.ZipFile(package, "r") as source:
            members = {name: source.read(name) for name in source.namelist()}

        manifest_root = ET.fromstring(members["META-INF/manifest.xml"])
        bridge_path = "bridge/bin/linux-x86_64/majik-signature-office-bridge"
        for entry in list(manifest_root):
            if entry.get("{{{}}}full-path".format(MANIFEST_NS)) == bridge_path:
                manifest_root.remove(entry)
        members["META-INF/manifest.xml"] = ET.tostring(
            manifest_root, encoding="utf-8", xml_declaration=True
        )
        with zipfile.ZipFile(invalid_package, "w", compression=zipfile.ZIP_DEFLATED) as target:
            for name, data in members.items():
                target.writestr(name, data)

        with self.assertRaisesRegex(PackageError, "register the Rust bridge as"):
            validate_package(invalid_package, "linux-x86_64")

    def test_validates_windows_package_without_named_temporary_file(self):
        bridge = self.root / "majik-signature-office-bridge.exe"
        fake_pe = bytearray(2048)
        fake_pe[:2] = b"MZ"
        fake_pe[0x3C:0x40] = (0x80).to_bytes(4, "little")
        fake_pe[0x80:0x84] = bytes((0x50, 0x45, 0x00, 0x00))
        fake_pe[0x84:0x86] = bytes((0x64, 0x86))
        bridge.write_bytes(fake_pe)

        package_path = self.output / "majik-signature-windows-test.oxt"
        package, _, _ = build_package(
            self.extension, bridge, "windows-x86_64", package_path
        )
        with patch(
            "package_oxt.tempfile.NamedTemporaryFile",
            side_effect=AssertionError("archive validation must not use a temporary file"),
        ):
            validate_package(package, "windows-x86_64")

        with zipfile.ZipFile(package) as archive:
            name = "bridge/bin/windows-x86_64/majik-signature-office-bridge.exe"
            self.assertEqual(archive.read(name), bytes(fake_pe))

    def test_rejects_unknown_platform_target(self):
        with self.assertRaises(PackageError):
            build_package(self.extension, self.bridge, "android-arm64", self.package)

    def test_rejects_missing_component_source(self):
        (self.extension / "python/majik_signature/component.py").unlink()
        with self.assertRaises(PackageError):
            build_package(self.extension, self.bridge, "linux-x86_64", self.package)

    def test_rejects_manifest_references_to_missing_files(self):
        _write(
            self.extension / "META-INF/manifest.xml",
            '<manifest:manifest xmlns:manifest="{}"><manifest:file-entry manifest:full-path="missing.xcu" manifest:media-type="application/vnd.sun.star.configuration-data"/></manifest:manifest>'.format(MANIFEST_NS),
        )
        with self.assertRaises(PackageError):
            build_package(self.extension, self.bridge, "linux-x86_64", self.package)

    def test_rejects_symlinks_in_source_tree(self):
        alias = self.extension / "python/majik_signature/unsafe.py"
        try:
            alias.symlink_to(self.extension / "python/majik_signature/ui.py")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable")
        with self.assertRaises(PackageError):
            build_package(self.extension, self.bridge, "linux-x86_64", self.package)

    def test_rejects_wrong_executable_architecture_before_packaging(self):
        wrong_arch = self.root / "wrong-arch-bridge"
        wrong_arch.write_bytes(b"X" * 2048)
        wrong_arch.chmod(0o755)
        with self.assertRaises(PackageError):
            build_package(self.extension, wrong_arch, "linux-x86_64", self.package)

    def test_validation_rejects_wrong_target(self):
        build_package(self.extension, self.bridge, "linux-x86_64", self.package)
        with self.assertRaises(PackageError):
            validate_package(self.package, "windows-x86_64")


if __name__ == "__main__":
    unittest.main()

"""Tests for the multi-platform universal OXT packager and staging layout."""

import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET

from package_oxt import PackageError
from package_universal_oxt import build_universal_package


MANIFEST_NS = "http://openoffice.org/2001/manifest"
DESCRIPTION_NS = "http://openoffice.org/extensions/description/2006"


def write_file(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def fake_elf(path):
    value = bytearray(b"\x7fELF" + b"\x00" * 2044)
    value[4] = 2
    value[5] = 1
    value[18:20] = b"\x3e\x00"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value)
    path.chmod(0o755)


def fake_pe(path):
    value = bytearray(2048)
    value[:2] = b"MZ"
    value[0x3C:0x40] = (0x80).to_bytes(4, "little")
    value[0x80:0x84] = bytes((0x50, 0x45, 0x00, 0x00))
    value[0x84:0x86] = bytes((0x64, 0x86))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value)


def fake_macho_arm64(path):
    value = bytearray(b"\xcf\xfa\xed\xfe\x0c\x00\x00\x01" + b"\x00" * 2040)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value)
    path.chmod(0o755)


class UniversalOxtTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.extension = self.root / "extension"
        self.extension.mkdir()
        write_file(self.root / "LICENSE", "Apache License, Version 2.0\nTest license\n")
        self.changelog_text = "# Changelog\n\n## 1.0.0 — Initial release\n\n- Universal OXT packaging.\n"
        write_file(self.root / "CHANGELOG.md", self.changelog_text)
        write_file(
            self.extension / "description.xml",
            '<description xmlns="{}" xmlns:xlink="http://www.w3.org/1999/xlink">'
            '<identifier value="org.majikah.signature.libreoffice"/>'
            '<version value="1.0.0"/>'
            '<extension-description><src lang="en" xlink:href="description/desc_en.txt"/>'
            '</extension-description></description>'.format(DESCRIPTION_NS),
        )

        manifest = ET.Element("manifest:manifest", {"xmlns:manifest": MANIFEST_NS})
        entries = [
            ("Addons.xcu", "application/vnd.sun.star.configuration-data"),
            ("ProtocolHandler.xcu", "application/vnd.sun.star.configuration-data"),
            ("description/desc_en.txt", "text/plain"),
            ("python/majik_signature/component.py", "application/vnd.sun.star.uno-component;type=Python"),
        ]
        for relative, media_type in entries:
            ET.SubElement(
                manifest,
                "manifest:file-entry",
                {
                    "manifest:full-path": relative,
                    "manifest:media-type": media_type,
                },
            )
            write_file(self.extension / relative, "# test\n")

        manifest_path = self.extension / "META-INF" / "manifest.xml"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        ET.ElementTree(manifest).write(manifest_path, encoding="utf-8", xml_declaration=True)

        for name in ("ui.py", "account_ui.py", "bridge_client.py", "startup_ui.py"):
            write_file(self.extension / "python/majik_signature" / name, "# module\n")

        self.bin = self.root / "bin"
        self.windows_bridge = self.bin / "windows-x86_64" / "majik-signature-office-bridge.exe"
        self.linux_bridge = self.bin / "linux-x86_64" / "majik-signature-office-bridge"
        fake_pe(self.windows_bridge)
        fake_elf(self.linux_bridge)
        self.output = self.root / "release-staging"
        self.version_directory = self.output / "1.0.0"
        self.package_path = self.version_directory / "majik-signature-libreoffice-1.0.0-universal.oxt"

    def tearDown(self):
        self.temp.cleanup()

    def test_builds_one_oxt_and_stages_versioned_release_assets(self):
        package, checksum, digest, targets = build_universal_package(self.extension, self.bin, self.output)
        self.assertEqual(targets, ["windows-x86_64", "linux-x86_64"])
        self.assertEqual(package.resolve(), self.package_path.resolve())
        self.assertTrue(package.is_file())
        self.assertTrue(checksum.is_file())
        self.assertEqual(digest, hashlib.sha256(package.read_bytes()).hexdigest())
        self.assertEqual((self.version_directory / "CHANGELOG.md").read_text(encoding="utf-8"), self.changelog_text)

        with zipfile.ZipFile(package) as archive:
            names = archive.namelist()
            self.assertIn("CHANGELOG.md", names)
            self.assertIn("bridge/bin/windows-x86_64/majik-signature-office-bridge.exe", names)
            self.assertIn("bridge/bin/linux-x86_64/majik-signature-office-bridge", names)
            manifest = ET.fromstring(archive.read("META-INF/manifest.xml"))
            changelog_entries = [
                entry for entry in manifest.findall("{{{}}}file-entry".format(MANIFEST_NS))
                if entry.get("{{{}}}full-path".format(MANIFEST_NS)) == "CHANGELOG.md"
            ]
            self.assertEqual(len(changelog_entries), 1)
            self.assertEqual(changelog_entries[0].get("{{{}}}media-type".format(MANIFEST_NS)), "text/markdown")
            self.assertEqual(archive.read("CHANGELOG.md"), (self.root / "CHANGELOG.md").read_bytes())

            descriptor = ET.fromstring(archive.read("description.xml"))
            platforms = descriptor.findall("{{{}}}platform".format(DESCRIPTION_NS))
            self.assertEqual(len(platforms), 1)
            self.assertEqual(platforms[0].get("value"), "windows_x86_64,linux_x86_64")

    def test_includes_macos_when_its_binary_is_present(self):
        mac_binary = self.bin / "macos-aarch64" / "majik-signature-office-bridge"
        fake_macho_arm64(mac_binary)
        package, _, _, targets = build_universal_package(self.extension, self.bin, self.output)
        self.assertEqual(targets, ["windows-x86_64", "linux-x86_64", "macos-aarch64"])
        with zipfile.ZipFile(package) as archive:
            self.assertIn("bridge/bin/macos-aarch64/majik-signature-office-bridge", archive.namelist())
            descriptor = ET.fromstring(archive.read("description.xml"))
            platforms = descriptor.findall("{{{}}}platform".format(DESCRIPTION_NS))
            self.assertEqual(platforms[0].get("value"), "windows_x86_64,linux_x86_64,macosx_aarch64")

    def test_requires_windows_and_linux_binaries(self):
        self.linux_bridge.unlink()
        (self.bin / "linux-x86_64").rmdir()
        with self.assertRaisesRegex(PackageError, "requires these binaries"):
            build_universal_package(self.extension, self.bin, self.output)

    def test_rejects_a_target_folder_with_a_missing_binary(self):
        self.linux_bridge.unlink()
        with self.assertRaisesRegex(PackageError, "expected bridge binary is missing"):
            build_universal_package(self.extension, self.bin, self.output)

    def test_requires_root_changelog(self):
        (self.root / "CHANGELOG.md").unlink()
        with self.assertRaisesRegex(PackageError, "CHANGELOG.md is required"):
            build_universal_package(self.extension, self.bin, self.output)

    def test_requires_version_heading_in_changelog(self):
        write_file(self.root / "CHANGELOG.md", "# Changelog\n\n## 0.9.0\n")
        with self.assertRaisesRegex(PackageError, "version heading"):
            build_universal_package(self.extension, self.bin, self.output)

    def test_can_require_macos_for_a_future_release(self):
        with self.assertRaisesRegex(PackageError, "MacOS was requested"):
            build_universal_package(self.extension, self.bin, self.output, require_macos=True)


if __name__ == "__main__":
    unittest.main()

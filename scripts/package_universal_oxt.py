#!/usr/bin/env python3
"""Assemble one multi-platform LibreOffice OXT and versioned release staging folder."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import stat
import tempfile
import xml.etree.ElementTree as ET
import zipfile

import package_oxt as base


TARGETS = {
    "windows-x86_64": {
        "binary": "majik-signature-office-bridge.exe",
        "platform_id": "windows_x86_64",
        "is_windows": True,
    },
    "linux-x86_64": {
        "binary": "majik-signature-office-bridge",
        "platform_id": "linux_x86_64",
        "is_windows": False,
    },
    "macos-aarch64": {
        "binary": "majik-signature-office-bridge",
        "platform_id": "macosx_aarch64",
        "is_windows": False,
    },
}
REQUIRED_TARGETS = ("windows-x86_64", "linux-x86_64")
DESCRIPTION_NS = "http://openoffice.org/extensions/description/2006"
CHANGELOG_NAME = "CHANGELOG.md"
CHANGELOG_MEDIA_TYPE = "text/markdown"


def validate_changelog(extension_root, version):
    """Require a non-empty, versioned root changelog before creating release output."""
    source = Path(extension_root).resolve().parent / CHANGELOG_NAME
    if source.is_symlink() or not source.is_file():
        raise base.PackageError("Root CHANGELOG.md is required and must be a regular file")
    try:
        content = source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise base.PackageError("CHANGELOG.md must be readable UTF-8 text: {}".format(error))
    if not content.strip():
        raise base.PackageError("CHANGELOG.md must not be empty")
    heading = re.compile(r"(?m)^##\s+\[?{}\]?(?:\s|$)".format(re.escape(version)))
    if not heading.search(content):
        raise base.PackageError(
            "CHANGELOG.md must contain a version heading for {} (for example: ## {})".format(version, version)
        )
    return source


def discover_binaries(bin_directory, require_macos=False):
    """Detect available supported binaries and require Windows/Linux for the first universal build."""
    root = Path(bin_directory)
    if not root.is_dir() or root.is_symlink():
        raise base.PackageError("The bin directory is missing, is not a directory, or is a symbolic link")

    discovered = {}
    for target, settings in TARGETS.items():
        target_directory = root / target
        binary_path = target_directory / settings["binary"]
        if target_directory.is_symlink():
            raise base.PackageError("A target binary directory must not be a symbolic link: {}".format(target))
        if target_directory.exists() and not target_directory.is_dir():
            raise base.PackageError("A target binary path is not a directory: {}".format(target))
        if not target_directory.exists():
            continue
        if not binary_path.is_file() or binary_path.is_symlink():
            raise base.PackageError(
                "The target directory exists but its expected bridge binary is missing or unsafe: {}".format(binary_path)
            )
        if binary_path.stat().st_size < 1024:
            raise base.PackageError("The bridge binary is unexpectedly small: {}".format(binary_path))
        if binary_path.stat().st_size > base.MAX_PACKAGE_FILE_BYTES:
            raise base.PackageError("The bridge binary exceeds the package file size limit: {}".format(binary_path))
        base._validate_bridge_binary(binary_path, target)
        discovered[target] = binary_path

    missing = [target for target in REQUIRED_TARGETS if target not in discovered]
    if missing:
        raise base.PackageError(
            "A universal Windows/Linux OXT requires these binaries in bin/<target>/: {}".format(", ".join(missing))
        )
    if require_macos and "macos-aarch64" not in discovered:
        raise base.PackageError("MacOS was requested but bin/macos-aarch64/majik-signature-office-bridge is missing")
    return discovered


def set_descriptor_platforms(extension_stage, targets):
    """Write only the platform identifiers for which this OXT actually contains a bridge."""
    descriptor_path = Path(extension_stage) / "description.xml"
    ET.register_namespace("", DESCRIPTION_NS)
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    tree = ET.parse(str(descriptor_path))
    root = tree.getroot()
    platform_tag = "{{{}}}platform".format(DESCRIPTION_NS)
    for existing in list(root.findall(platform_tag)):
        root.remove(existing)
    platform_value = ",".join(TARGETS[target]["platform_id"] for target in TARGETS if target in targets)
    root.append(ET.Element(platform_tag, {"value": platform_value}))
    tree.write(str(descriptor_path), encoding="UTF-8", xml_declaration=True)


def stage_changelog(source, extension_stage):
    """Include the required changelog in the OXT and register it in the extension manifest."""
    source = Path(source)
    destination = Path(extension_stage) / CHANGELOG_NAME
    if destination.exists():
        if destination.is_symlink() or not destination.is_file():
            raise base.PackageError("The staged OXT CHANGELOG.md must be a regular file")
        if destination.read_bytes() != source.read_bytes():
            raise base.PackageError("Conflicting CHANGELOG.md files exist in the extension and repository root")
    else:
        shutil.copy2(str(source), str(destination))
    base._register_manifest_entry(extension_stage, CHANGELOG_NAME, CHANGELOG_MEDIA_TYPE)


def write_archive(stage, output):
    relative_files = sorted(
        path.relative_to(stage).as_posix() for path in stage.rglob("*") if path.is_file()
    )
    ordered = ["META-INF/manifest.xml"] + [item for item in relative_files if item != "META-INF/manifest.xml"]
    timestamp = base._zip_timestamp()
    with zipfile.ZipFile(str(output), "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for relative in ordered:
            source = stage / relative
            info = zipfile.ZipInfo(relative, date_time=timestamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            mode = stat.S_IMODE(source.stat().st_mode) or 0o644
            if relative.startswith("bridge/bin/") and not relative.endswith(".exe"):
                mode = 0o755
            info.external_attr = (stat.S_IFREG | mode) << 16
            archive.writestr(info, source.read_bytes())


def validate_universal_package(package_path, targets):
    """Run the existing strict OXT validator for each included executable and descriptor metadata."""
    for target in targets:
        base.validate_package(package_path, target)
    with zipfile.ZipFile(str(package_path), "r") as archive:
        descriptor = ET.fromstring(archive.read("description.xml"))
        platforms = descriptor.findall("{{{}}}platform".format(DESCRIPTION_NS))
        if len(platforms) != 1:
            raise base.PackageError("Universal OXT must declare exactly one platform element")
        expected = ",".join(TARGETS[target]["platform_id"] for target in TARGETS if target in targets)
        actual = platforms[0].get("value", "")
        if actual != expected:
            raise base.PackageError(
                "OXT platform metadata does not match its included bridge binaries: expected {}, got {}".format(expected, actual)
            )

        names = set(archive.namelist())
        if CHANGELOG_NAME not in names:
            raise base.PackageError("Universal OXT is missing the required CHANGELOG.md")
        manifest = ET.fromstring(archive.read("META-INF/manifest.xml"))
        changelog_entries = [
            entry for entry in manifest.findall(base.MANIFEST_NS + "file-entry")
            if entry.get(base.MANIFEST_NS + "full-path") == CHANGELOG_NAME
        ]
        if len(changelog_entries) != 1 or changelog_entries[0].get(base.MANIFEST_NS + "media-type") != CHANGELOG_MEDIA_TYPE:
            raise base.PackageError("CHANGELOG.md must have exactly one text/markdown manifest entry")

        for target in targets:
            settings = TARGETS[target]
            member = "bridge/bin/{}/{}".format(target, settings["binary"])
            if member not in names:
                raise base.PackageError("Universal OXT is missing {}".format(member))
            with archive.open(member, "r") as executable:
                base._validate_bridge_binary_header(executable.read(4096), target)
            if not settings["is_windows"]:
                info = archive.getinfo(member)
                mode = (info.external_attr >> 16) & 0o777
                if mode & 0o111 == 0:
                    raise base.PackageError("OXT did not preserve executable permissions for {}".format(member))
        if archive.testzip() is not None:
            raise base.PackageError("OXT archive CRC verification failed")


def build_universal_package(extension_root, bin_directory, output, require_macos=False):
    """Build one OXT and place release assets under <output>/<extension-version>/."""
    source_root = Path(extension_root).resolve()
    output_path = Path(output).resolve()
    base._validate_source_tree(source_root)
    version = base._read_descriptor(source_root)
    changelog_source = validate_changelog(source_root, version)
    binaries = discover_binaries(bin_directory, require_macos=require_macos)
    targets = list(binaries.keys())
    base._manifest_entries(source_root)

    if output_path.suffix.lower() == ".oxt":
        package_directory = output_path.parent
        package_directory.mkdir(parents=True, exist_ok=True)
    else:
        package_directory = output_path / version
        package_directory.mkdir(parents=True, exist_ok=True)
        output_path = package_directory / "majik-signature-libreoffice-{}-universal.oxt".format(version)

    with tempfile.TemporaryDirectory(prefix="majik-oxt-universal-") as temporary:
        stage = Path(temporary) / "package"
        shutil.copytree(str(source_root), str(stage))
        for target in targets:
            settings = TARGETS[target]
            relative = "bridge/bin/{}/{}".format(target, settings["binary"])
            destination = stage / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(binaries[target]), str(destination))
            if not settings["is_windows"]:
                destination.chmod(0o755)
            base._register_executable_manifest_entry(stage, relative)
        base._stage_project_license(source_root, stage)
        base._stage_optional_logo_asset(source_root, stage)
        stage_changelog(changelog_source, stage)
        set_descriptor_platforms(stage, targets)
        base._validate_source_tree(stage)
        base._manifest_entries(stage)
        write_archive(stage, output_path)

    validate_universal_package(output_path, targets)
    shutil.copy2(str(changelog_source), str(package_directory / CHANGELOG_NAME))
    digest = hashlib.sha256(output_path.read_bytes()).hexdigest()
    checksum_path = output_path.with_suffix(output_path.suffix + ".sha256")
    checksum_path.write_text("{}  {}\n".format(digest, output_path.name), encoding="ascii")
    return output_path, checksum_path, digest, targets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extension-root", required=True, help="Directory containing description.xml")
    parser.add_argument("--bin-directory", required=True, help="Directory containing <target>/<bridge executable>")
    parser.add_argument("--output", required=True, help="Release staging root or explicit OXT filename")
    parser.add_argument("--require-macos", action="store_true", help="Also require a macos-aarch64 bridge binary")
    args = parser.parse_args()
    try:
        package, checksum, digest, targets = build_universal_package(
            args.extension_root, args.bin_directory, args.output, require_macos=args.require_macos
        )
    except (base.PackageError, OSError, ET.ParseError, zipfile.BadZipFile) as error:
        parser.error(str(error))
    print("Built: {}".format(package))
    print("Release staging directory: {}".format(package.parent))
    print("Included targets: {}".format(", ".join(targets)))
    print("SHA-256: {}".format(digest))
    print("Checksum: {}".format(checksum))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Build and validate a platform-specific LibreOffice OXT package."""

import argparse
import datetime as dt
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import xml.etree.ElementTree as ET
import zipfile


SUPPORTED_TARGETS = {
    "linux-x86_64": ("majik-signature-office-bridge", "linux"),
    "windows-x86_64": ("majik-signature-office-bridge.exe", "windows"),
    "macos-aarch64": ("majik-signature-office-bridge", "macos"),
}
MANIFEST_NS_URI = "http://openoffice.org/2001/manifest"
MANIFEST_NS = "{{{}}}".format(MANIFEST_NS_URI)
EXECUTABLE_MEDIA_TYPE = "application/vnd.sun.star.executable"
DESCRIPTION_NS = "{http://openoffice.org/extensions/description/2006}"
EXTENSION_ID = "org.majikah.signature.libreoffice"
COMPONENT_PATH = "python/majik_signature/component.py"
MAX_PACKAGE_FILE_BYTES = 128 * 1024 * 1024
LOGO_RELATIVE_PATH = "assets/icon.png"
LOGO_MEDIA_TYPE = "image/png"
DESCRIPTION_TEXT_MEDIA_TYPE = "text/plain"
PROJECT_LICENSE_RELATIVE_PATH = "LICENSE"
PROJECT_LICENSE_MEDIA_TYPE = "text/plain"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_LOGO_BYTES = 16 * 1024 * 1024


class PackageError(RuntimeError):
    """Raised when an extension package cannot be built safely."""


def _safe_relative(path):
    parsed = PurePosixPath(path)
    if parsed.is_absolute() or ".." in parsed.parts or not parsed.parts:
        raise PackageError("Unsafe extension package path: {}".format(path))
    return parsed.as_posix()


def _read_descriptor(root):
    descriptor = root / "description.xml"
    if not descriptor.is_file():
        raise PackageError("extension/description.xml is missing")
    try:
        document = ET.parse(str(descriptor)).getroot()
    except ET.ParseError as error:
        raise PackageError("description.xml is invalid XML: {}".format(error))
    identifier = document.find(DESCRIPTION_NS + "identifier")
    version = document.find(DESCRIPTION_NS + "version")
    if identifier is None or identifier.get("value") != EXTENSION_ID:
        raise PackageError("description.xml has an unexpected extension identifier")
    if version is None or not version.get("value"):
        raise PackageError("description.xml must declare a non-empty version")
    return version.get("value")


def _localized_description_sources(document):
    """Return validated relative paths for localized Extension Manager descriptions."""
    extension_description = document.find(DESCRIPTION_NS + "extension-description")
    if extension_description is None:
        raise PackageError("description.xml must declare an extension-description")
    sources = extension_description.findall(DESCRIPTION_NS + "src")
    if not sources:
        raise PackageError("extension-description must contain at least one localized source")

    result = []
    seen_paths = set()
    for source in sources:
        language = source.get("lang")
        href = source.get("{http://www.w3.org/1999/xlink}href")
        if not language or not href:
            raise PackageError("Every extension description source needs lang and xlink:href")
        relative = _safe_relative(href)
        if relative in seen_paths:
            raise PackageError("Localized extension description paths must be unique")
        seen_paths.add(relative)
        result.append((relative, language))
    return result


def _manifest_entries(root):
    manifest = root / "META-INF" / "manifest.xml"
    if not manifest.is_file():
        raise PackageError("META-INF/manifest.xml is missing")
    try:
        document = ET.parse(str(manifest)).getroot()
    except ET.ParseError as error:
        raise PackageError("manifest.xml is invalid XML: {}".format(error))
    entries = []
    for entry in document.findall(MANIFEST_NS + "file-entry"):
        path = entry.get(MANIFEST_NS + "full-path")
        media_type = entry.get(MANIFEST_NS + "media-type")
        if not path or not media_type:
            raise PackageError("Every manifest file-entry needs full-path and media-type")
        relative = _safe_relative(path)
        if relative == "/":
            continue
        if not (root / relative).is_file():
            raise PackageError("Manifest references a missing file: {}".format(relative))
        entries.append((relative, media_type))
    required = {
        "Addons.xcu": "application/vnd.sun.star.configuration-data",
        "ProtocolHandler.xcu": "application/vnd.sun.star.configuration-data",
        COMPONENT_PATH: "application/vnd.sun.star.uno-component;type=Python",
    }
    for path, media_type in required.items():
        if (path, media_type) not in entries:
            raise PackageError("Manifest is missing required registration: {}".format(path))

    try:
        descriptor = ET.parse(str(root / "description.xml")).getroot()
    except (ET.ParseError, OSError) as error:
        raise PackageError("Could not read extension description metadata: {}".format(error))
    for description_path, _language in _localized_description_sources(descriptor):
        description_file = root / description_path
        if not description_file.is_file():
            raise PackageError("Localized extension description is missing: {}".format(description_path))
        if (description_path, DESCRIPTION_TEXT_MEDIA_TYPE) not in entries:
            raise PackageError(
                "Manifest must register the localized description as text/plain: {}".format(
                    description_path
                )
            )
        try:
            description_text = description_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise PackageError(
                "Localized extension description must be readable UTF-8 text: {}".format(error)
            )
        if not description_text.strip():
            raise PackageError("Localized extension description must not be empty: {}".format(description_path))
    return entries


def _validate_source_tree(root):
    if not root.is_dir():
        raise PackageError("Extension source directory does not exist")
    for path in root.rglob("*"):
        if path.is_symlink():
            raise PackageError("Symbolic links are not allowed in the OXT source tree")
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            _safe_relative(relative)
            if "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
                raise PackageError("Python cache files must not be packaged: {}".format(relative))
            if path.stat().st_size > MAX_PACKAGE_FILE_BYTES:
                raise PackageError("Source file exceeds the package file size limit: {}".format(relative))
    for required in ("Addons.xcu", "ProtocolHandler.xcu", "description.xml",
                     "META-INF/manifest.xml", COMPONENT_PATH,
                     "python/majik_signature/bridge_client.py",
                     "python/majik_signature/account_ui.py",
                     "python/majik_signature/ui.py", "python/majik_signature/startup_ui.py"):
        if not (root / required).is_file():
            raise PackageError("Required extension source is missing: {}".format(required))


def _validate_bridge_binary_header(header, target):
    """Reject executable header bytes whose format or architecture mismatches the OXT."""
    if target == "linux-x86_64":
        valid = len(header) >= 20 and header[:4] == b"\x7fELF" and header[4] == 2 and header[5] == 1 and header[18:20] == b"\x3e\x00"
    elif target == "windows-x86_64":
        valid = False
        if len(header) >= 64 and header[:2] == b"MZ":
            pe_offset = int.from_bytes(header[0x3C:0x40], "little")
            valid = (
                pe_offset + 6 <= len(header)
                and header[pe_offset:pe_offset + 4] == b"PE\x00\x00"
                and header[pe_offset + 4:pe_offset + 6] == b"\x64\x86"
            )
    elif target == "macos-aarch64":
        valid = (
            len(header) >= 8
            and header[:4] == b"\xcf\xfa\xed\xfe"
            and header[4:8] == b"\x0c\x00\x00\x01"
        )
    else:
        valid = False
    if not valid:
        raise PackageError("The supplied Rust bridge binary does not match target {}".format(target))


def _validate_bridge_binary(path, target):
    """Validate a bridge binary file without reading more than its format header."""
    with Path(path).open("rb") as source:
        _validate_bridge_binary_header(source.read(4096), target)


def _register_manifest_entry(extension_root, relative_path, media_type):
    """Register one staged extension payload in META-INF/manifest.xml."""
    relative_path = _safe_relative(relative_path)
    manifest_path = Path(extension_root) / "META-INF" / "manifest.xml"
    try:
        ET.register_namespace("manifest", MANIFEST_NS_URI)
        tree = ET.parse(str(manifest_path))
        root = tree.getroot()
    except (ET.ParseError, OSError) as error:
        raise PackageError("Could not update the staged OXT manifest: {}".format(error))

    matching = [
        entry for entry in root.findall(MANIFEST_NS + "file-entry")
        if entry.get(MANIFEST_NS + "full-path") == relative_path
    ]
    if matching:
        if len(matching) != 1 or matching[0].get(MANIFEST_NS + "media-type") != media_type:
            raise PackageError(
                "The extension payload has a conflicting OXT manifest entry: {}".format(relative_path)
            )
    else:
        ET.SubElement(
            root,
            MANIFEST_NS + "file-entry",
            {
                MANIFEST_NS + "full-path": relative_path,
                MANIFEST_NS + "media-type": media_type,
            },
        )
    tree.write(str(manifest_path), encoding="UTF-8", xml_declaration=True)


def _register_executable_manifest_entry(extension_root, relative_path):
    """Register a native helper as an executable package payload.

    LibreOffice only applies Unix executable permissions to package files
    declared with application/vnd.sun.star.executable in manifest.xml.
    """
    _register_manifest_entry(extension_root, relative_path, EXECUTABLE_MEDIA_TYPE)


def _validate_logo_png(path):
    """Reject symlinked, oversized, or non-PNG product-logo files."""
    path = Path(path)
    if path.is_symlink():
        raise PackageError("The Majik logo must not be a symbolic link")
    if not path.is_file():
        raise PackageError("The Majik logo path is not a regular file")
    size = path.stat().st_size
    if size < len(PNG_SIGNATURE) or size > MAX_LOGO_BYTES:
        raise PackageError("The Majik logo is empty or exceeds the 16 MiB limit")
    with path.open("rb") as source:
        if source.read(len(PNG_SIGNATURE)) != PNG_SIGNATURE:
            raise PackageError("assets/icon.png is not a PNG image")


def _stage_optional_logo_asset(source_root, stage):
    """Copy a repository-level assets/icon.png into the OXT when it is present."""
    source_root = Path(source_root)
    stage = Path(stage)
    staged_logo = stage / LOGO_RELATIVE_PATH
    repository_logo = source_root.parent / LOGO_RELATIVE_PATH

    if repository_logo.is_symlink():
        raise PackageError("The repository-level Majik logo must not be a symbolic link")
    if repository_logo.exists() and not repository_logo.is_file():
        raise PackageError("The repository-level Majik logo is not a regular file")

    if repository_logo.is_file():
        _validate_logo_png(repository_logo)
        staged_logo.parent.mkdir(parents=True, exist_ok=True)
        if staged_logo.exists():
            _validate_logo_png(staged_logo)
            if staged_logo.read_bytes() != repository_logo.read_bytes():
                raise PackageError(
                    "Conflicting logo files exist in extension/assets and repository assets"
                )
        else:
            shutil.copy2(str(repository_logo), str(staged_logo))

    if not staged_logo.exists():
        return False
    _validate_logo_png(staged_logo)
    _register_manifest_entry(stage, LOGO_RELATIVE_PATH, LOGO_MEDIA_TYPE)
    return True

def _stage_project_license(source_root, stage):
    """Include the repository's Apache-2.0 license in the installable OXT."""
    source_root = Path(source_root)
    stage = Path(stage)
    source_license = source_root.parent / PROJECT_LICENSE_RELATIVE_PATH
    staged_license = stage / PROJECT_LICENSE_RELATIVE_PATH

    if source_license.is_symlink():
        raise PackageError("The repository-level LICENSE must not be a symbolic link")
    if not source_license.is_file():
        raise PackageError("The repository-level LICENSE file is missing")
    if staged_license.exists():
        if staged_license.is_symlink() or not staged_license.is_file():
            raise PackageError("The staged OXT LICENSE must be a regular file")
        if staged_license.read_bytes() != source_license.read_bytes():
            raise PackageError("Conflicting LICENSE files exist in the extension and repository root")
    else:
        shutil.copy2(str(source_license), str(staged_license))

    try:
        license_text = staged_license.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise PackageError("The repository LICENSE must be readable UTF-8 text: {}".format(error))
    if not license_text.strip():
        raise PackageError("The repository LICENSE file must not be empty")

    _register_manifest_entry(
        stage,
        PROJECT_LICENSE_RELATIVE_PATH,
        PROJECT_LICENSE_MEDIA_TYPE,
    )


def _zip_timestamp():
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "315532800"))
    epoch = max(epoch, 315532800)
    maximum = int(dt.datetime(2107, 12, 31, 23, 59, 58, tzinfo=dt.timezone.utc).timestamp())
    epoch = min(epoch, maximum)
    value = dt.datetime.fromtimestamp(epoch, tz=dt.timezone.utc)
    return (value.year, value.month, value.day, value.hour, value.minute, value.second - value.second % 2)


def build_package(extension_root, bridge_binary, target, output_path):
    """Build one OXT containing the extension sources and target-native bridge binary."""
    if target not in SUPPORTED_TARGETS:
        raise PackageError("Unsupported OXT target: {}".format(target))
    binary_name, platform_name = SUPPORTED_TARGETS[target]
    source_root = Path(extension_root).resolve()
    binary_candidate = Path(bridge_binary)
    if binary_candidate.is_symlink():
        raise PackageError("The Rust bridge binary must not be a symbolic link")
    binary_source = binary_candidate.resolve()
    output = Path(output_path).resolve()

    _validate_source_tree(source_root)
    version = _read_descriptor(source_root)
    _manifest_entries(source_root)
    if not binary_source.is_file() or binary_source.is_symlink():
        raise PackageError("The Rust bridge binary is missing or is a symbolic link")
    if binary_source.stat().st_size < 1024:
        raise PackageError("The Rust bridge binary is unexpectedly small")
    _validate_bridge_binary(binary_source, target)
    if platform_name != "windows" and not os.access(str(binary_source), os.X_OK):
        raise PackageError("The Unix Rust bridge binary must be executable")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.parent.resolve()
    with tempfile.TemporaryDirectory(prefix="majik-oxt-") as temporary:
        stage = Path(temporary) / "package"
        shutil.copytree(str(source_root), str(stage))
        bridge_destination = stage / "bridge" / "bin" / target / binary_name
        bridge_destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(binary_source), str(bridge_destination))
        if platform_name != "windows":
            bridge_destination.chmod(0o755)

        bridge_relative_path = "bridge/bin/{}/{}".format(target, binary_name)
        _register_executable_manifest_entry(stage, bridge_relative_path)
        _stage_project_license(source_root, stage)
        _stage_optional_logo_asset(source_root, stage)

        # Validate the staged tree again, including the exact platform-specific executable.
        _validate_source_tree(stage)
        _manifest_entries(stage)
        relative_files = sorted(
            path.relative_to(stage).as_posix()
            for path in stage.rglob("*")
            if path.is_file()
        )
        package_name = "majik-signature-libreoffice-{}-{}.oxt".format(version, target)
        if output.suffix.lower() != ".oxt":
            output.mkdir(parents=True, exist_ok=True)
            output = output / package_name
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
        timestamp = _zip_timestamp()

        with zipfile.ZipFile(str(output), "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            ordered = ["META-INF/manifest.xml"] + [
                item for item in relative_files if item != "META-INF/manifest.xml"
            ]
            for relative in ordered:
                source = stage / relative
                data = source.read_bytes()
                info = zipfile.ZipInfo(relative, date_time=timestamp)
                info.compress_type = zipfile.ZIP_DEFLATED
                mode = stat.S_IMODE(source.stat().st_mode)
                if relative == "bridge/bin/{}/{}".format(target, binary_name) and platform_name != "windows":
                    mode = 0o755
                else:
                    mode = mode or 0o644
                info.external_attr = (stat.S_IFREG | mode) << 16
                archive.writestr(info, data)

    validate_package(output, target)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    digest_path = output.with_suffix(output.suffix + ".sha256")
    digest_path.write_text("{}  {}\n".format(digest, output.name), encoding="ascii")
    return output, digest_path, digest


def validate_package(package_path, target):
    """Validate archive safety, metadata, manifest references, and its bridge payload."""
    if target not in SUPPORTED_TARGETS:
        raise PackageError("Unsupported OXT target: {}".format(target))
    binary_name, platform_name = SUPPORTED_TARGETS[target]
    expected_binary = "bridge/bin/{}/{}".format(target, binary_name)
    try:
        with zipfile.ZipFile(str(package_path), "r") as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise PackageError("OXT contains duplicate archive entries")
            for name in names:
                _safe_relative(name)
            if "META-INF/manifest.xml" not in names:
                raise PackageError("OXT is missing META-INF/manifest.xml")
            if PROJECT_LICENSE_RELATIVE_PATH not in names:
                raise PackageError("OXT is missing the project LICENSE file")
            manifest_root = ET.fromstring(archive.read("META-INF/manifest.xml"))
            manifest_entries = {}
            for entry in manifest_root.findall(MANIFEST_NS + "file-entry"):
                path = entry.get(MANIFEST_NS + "full-path")
                media_type = entry.get(MANIFEST_NS + "media-type")
                if path and path != "/" and _safe_relative(path) not in names:
                    raise PackageError("OXT manifest references absent archive member: {}".format(path))
                if path:
                    if path in manifest_entries:
                        raise PackageError("OXT manifest contains duplicate file entries: {}".format(path))
                    manifest_entries[path] = media_type
            if manifest_entries.get(PROJECT_LICENSE_RELATIVE_PATH) != PROJECT_LICENSE_MEDIA_TYPE:
                raise PackageError("OXT manifest must register LICENSE as text/plain")
            try:
                license_text = archive.read(PROJECT_LICENSE_RELATIVE_PATH).decode("utf-8")
            except UnicodeDecodeError as error:
                raise PackageError("OXT LICENSE is not UTF-8 text: {}".format(error))
            if not license_text.strip():
                raise PackageError("OXT LICENSE must not be empty")
            if manifest_entries.get(expected_binary) != EXECUTABLE_MEDIA_TYPE:
                raise PackageError(
                    "OXT manifest must register the Rust bridge as {}".format(EXECUTABLE_MEDIA_TYPE)
                )
            if expected_binary not in names:
                raise PackageError("OXT does not contain its target-native Rust bridge binary")
            if LOGO_RELATIVE_PATH in names:
                if manifest_entries.get(LOGO_RELATIVE_PATH) != LOGO_MEDIA_TYPE:
                    raise PackageError("OXT logo must be registered as image/png")
                with archive.open(LOGO_RELATIVE_PATH, "r") as logo:
                    if logo.read(len(PNG_SIGNATURE)) != PNG_SIGNATURE:
                        raise PackageError("OXT assets/icon.png is not a valid PNG payload")
            # Inspect the archive member directly. Reopening a NamedTemporaryFile
            # by path is not portable on Windows while its handle remains open.
            with archive.open(expected_binary, "r") as executable:
                _validate_bridge_binary_header(executable.read(4096), target)
            descriptor = ET.fromstring(archive.read("description.xml"))
            for description_path, _language in _localized_description_sources(descriptor):
                if description_path not in names:
                    raise PackageError(
                        "OXT description references a missing localized description: {}".format(
                            description_path
                        )
                    )
                if manifest_entries.get(description_path) != DESCRIPTION_TEXT_MEDIA_TYPE:
                    raise PackageError(
                        "OXT localized description must be registered as text/plain: {}".format(
                            description_path
                        )
                    )
                try:
                    description_text = archive.read(description_path).decode("utf-8")
                except UnicodeDecodeError as error:
                    raise PackageError(
                        "OXT localized description is not UTF-8 text: {}".format(error)
                    )
                if not description_text.strip():
                    raise PackageError("OXT localized description must not be empty")
            identifier = descriptor.find(DESCRIPTION_NS + "identifier")
            if identifier is None or identifier.get("value") != EXTENSION_ID:
                raise PackageError("OXT extension identifier is invalid")

            icon = descriptor.find(DESCRIPTION_NS + "icon")
            if icon is not None:
                default_icon = icon.find(DESCRIPTION_NS + "default")
                icon_href = default_icon.get("{http://www.w3.org/1999/xlink}href") if default_icon is not None else None
                if not icon_href:
                    raise PackageError("OXT icon metadata must declare a default icon path")
                icon_path = _safe_relative(icon_href)
                if icon_path not in names:
                    raise PackageError("OXT description references a missing extension icon: {}".format(icon_path))
                if manifest_entries.get(icon_path) not in ("image/png", "image/jpeg"):
                    raise PackageError("OXT extension icon must be registered as image/png or image/jpeg")
                if manifest_entries.get(icon_path) == "image/png":
                    with archive.open(icon_path, "r") as icon_file:
                        if icon_file.read(len(PNG_SIGNATURE)) != PNG_SIGNATURE:
                            raise PackageError("OXT extension icon is not a valid PNG payload")

            if platform_name != "windows":
                info = archive.getinfo(expected_binary)
                mode = (info.external_attr >> 16) & 0o777
                if mode & 0o111 == 0:
                    raise PackageError("OXT did not preserve executable permissions for the Rust bridge")
            if archive.testzip() is not None:
                raise PackageError("OXT archive CRC verification failed")
    except zipfile.BadZipFile as error:
        raise PackageError("OXT is not a valid ZIP archive: {}".format(error))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extension-root", required=True, help="Directory containing description.xml")
    parser.add_argument("--bridge-binary", required=True, help="Cargo release binary for this target")
    parser.add_argument("--target", required=True, choices=sorted(SUPPORTED_TARGETS))
    parser.add_argument("--output", required=True, help="Output .oxt filename or output directory")
    args = parser.parse_args()
    try:
        output, checksum, digest = build_package(
            args.extension_root, args.bridge_binary, args.target, args.output
        )
    except PackageError as error:
        parser.error(str(error))
    print("Built: {}".format(output))
    print("SHA-256: {}".format(digest))
    print("Checksum: {}".format(checksum))


if __name__ == "__main__":
    main()

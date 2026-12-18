#!/usr/bin/env python3
"""Generate a target-aware SPDX 2.3 SBOM from the locked Rust dependency graph."""

import argparse
from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET


DESCRIPTION_NS = "{http://openoffice.org/extensions/description/2006}"
RUST_TARGETS = {
    "windows-x86_64": "x86_64-pc-windows-msvc",
    "linux-x86_64": "x86_64-unknown-linux-gnu",
    "macos-aarch64": "aarch64-apple-darwin",
}


def run_metadata(target):
    command = [
        "cargo", "metadata", "--manifest-path", "bridge/Cargo.toml",
        "--format-version", "1", "--filter-platform", target, "--locked",
    ]
    completed = subprocess.run(command, check=True, capture_output=True, text=True)
    return json.loads(completed.stdout)


def reachable_package_ids(metadata):
    resolution = metadata.get("resolve")
    if not resolution or not resolution.get("root"):
        raise RuntimeError("Cargo metadata did not return a resolved root package")

    nodes = {node["id"]: node for node in resolution.get("nodes", [])}
    root_id = resolution["root"]
    if root_id not in nodes:
        raise RuntimeError("Cargo metadata is missing its root dependency node")

    seen = set()
    queue = deque([root_id])
    while queue:
        package_id = queue.popleft()
        if package_id in seen:
            continue
        seen.add(package_id)
        node = nodes.get(package_id)
        if node is None:
            raise RuntimeError("Cargo metadata references an unresolved package: {}".format(package_id))
        for dependency in node.get("deps", []):
            dependency_id = dependency.get("pkg")
            if dependency_id:
                queue.append(dependency_id)
    return seen, nodes, root_id


def safe_spdx_id(name, version, source):
    digest = hashlib.sha256(
        "{}\0{}\0{}".format(name, version, source or "").encode("utf-8")
    ).hexdigest()[:16]
    slug = re.sub(r"[^A-Za-z0-9.-]+", "-", name).strip("-") or "Package"
    return "SPDXRef-Package-{}-{}".format(slug[:48], digest)


def package_download_location(package):
    source = package.get("source")
    if not source:
        return "NOASSERTION"
    if source.startswith("registry+"):
        return "https://crates.io/crates/{}/{}".format(package["name"], package["version"])
    if source.startswith("git+"):
        return source[4:].split("#", 1)[0]
    return "NOASSERTION"


def descriptor_version():
    root = ET.parse("extension/description.xml").getroot()
    version = root.find(DESCRIPTION_NS + "version")
    if version is None or not version.get("value"):
        raise RuntimeError("extension/description.xml must declare a version")
    return version.get("value")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--targets",
        nargs="+",
        choices=sorted(RUST_TARGETS.values()),
        default=[RUST_TARGETS["windows-x86_64"], RUST_TARGETS["linux-x86_64"]],
    )
    parser.add_argument("--output-directory", default="dist")
    args = parser.parse_args()

    version = descriptor_version()
    output_root = Path(args.output_directory)
    output_directory = output_root if output_root.name == version else output_root / version
    output_directory.mkdir(parents=True, exist_ok=True)
    commit = os.environ.get("GITHUB_SHA")
    if not commit:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()

    package_metadata = {}
    package_targets = {}
    dependency_nodes = {}
    root_ids = set()

    for target in args.targets:
        metadata = run_metadata(target)
        reachable, nodes, root_id = reachable_package_ids(metadata)
        root_ids.add(root_id)
        packages_by_id = {package["id"]: package for package in metadata["packages"]}
        for package_id in reachable:
            package = packages_by_id.get(package_id)
            if package is None:
                raise RuntimeError("Cargo metadata has no package record for {}".format(package_id))
            package_metadata[package_id] = package
            package_targets.setdefault(package_id, set()).add(target)
            dependency_nodes[package_id] = nodes[package_id]

    package_spdx_ids = {
        package_id: safe_spdx_id(package["name"], package["version"], package.get("source"))
        for package_id, package in package_metadata.items()
    }

    spdx_packages = []
    for package_id, package in sorted(
        package_metadata.items(),
        key=lambda item: (item[1]["name"].casefold(), item[1]["version"], item[0]),
    ):
        is_root = package_id in root_ids
        item = {
            "name": package["name"],
            "SPDXID": package_spdx_ids[package_id],
            "versionInfo": package["version"],
            "downloadLocation": package_download_location(package),
            "filesAnalyzed": False,
            "licenseConcluded": "NOASSERTION",
            "licenseDeclared": package.get("license") or "NOASSERTION",
            "copyrightText": "NOASSERTION",
            "primaryPackagePurpose": "APPLICATION" if is_root else "LIBRARY",
            "packageComment": "Included for target(s): {}".format(
                ", ".join(sorted(package_targets[package_id]))
            ),
            "externalRefs": [{
                "referenceCategory": "PACKAGE-MANAGER",
                "referenceType": "purl",
                "referenceLocator": "pkg:cargo/{}@{}".format(
                    package["name"].replace("_", "-"), package["version"]
                ),
            }],
        }
        checksum = package.get("checksum")
        if checksum and re.fullmatch(r"[0-9a-fA-F]{64}", checksum):
            item["checksums"] = [{"algorithm": "SHA256", "checksumValue": checksum}]
        spdx_packages.append(item)

    relationships = []
    for root_id in sorted(root_ids):
        relationships.append({
            "spdxElementId": "SPDXRef-DOCUMENT",
            "relationshipType": "DESCRIBES",
            "relatedSpdxElement": package_spdx_ids[root_id],
        })

    relationship_keys = set()
    for package_id, node in dependency_nodes.items():
        for dependency in node.get("deps", []):
            dependency_id = dependency.get("pkg")
            if dependency_id not in package_spdx_ids:
                continue
            key = (package_id, dependency_id)
            if key in relationship_keys:
                continue
            relationship_keys.add(key)
            relationships.append({
                "spdxElementId": package_spdx_ids[package_id],
                "relationshipType": "DEPENDS_ON",
                "relatedSpdxElement": package_spdx_ids[dependency_id],
            })

    source_epoch = os.environ.get("SOURCE_DATE_EPOCH")
    created = (
        datetime.fromtimestamp(int(source_epoch), timezone.utc)
        if source_epoch else datetime.now(timezone.utc)
    )
    created_text = created.isoformat(timespec="seconds").replace("+00:00", "Z")
    namespace_suffix = hashlib.sha256(
        "{}:{}:{}".format(version, commit, ",".join(sorted(args.targets))).encode("utf-8")
    ).hexdigest()

    project_package_id = "SPDXRef-Package-Majik-Signature-LibreOffice-{}".format(
        hashlib.sha256(("{}:{}".format(version, commit)).encode("utf-8")).hexdigest()[:12]
    )
    spdx_packages.append({
        "name": "Majik Signature for LibreOffice",
        "SPDXID": project_package_id,
        "versionInfo": version,
        "downloadLocation": "NOASSERTION",
        "filesAnalyzed": False,
        "licenseConcluded": "NOASSERTION",
        "licenseDeclared": "Apache-2.0",
        "copyrightText": "NOASSERTION",
        "primaryPackagePurpose": "APPLICATION",
        "packageComment": "Source commit: {}. Native bridge targets: {}.".format(
            commit, ", ".join(sorted(args.targets))
        ),
    })
    relationships.append({
        "spdxElementId": "SPDXRef-DOCUMENT",
        "relationshipType": "DESCRIBES",
        "relatedSpdxElement": project_package_id,
    })
    for root_id in sorted(root_ids):
        relationships.append({
            "spdxElementId": project_package_id,
            "relationshipType": "DEPENDS_ON",
            "relatedSpdxElement": package_spdx_ids[root_id],
        })

    sbom = {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": "Majik Signature for LibreOffice {} SBOM".format(version),
        "documentNamespace": "https://spdx.org/spdxdocs/majik-signature-libreoffice-{}".format(
            namespace_suffix
        ),
        "creationInfo": {
            "creators": [
                "Organization: Majikah Solutions",
                "Tool: cargo-metadata-sbom/1.0",
            ],
            "created": created_text,
        },
        "packages": spdx_packages,
        "relationships": relationships,
    }

    sbom_path = output_directory / "SBOM.spdx.json"
    report_path = output_directory / "SBOM_REPORT.md"
    sbom_path.write_text(json.dumps(sbom, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    report_lines = [
        "# Software Bill of Materials",
        "",
        "- Product: Majik Signature for LibreOffice",
        "- Extension version: {}".format(version),
        "- Source commit: {}".format(commit),
        "- Rust targets: {}".format(", ".join(sorted(args.targets))),
        "- SPDX format: 2.3",
        "- Rust package count: {}".format(len(package_metadata)),
        "",
        "| Component | Version | Declared license | Target(s) |",
        "|---|---:|---|---|",
    ]
    for package_id, package in sorted(
        package_metadata.items(),
        key=lambda item: (item[1]["name"].casefold(), item[1]["version"]),
    ):
        report_lines.append(
            "| {} | {} | {} | {} |".format(
                package["name"],
                package["version"],
                package.get("license") or "NOASSERTION",
                ", ".join(sorted(package_targets[package_id])),
            )
        )
    report_lines.extend([
        "",
        "A NOASSERTION license value means Cargo metadata did not declare a license expression; it is not a claim that the component is unlicensed.",
        "This inventory is generated from the locked Cargo dependency graph. It does not replace a human redistribution-license and NOTICE review.",
        "",
    ])
    report_path.write_text("\n".join(report_lines), encoding="utf-8")

    print("Generated: {}".format(sbom_path))
    print("Generated: {}".format(report_path))
    print("Rust packages: {}".format(len(package_metadata)))


if __name__ == "__main__":
    main()

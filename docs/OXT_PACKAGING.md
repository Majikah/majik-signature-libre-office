# OXT Build and Installation

## Package layout

The package builder assembles the extension source tree at the OXT archive root and adds exactly one platform-matched Rust bridge executable:

```text
META-INF/manifest.xml
description.xml
LICENSE
Addons.xcu
ProtocolHandler.xcu
python/majik_signature/
bridge/bin/<os>-<arch>/majik-signature-office-bridge[.exe]
```

The standard-library packager checks the extension identifier, required manifest registrations, every manifest target, symlinks and Python caches, archive member paths, duplicate entries, native executable format/architecture, checksums, and Unix executable permissions. It copies the repository-level Apache-2.0 LICENSE into the OXT and registers it as text/plain. It writes the manifest and uses a fixed ZIP timestamp sourced from SOURCE_DATE_EPOCH.

The Python UNO component inserts the package's `python/` directory into `sys.path` before importing `majik_signature`. Keep the package modules together under `python/majik_signature/`.

## Packager targets versus validated build targets

The packager recognizes these target identifiers:

| OXT target identifier | Rust executable target |
| --- | --- |
| linux-x86_64 | x86_64-unknown-linux-gnu |
| windows-x86_64 | x86_64-pc-windows-msvc |
| macos-aarch64 | aarch64-apple-darwin |

Recognition by the package builder means it can validate and assemble an OXT when the correct bridge binary is supplied. It does **not** mean that each artifact is currently built by CI or has been installed and interactively validated.

The repository has a Windows x86-64 local build script: scripts/build-windows.ps1. The release-preparation workflow .github/workflows/build-windows-oxt.yml builds and validates a Windows OXT when manually dispatched or when a v* tag is pushed, then uploads the OXT and SHA-256 sidecar as a GitHub Actions artifact. It does not create a GitHub Release. Linux x86-64 and macOS arm64 OXT builds are not part of the initial release workflow.

## Build the Windows package locally

Windows x86-64 developers can build the native OXT with `scripts/build-windows.ps1`.

The script:

1. Checks that it is running on Windows.
2. selects/installs the stable Rust components and MSVC target;
3. uses the committed `bridge/Cargo.lock` and locked Cargo commands;
4. runs Rust formatting, tests, Clippy, and a release build;
5. compiles Python sources and runs `tests/python`;
6. validates extension XML;
7. builds and validates the Windows OXT; and
8. writes a SHA-256 sidecar.

Read [Building on Windows](./BUILDING_ON_WINDOWS.md) for prerequisites and step-by-step instructions. The MSVC target requires Visual Studio C++ build tools and a Windows SDK.

## Reproducibility

`bridge/Cargo.lock` is committed. Application builds should use `--locked` and must not silently regenerate the dependency graph.

The OXT packager supports `SOURCE_DATE_EPOCH` to set a stable archive timestamp and emits a SHA-256 checksum sidecar for each generated package. A reproducible release still requires a clean-checkout build, reviewed dependency graph, matching target toolchain, and recorded package checksums/provenance.

Example package names use the extension version and target:

```text
majik-signature-libreoffice-<version>-linux-x86_64.oxt
majik-signature-libreoffice-<version>-windows-x86_64.oxt
majik-signature-libreoffice-<version>-macos-aarch64.oxt
```

## Automated validation today

The active workflows are:

- .github/workflows/bridge-ci.yml: Rust formatting, unit tests, Clippy, and release binary compilation on Ubuntu and Windows.
- .github/workflows/python-shell-ci.yml: Python source compilation, unit tests under tests/python, and extension XML parsing on Ubuntu and Windows.
- .github/workflows/build-windows-oxt.yml: Windows x86-64 package build and archive validation on manual dispatch or v* tag push. The resulting OXT and checksum are uploaded as an Actions artifact; no GitHub Release is created automatically.

The Python workflow compiles the files under tests/integration/ but does not run them. There is no Linux/macOS OXT build or installed-LibreOffice CI job in the current workflow set. The package builder itself has unit tests under `tests/python/test_package_oxt.py`.

Two installed-LibreOffice scripts are present:

- `tests/integration/test_extension_dispatch.py` checks extension registration and UI-thread dispatch using a running UNO session.
- `tests/integration/test_writer_signing.py` exercises the installed OXT, document adapter, and local bridge in a headless Writer session with disposable test data.

These scripts are not considered passing CI evidence until a workflow installs the OXT, starts LibreOffice, runs them, and records their result.

## Manual release gates

- [ ] Build OXT artifacts from clean checkouts for every target claimed in release metadata.
- [ ] Install/update/disable/enable/uninstall the package using Extension Manager or `unopkg` on clean profiles.
- [ ] Exercise Home, account manager, trusted contacts, signing, sealing, and verification in interactive LibreOffice.
- [ ] Record exact LibreOffice version, OS/architecture, package version, and checksum for every tested environment.
- [ ] Manually test Writer and Calc, then Impress and Draw before claiming those modules as release-validated.
- [ ] Validate high-DPI, taskbar-aware dialog sizing, file pickers, keyboard accessibility, and tooltips.
- [ ] Verify helper executable permissions, manifest media type, and target architecture.
- [ ] Review third-party redistribution requirements and publish notices.
- [ ] Add Linux/macOS OXT build jobs only when those platforms are included in a future release.
- [ ] Add installed-LibreOffice integration jobs and run them before claiming CI integration evidence.

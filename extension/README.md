# LibreOffice Extension Source

This directory contains the runnable UNO extension source, not a placeholder.

## Contents

- `Addons.xcu` — Majik Signature menu registration.
- `ProtocolHandler.xcu` — custom command URL registration.
- `META-INF/manifest.xml` — configuration, Python component, and executable registrations.
- `description.xml` and `description/desc_en.txt` — extension metadata and user-facing description.
- `python/majik_signature/` — UNO protocol handler, native panels, document adapter, local bridge client, and UI helpers.

The package builder places these files at the root of the OXT archive, copies the repository-level Apache-2.0 LICENSE into the package, and injects exactly one target-matched Rust bridge executable under bridge/bin/<os>-<arch>/.

## Build and validation

For Windows x86-64, use [scripts/build-windows.ps1](../scripts/build-windows.ps1). For other targets, compile the Rust bridge for the target first and pass the matching binary to [scripts/package_oxt.py](../scripts/package_oxt.py).

See [OXT packaging](../docs/OXT_PACKAGING.md), [UNO shell](../docs/UNO_SHELL.md), and [Building on Windows](../docs/BUILDING_ON_WINDOWS.md).

The CI runs Rust and Python/UNO unit checks on Windows and Ubuntu. The release-preparation workflow can build a Windows x86-64 OXT on demand or from a v* tag; it does not create a GitHub Release. Linux/macOS OXT builds and installed-LibreOffice integration jobs are not part of the current automated workflow set. The project owner has confirmed that the installed extension signs and verifies Writer and Calc documents; Impress and Draw still require interactive validation.

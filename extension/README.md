# LibreOffice Extension Source

This directory contains the runnable UNO extension source, not a placeholder.

## Contents

- `Addons.xcu` — Majik Signature menu registration.
- `ProtocolHandler.xcu` — custom command URL registration.
- `META-INF/manifest.xml` — configuration, Python component, and executable registrations.
- `description.xml` and `description/desc_en.txt` — extension metadata and user-facing description.
- `python/majik_signature/` — UNO protocol handler, native panels, document adapter, local bridge client, and UI helpers.

The package builder places these files at the root of the OXT archive and injects exactly one target-matched Rust bridge executable under `bridge/bin/<os>-<arch>/`.

## Build and validation

For Windows x86-64, use [scripts/build-windows.ps1](../scripts/build-windows.ps1). For other targets, compile the Rust bridge for the target first and pass the matching binary to [scripts/package_oxt.py](../scripts/package_oxt.py).

See [OXT packaging](../docs/OXT_PACKAGING.md), [UNO shell](../docs/UNO_SHELL.md), and [Building on Windows](../docs/BUILDING_ON_WINDOWS.md).

The current CI runs Rust and Python/UNO unit checks on Windows and Ubuntu. It does not currently build the full OXT target matrix or execute the installed-LibreOffice integration scripts. The project owner has confirmed that the installed extension signs and verifies Writer and Calc documents; Impress and Draw still require interactive validation.

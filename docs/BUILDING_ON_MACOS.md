# Build the macOS Apple Silicon Bridge

This script is prepared for Apple Silicon Macs (arm64). Intel macOS is not currently a supported build target and macOS is not yet part of the automatic release workflow.

## Prerequisites

Install:

- PowerShell 7 (pwsh).
- Rust through rustup.
- Python 3.11 or newer (python3).
- Xcode Command Line Tools (xcode-select --install).
- Git and network access to the configured Cargo registry.

## Build

From the repository root:

~~~bash
npm install
npm run build:macos
~~~

Or:

~~~bash
pwsh -NoProfile -File scripts/build-macos.ps1
~~~

The script verifies a native Apple Silicon host, uses bridge/Cargo.lock with Cargo's --locked mode, runs Rust formatting/tests/Clippy, builds for aarch64-apple-darwin, runs the Python unit suite and XML validation, then writes:

~~~text
bin/macos-aarch64/majik-signature-office-bridge
~~~

When that executable is present, npm run build:final-oxt automatically includes it and adds the Mac platform identifier to the universal OXT metadata. Until then, the Windows/Linux universal package remains unchanged.

Build and validate the native bridge on a real Apple Silicon Mac, then test the final universal OXT with an installed LibreOffice build before announcing Mac support.

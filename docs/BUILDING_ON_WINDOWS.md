# Build the Windows x64 Bridge

This script builds only the Windows x64 Rust bridge. It does not create a platform-only OXT. The bridge is staged under bin/ and is later combined with the Linux bridge by the universal OXT packager.

## Prerequisites

Use a 64-bit Windows 10 or Windows 11 host. Install:

- PowerShell 7 (pwsh).
- Rust using rustup.
- Python 3.11 or newer; make sure python is on PATH.
- Visual Studio 2022 Build Tools or Visual Studio 2022 with Desktop development with C++, x64 MSVC build tools, and a Windows SDK.
- Git and network access to the configured Cargo registry.

Open Developer PowerShell for VS 2022 if the MSVC linker is not already available.

## Build

From the repository root:

~~~powershell
npm install
npm run build:windows
~~~

Or run PowerShell directly:

~~~powershell
pwsh -NoProfile -File scripts/build-windows.ps1
~~~

The script verifies the host is Windows x64, uses bridge/Cargo.lock with Cargo's --locked mode, runs Rust formatting/tests/Clippy, builds for x86_64-pc-windows-msvc, runs Python compilation/unit tests and XML validation, then writes:

~~~text
bin/windows-x86_64/majik-signature-office-bridge.exe
~~~

The bin/ directory is Git-ignored. Copy the windows-x86_64 folder to the release machine's bin/ directory if you built it in a separate checkout.

## Build the universal OXT

Once the Windows and Linux bridge directories are both present, run:

~~~powershell
npm run build:final-oxt
~~~

See Building the final universal OXT for the exact input layout, validation checks, and output files.

A successful bridge build does not replace an installed LibreOffice test. Install the exact final universal OXT in a clean Windows profile and exercise signing, sealing, verification, Extension Manager update, disable/enable, and uninstall.

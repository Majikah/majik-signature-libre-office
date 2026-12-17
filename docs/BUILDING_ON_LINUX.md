# Build the Linux x64 Bridge

Use a native x86-64 Linux machine with PowerShell 7, Rust stable, Python 3.11+, and a C toolchain.

## Prerequisites

Install:

- PowerShell 7 (pwsh).
- Rust through rustup.
- Python 3.11 or newer (python3).
- A C compiler and linker. On Debian/Ubuntu, install build-essential.
- Git and network access to the configured Cargo registry.

## Build

From the repository root:

~~~bash
npm install
npm run build:linux
~~~

Or run the PowerShell script directly:

~~~bash
pwsh -NoProfile -File scripts/build-linux.ps1
~~~

The script verifies it is running on Linux x64, uses bridge/Cargo.lock with Cargo's --locked mode, runs Rust formatting/tests/Clippy, builds for x86_64-unknown-linux-gnu, runs the Python unit suite and XML validation, then writes:

~~~text
bin/linux-x86_64/majik-signature-office-bridge
~~~

The file is marked executable. The bin/ directory is Git-ignored. Copy the complete linux-x86_64 folder into the release checkout's bin/ directory if packaging is performed on another host.

The script builds the native bridge only. Combine it with the Windows x64 binary using npm run build:final-oxt to generate one universal OXT. Test the exact universal package in a clean Linux LibreOffice profile before claiming Linux compatibility.

# Build and validation scripts

## Windows local OXT build

Run the native Windows x86-64 build from the repository root:

~~~powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\scripts\build-windows.ps1
~~~

The script starts by deleting the selected output directory (default `dist`) and clearing repository-local Python caches. It then builds the Rust bridge for x86_64-pc-windows-msvc, runs Rust formatting/tests/Clippy, compiles Python sources without writing bytecode into the extension tree, runs Python unit tests, validates the extension XML, and packages/validates the Windows OXT with a SHA-256 sidecar. The Rust `bridge/target` and Cargo dependency caches are preserved for incremental builds.

See [Building on Windows](../docs/BUILDING_ON_WINDOWS.md) for prerequisites, Visual Studio C++/Windows SDK setup, step-by-step instructions, output verification, installation, and troubleshooting.

## Package builder

package_oxt.py assembles the extension source tree with exactly one target-native Rust executable and validates the resulting archive. It supports the targets documented in [OXT packaging](../docs/OXT_PACKAGING.md).

## Script requirements

Scripts must fail closed on missing build inputs and must never package local secrets, user documents, caches, or arbitrary local binaries.

## Current automation boundary

The Windows build script builds a Windows x86-64 bridge and packages a Windows OXT using the committed `bridge/Cargo.lock`. The package builder can also assemble Linux x86-64 and macOS arm64 OXTs when supplied with the matching prebuilt bridge binary.

The GitHub Actions workflows run Rust bridge checks and Python/UNO shell checks on Windows and Ubuntu. The release-preparation workflow builds a Windows x86-64 OXT when manually dispatched or triggered by a v* tag and uploads the package plus SHA-256 sidecar as an Actions artifact. It does not publish a GitHub Release. Linux/macOS OXT builds and installed-LibreOffice integration jobs are not included. The installed-LibreOffice scripts under tests/integration/ are present but are not run by the current workflows.

See [Project checklist](../CHECKLIST.md) for the remaining OXT automation, installed integration, and release gates.

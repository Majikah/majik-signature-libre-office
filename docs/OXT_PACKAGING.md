# OXT Build and Installation

## Package layout

The package builder assembles the extension source tree at the OXT archive root and adds exactly one platform-native Rust bridge executable:

    META-INF/manifest.xml
    description.xml
    Addons.xcu
    ProtocolHandler.xcu
    python/majik_signature/component.py
    python/majik_signature/ui.py
    python/majik_signature/account_ui.py
    python/majik_signature/bridge_client.py
    bridge/bin/<os>-<arch>/majik-signature-office-bridge[.exe]

The package builder checks the extension identifier, required manifest registrations, every manifest target, absence of symlinks and Python caches, archive member paths, duplicate entries, checksums, and Unix executable permissions. It writes the manifest first and uses a fixed ZIP timestamp sourced from SOURCE_DATE_EPOCH.

The Python UNO component inserts the python/ directory into sys.path before importing the majik_signature package. Keep the package files next to the component under python/majik_signature/; do not flatten or rename this directory.

## Supported build targets in this phase

| OXT target | GitHub runner | Rust executable target |
| --- | --- | --- |
| linux-x86_64 | ubuntu-24.04 | x86_64-unknown-linux-gnu |
| windows-x86_64 | windows-latest | x86_64-pc-windows-msvc |
| macos-aarch64 | macos-26 | aarch64-apple-darwin |

The matching Rust helper is copied to the path used by bridge_client.resolve_bridge_command. The package does not include helpers for other platforms or architectures, and the Python resolver fails clearly rather than searching PATH.

GitHub's currently documented hosted runner labels identify macos-26 as Apple Silicon/arm64, which matches the Rust target used here. Runner labels and architectures should be revalidated when the matrix is updated. See the GitHub-hosted runner reference: https://docs.github.com/en/actions/reference/runners/github-hosted-runners.

## Build the Windows package locally

Windows x86-64 developers can build the native OXT on their own machine with scripts/build-windows.ps1. The script installs/selects the stable Rust components and MSVC target, reuses an existing bridge/Cargo.lock or generates one when absent, runs the Rust and Python checks, validates the extension XML, and invokes the same OXT packager used by CI.

Read [Building on Windows](./BUILDING_ON_WINDOWS.md) for the full prerequisites and step-by-step instructions. In particular, the MSVC Rust target requires Visual Studio C++ build tools and a Windows SDK; use Developer PowerShell for Visual Studio when possible.

The output is a Windows-specific OXT containing the x86_64-pc-windows-msvc bridge. It is not a cross-platform package and must not be installed on Linux or macOS.

## Reproducibility

The workflow resolves the bridge dependency graph once, uploads the resulting bridge/Cargo.lock, and downloads that same lockfile into each target build. All platform builds use --locked, so the three artifacts in one workflow run share one dependency resolution.

At present the lockfile is a short-lived CI artifact and is not committed. Before a tagged release, commit the reviewed Cargo.lock to the repository and require cargo build --locked without generating or updating it. The OXT archive timestamp is fixed through SOURCE_DATE_EPOCH; SHA-256 sidecars are emitted per package.

The final package name includes the extension version and target, for example:

    majik-signature-libreoffice-0.1.0-linux-x86_64.oxt
    majik-signature-libreoffice-0.1.0-windows-x86_64.oxt
    majik-signature-libreoffice-0.1.0-macos-aarch64.oxt

## Automated validation

The three-platform OXT matrix runs only on pushes to `main` (normally the result of merging a pull request). It does not run for pull-request events, other branches, or manual dispatches. Pull requests still receive the separate Rust bridge CI and UNO shell checks, avoiding duplicate native OXT builds on every proposed change.

Every target build runs Rust formatting, tests, Clippy, release compilation, Python syntax compilation, OXT construction, and archive validation.

The Linux x86-64 job also installs LibreOffice Writer and the Python UNO runtime, then:

1. Installs the OXT into a fresh user profile using unopkg.
2. Confirms the extension is listed under its reverse-DNS identifier.
3. Starts a headless LibreOffice instance with a local UNO socket.
4. Opens a temporary Writer document and asks its frame to resolve the org.majikah.majiksignature:Home dispatch URL.
5. Removes the extension during cleanup.

unopkg is LibreOffice's extension deployment tool and supports add/list/remove operations. The smoke test validates package installation and UNO protocol-handler registration, but does not click through modal dialogs or validate the bridge executable from inside the UI. See the LibreOffice SDK tools reference: https://api.libreoffice.org/docs/tools.html.

## Remaining manual release gates

- Test first-run and update installation in GUI LibreOffice on Windows and macOS.
- Verify the menu appears after restarting LibreOffice and opens the real dashboard.
- Exercise Create Key, phrase restoration, supported imports, account selection, unlock, and lock from the installed package.
- Verify the native bridge launches and that closing LibreOffice locks the bridge session.
- Record tested LibreOffice versions and architectures before declaring support.
- Review redistribution requirements for each Rust dependency and include required notices.
- Commit Cargo.lock and verify the package build can run from a clean checkout with no lockfile generation step.

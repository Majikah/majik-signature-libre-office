# Universal OXT Build and Installation

## One package for multiple operating systems

The release artifact is one .oxt archive containing the shared LibreOffice extension and one native Rust bridge executable for every platform actually included in that package.

~~~text
majik-signature-libreoffice-<version>-universal.oxt
├── META-INF/manifest.xml
├── description.xml
├── LICENSE
├── CHANGELOG.md
├── Addons.xcu
├── ProtocolHandler.xcu
├── python/majik_signature/
└── bridge/bin/
    ├── windows-x86_64/majik-signature-office-bridge.exe
    ├── linux-x86_64/majik-signature-office-bridge
    └── macos-aarch64/majik-signature-office-bridge   (optional)
~~~

The Python bridge client detects the operating system and CPU architecture and launches only the matching in-package executable. The packager writes the corresponding platform declarations into description.xml; a platform is not advertised unless its bridge binary is present and validated.

The first universal build requires Windows x64 and Linux x64. macOS Apple Silicon is recognized and is included automatically when bin/macos-aarch64/majik-signature-office-bridge is present. Intel macOS is not currently a configured target.

An OXT is a ZIP-based extension container. LibreOffice's Extension Manager installs OXT files, while description.xml platform metadata is used to limit installation to supported platform identifiers. That metadata is separate from runtime bridge selection. See the LibreOffice Extension Manager documentation and the extension target platform documentation.

## Native bridge targets

| OXT target folder | Rust target triple | Build script | Host required |
|---|---|---|---|
| windows-x86_64 | x86_64-pc-windows-msvc | scripts/build-windows.ps1 | Windows x64 |
| linux-x86_64 | x86_64-unknown-linux-gnu | scripts/build-linux.ps1 | Linux x64 |
| macos-aarch64 | aarch64-apple-darwin | scripts/build-macos.ps1 | Apple Silicon macOS |

Each build script uses the committed bridge/Cargo.lock and --locked, runs Rust formatting/tests/Clippy, compiles the native bridge in release mode, compiles Python sources, runs the Python unit suite, validates extension XML, and writes the native executable to bin/<target>/.

All scripts use PowerShell 7 (pwsh). The npm aliases wrap these PowerShell scripts:

~~~text
npm run build:windows
npm run build:linux
npm run build:macos
npm run build:current
~~~

build:current detects the host OS and supported CPU architecture, then invokes only the matching native build.

## Build the final universal OXT

After copying the native binaries into the release checkout, the input layout is:

~~~text
bin/
├── windows-x86_64/
│   └── majik-signature-office-bridge.exe
├── linux-x86_64/
│   └── majik-signature-office-bridge
└── macos-aarch64/
    └── majik-signature-office-bridge   (optional)
~~~

Run:

~~~powershell
npm run build:final-oxt
~~~

Or invoke the PowerShell script directly:

~~~powershell
pwsh -NoProfile -File scripts/build-final-oxt.ps1 -BinDirectory bin -OutputDirectory release-staging
~~~

The script detects the packaging host (Windows, Linux, or macOS), then calls the universal packager. The packager independently detects binaries under bin/; it does not assume the host OS is the only platform being packaged.

The packager requires both Windows and Linux binaries, and automatically includes the optional Mac binary when present. Use -RequireMacOS when a future release must require all three targets.

The packager requires a non-empty root CHANGELOG.md with a heading matching the version in extension/description.xml. It embeds CHANGELOG.md in the OXT root and registers it as text/markdown, then copies it beside the OXT in release-staging/<version>/. It validates native executable formats and architecture, package paths, manifest registrations, LICENSE and changelog inclusion, ZIP integrity, and the description.xml platform list. It normalizes Unix bridge executable permissions in the final ZIP, so copied Unix binaries do not have to retain host-filesystem executable metadata when staged on Windows.

Output:

~~~text
release-staging/
└── <version>/
    ├── majik-signature-libreoffice-<version>-universal.oxt
    ├── majik-signature-libreoffice-<version>-universal.oxt.sha256
    └── CHANGELOG.md
~~~

See Building the final universal OXT for details.

## Local key signing and dry run

For local signing, keep a safe/encrypted Majik Key JSON file at _key/__SIGNING_KEY.json. Configure MAJIK_RELEASE_KEY_PATH and MAJIK_RELEASE_KEY_PASSPHRASE in a local Git-ignored .env file. Both _key/ and .env are ignored by Git. Do not use a dangerous/plaintext private-key export.

Run npm run release:sbom -- --targets x86_64-pc-windows-msvc x86_64-unknown-linux-gnu --output-directory release-staging, then npm run release:dry-run. The finalizer signs the OXT, changelog, SBOM, release manifest and checksum list into MAJIK-SIGNATURE.mjksmap. It does not create a tag, push commits, or publish a GitHub Release.

A GitHub-hosted Actions runner cannot read your local ignored key file. For hosted runs, configure MAJIK_RELEASE_KEY_JSON_BASE64 and MAJIK_RELEASE_KEY_PASSPHRASE as protected secrets in the release-signing GitHub Environment.

## Tag-only release workflow

.github/workflows/release.yml runs only when a v* tag is pushed. It builds Windows and Linux bridge binaries on native runners, combines them into the universal OXT, generates an SPDX 2.3 SBOM and report, creates release metadata and SHA-256 checksums, signs the release set with Majik Signature into MAJIK-SIGNATURE.mjksmap, and publishes a GitHub Release.

Normal PR/source CI is separate from the release workflow: Python/UNO shell tests run on Ubuntu and Windows; Rust bridge format/tests/Clippy/release-build checks run on Windows only; and TypeScript release-tooling type-check runs on Ubuntu. The integration scripts are not executed by current CI, and PR CI does not install LibreOffice or build the final universal OXT. The tag/dispatch release workflow is the path that builds Windows and Linux bridges and assembles the OXT.

The publishing job uses the protected GitHub Environment named release-signing. Configure the following environment secrets before creating a release tag:

- MAJIK_RELEASE_KEY_JSON_BASE64 — base64-encoded safe Majik Key JSON. Do not use a dangerous/plaintext private-key export.
- MAJIK_RELEASE_KEY_PASSPHRASE — the passphrase for that signing key.

These are environment secrets, not repository files. Keep the signing key out of the repository, bin/, and build artifacts.

## Reproducibility and release validation

bridge/Cargo.lock is committed. Cargo commands use --locked; the universal OXT builder uses SOURCE_DATE_EPOCH for stable ZIP timestamps. Every final package gets a SHA-256 sidecar.

A successful archive validation proves that the correct platform binaries are present and that the OXT structure is internally consistent. It does not prove interactive behavior on every operating system or LibreOffice version. Record the exact OS build, LibreOffice build, architecture, OXT hash, and installed test results before claiming a platform as supported.

The first automatic release workflow covers Windows x64 and Linux x64 only. macOS remains a future target and is not announced until its native build, packaging, clean-profile installation, and interactive tests have all been completed.

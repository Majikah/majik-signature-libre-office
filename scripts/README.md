# Build and release scripts

All PowerShell build scripts require PowerShell 7 (pwsh). The npm aliases run them through scripts/build.ts, so the same commands work from a supported Windows, Linux, or macOS development host.

## Native bridge builds

Run the matching command on the native operating system:

| Host | Command | Output |
|---|---|---|
| Windows x64 | npm run build:windows | bin/windows-x86_64/majik-signature-office-bridge.exe |
| Linux x64 | npm run build:linux | bin/linux-x86_64/majik-signature-office-bridge |
| Apple Silicon macOS | npm run build:macos | bin/macos-aarch64/majik-signature-office-bridge |

npm run build:current detects the local supported platform and runs its native build. The Mac script is prepared for future use but does not mean the Mac platform is in the automatic release matrix or has been interactively validated.

The shared implementation is build-native.ps1. It verifies the host/target match, requires the committed bridge/Cargo.lock, uses locked Cargo commands, runs Rust format/test/Clippy checks and release compilation, runs Python compilation/tests and XML validation, then copies the native bridge into bin/<target>/.

## Build the final universal OXT

Copy the windows-x86_64 and linux-x86_64 subdirectories into bin/ in one release checkout. Add macos-aarch64 when available.

Run:

~~~powershell
npm run build:final-oxt
~~~

The host OS is detected, but target selection is based on the validated binaries present in bin/. The builder requires Windows and Linux, automatically includes Mac when present, embeds CHANGELOG.md in the OXT, and writes the OXT, sidecar, and changelog into release-staging/<version>/.

See Building the final universal OXT.

## npm tooling

Install once:

~~~bash
npm install
~~~

Available scripts:

- npm run typecheck
- npm run build:windows
- npm run build:linux
- npm run build:macos
- npm run build:current
- npm run build:final-oxt
- npm run test:python (automatically selects python/python3)
- npm run release:sbom
- npm run release:dry-run (local signed dry run; reads _key/__SIGNING_KEY.json by default)
- npm run release:finalize (release workflow; uses protected GitHub Environment secrets)

## Release automation

.github/workflows/release.yml runs only on pushed v* tags. It builds the Windows/Linux native bridge binaries on their respective runners, assembles one universal OXT, generates an SPDX SBOM and report, creates the release manifest and SHA-256 sums, signs the release assets into MAJIK-SIGNATURE.mjksmap, and publishes the GitHub Release.

Regular PR and main branch Rust/Python CI remains active. The workflow also supports workflow_dispatch. Leave Publish a GitHub Release unchecked to build/sign the versioned staging folder and upload an Actions artifact without public publication.

Scripts must fail closed on missing binaries or invalid native executable headers and must never package local secrets, user documents, caches, test fixtures, or arbitrary local binaries.

# Release Readiness — 1.0.0

**Status:** Universal release pipeline prepared; no public GitHub Release or published OXT has been created by this change.

This document separates package build evidence from actual installation and interactive validation. The first release artifact is one universal Windows/Linux OXT, not two separate OXT downloads.

## Proposed first-release scope

| Item | Initial scope |
|---|---|
| Extension version | 1.0.0 |
| Package format | One universal LibreOffice OXT |
| Native platforms in first release | Windows x64 and Linux x64 |
| Rust targets | x86_64-pc-windows-msvc, x86_64-unknown-linux-gnu |
| Future optional target | macOS Apple Silicon (aarch64-apple-darwin) |
| LibreOffice modules with recorded installed sign/verify confirmation | Writer and Calc |
| Other adapter modules | Impress and Draw are implemented but not release-validated |
| Cryptographic profile | Ed25519 with ML-DSA-87 |
| License | Apache-2.0 for this project; bundled dependency license review remains required |

The OXT is a ZIP-based extension container. This project bundles native Rust executables for multiple platforms inside the same OXT. The Python component selects the matching executable at runtime. The package declares only platforms for which it actually contains a validated native bridge. Do not advertise macOS while its binary and installed testing are absent.

## Build and packaging

- [ ] Confirm root CHANGELOG.md is non-empty and has a version heading matching extension/description.xml.
- [ ] Confirm one OXT is written under release-staging/<version>/.
- [ ] Confirm CHANGELOG.md is embedded in the OXT and copied beside it in the staging folder.
- [ ] Generate SBOM.spdx.json and SBOM_REPORT.md in the same versioned folder.
- [ ] Run npm run release:dry-run and inspect release-manifest.json, SHA256SUMS.txt, and MAJIK-SIGNATURE.mjksmap.

###

- [ ] Build the Windows x64 bridge on a native Windows x64 host.
- [ ] Build the Linux x64 bridge on a native Linux x64 host.
- [ ] Place both binaries in bin/<target>/ in the release checkout.
- [ ] Run npm run build:final-oxt and confirm exactly one *-universal.oxt plus its SHA-256 sidecar.
- [ ] Inspect the OXT archive for both native executables, application/vnd.sun.star.executable manifest registrations, correct descriptor platform identifiers, icon, English description, Apache-2.0 LICENSE, and absence of caches, test fixtures, secrets, or user data.
- [ ] Confirm the checksum sidecar matches the final OXT.
- [ ] Record the source tag, commit SHA, package size, and SHA-256 in the release record.

## Installed LibreOffice validation

### Windows x64

- [ ] Install the exact universal OXT into a clean LibreOffice user profile.
- [ ] Record LibreOffice version/build, Windows edition/build, architecture, extension version, commit SHA, and OXT SHA-256.
- [ ] Verify installation, menu ordering, Home panel, About/version display, and Extension Manager metadata.
- [ ] Exercise Majik Key create/import, account selection, unlock/lock, export, rename, and removal using disposable test accounts.
- [ ] Exercise Majik Contact JSON and PNG imports using synthetic contacts.
- [ ] Test Writer and Calc signing, verification, expected signers, sequential append, issuer sealing, alternate-sidecar verification, and tamper rejection.
- [ ] Test update, disable/enable, and uninstall in a disposable LibreOffice profile.

### Linux x64

- [ ] Install the same exact universal OXT in a clean Linux LibreOffice profile.
- [ ] Record LibreOffice version/build, Linux distribution/kernel, architecture, extension version, commit SHA, and OXT SHA-256.
- [ ] Confirm the installed package preserved executable permission on the Linux bridge.
- [ ] Repeat menu, key onboarding, Writer/Calc sign, seal, verify, tamper rejection, update, disable/enable, and uninstall tests.

### macOS (future release)

- [ ] Build the Apple Silicon bridge on a real arm64 macOS host.
- [ ] Confirm bin/macos-aarch64/majik-signature-office-bridge has a valid arm64 Mach-O executable header.
- [ ] Build a universal OXT and verify macosx_aarch64 is declared only when that binary is included.
- [ ] Test installation and workflows on a clean Apple Silicon/macOS/LibreOffice environment.
- [ ] Do not claim Intel Mac support; it is not a configured Rust target.

### Cross-platform module scope

- [ ] Capture genuine screenshots from the exact candidate build.
- [ ] Do not claim Impress or Draw support as release-validated until each receives installed tests.
- [ ] Verify high-DPI, taskbar-aware dialog sizing, file pickers, keyboard accessibility, and tooltips.

## Compatibility metadata

- [ ] Verify the actual minimum supported LibreOffice version against the APIs used and successful clean-profile installations.
- [ ] Review extension/description.xml; it currently declares OpenOffice.org-minimal-version 2.4. Do not assume this old descriptor value describes the actual tested support range.
- [ ] Check the live LibreOffice Extensions Center requirements immediately before submission.

## Dependency licensing and public distribution

- [ ] Review the generated SPDX 2.3 SBOM and every NOASSERTION license value.
- [ ] Complete direct/transitive Cargo dependency licensing and redistribution review; add third-party notices where required.
- [ ] Decide the canonical public source repository and make it accessible to users and catalog reviewers.
- [ ] Ensure public documentation, support contact, and issue tracker are ready.
- [ ] Confirm the live catalog submission metadata, categories, platform handling, screenshot requirements, and source-link rules immediately before submission.

## Signing key handling

For local dry runs, use a safe/encrypted Majik Key JSON file at _key/__SIGNING_KEY.json and set MAJIK_RELEASE_KEY_PATH plus MAJIK_RELEASE_KEY_PASSPHRASE in a local ignored .env file. The _key/ directory and .env are Git-ignored. Never use a dangerous/plaintext private-key export or commit the key.

For GitHub-hosted runs, configure MAJIK_RELEASE_KEY_JSON_BASE64 and MAJIK_RELEASE_KEY_PASSPHRASE as protected secrets in the GitHub Environment named release-signing. GitHub-hosted runners cannot see the local ignored file.

## Tag-only release pipeline

The release workflow .github/workflows/release.yml runs on v* tags and supports workflow_dispatch. For a hosted dry run, leave Publish a GitHub Release unchecked; the workflow builds and signs the complete staging folder and uploads an Actions artifact without public publication. Normal PR and main-branch Rust/Python/TypeScript checks remain separate.

On a release tag, the workflow:

1. Builds Windows and Linux bridges on native runners.
2. Combines both binaries into one universal OXT.
3. Generates an SPDX 2.3 SBOM and human-readable report from the locked Cargo dependency graph.
4. Writes release-manifest.json and SHA256SUMS.txt.
5. Signs the release assets with Majik Signature and writes MAJIK-SIGNATURE.mjksmap.
6. Creates the GitHub Release with the OXT and release metadata.

Before creating the first release tag, configure a GitHub Environment named release-signing with these secrets:

- MAJIK_RELEASE_KEY_JSON_BASE64 — base64-encoded safe Majik Key JSON. Do not use a dangerous/plaintext private-key export.
- MAJIK_RELEASE_KEY_PASSPHRASE — the passphrase for the release-signing key.

The workflow has not been run against a final version tag in this PR. Do not claim that it has published or signed an actual release.

## Do not claim

- Linux compatibility until the exact universal OXT is installed and tested on Linux x64.
- macOS compatibility until the Apple Silicon bridge is included and tested.
- Interactive Impress or Draw validation without test evidence.
- TSA/RFC 3161 trusted timestamps.
- Legal notarization or a legal-validity determination.
- Real-world identity proof from TOFU alone.
- Independent security audit or production certification.

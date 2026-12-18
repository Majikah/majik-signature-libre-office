# Release Readiness

## Current source state

The extension descriptor declares **1.0.0**. The implementation baseline includes native UNO integration, local Rust bridge operations, guided account lifecycle, configurable signing profiles, SQLCipher persistence, detached signing/sealing/verification, and universal OXT release tooling.

This document tracks distribution readiness. It does not claim that a final OXT has already been installed and validated on every declared platform, or that the LibreOffice Extensions catalog has accepted a listing.

## Release scope

The initial automatic package target is **one universal OXT** containing:

- The shared LibreOffice Python/UNO extension.
- The Windows x86-64 native Rust bridge.
- The Linux x86-64 native Rust bridge.
- The project Apache-2.0 license and matching changelog.

The runtime selects the matching native bridge. Separate Windows and Linux OXT downloads are not required for this initial package.

The packager recognizes macOS Apple Silicon and can include a matching bridge when staged. macOS is not part of the initial automatic release workflow and must not be advertised until a native build, the exact OXT, clean-profile installation, and interactive tests have passed.

## Feature baseline

The current source includes:

- Menu commands under **File → Digital Signatures → Majik Signature**.
- Local detached signing, four-stage wizard, save-before-sign preflight, and non-overwriting Signed_ output.
- Hybrid Standard, Hybrid Light, PQ Hybrid Compact, Maximum Post-Quantum, and Custom signing profiles.
- Expected signers, sequential append, issuer-only sealing, and immutable signer policy.
- Verification using TOFU, one local account, or one trusted contact.
- Alternate sidecar selection and archive-assisted historical revision verification.
- Majik Key creation/import wizard and supported key-source imports.
- Trusted Majik Contact JSON and PNG contact-card import.
- SQLCipher-encrypted account/contact/application-state storage, legacy migration, and portable export.
- Native UNO component reuse and host-theme adaptation.

## Validation evidence

| Area | Current evidence | Release action |
| --- | --- | --- |
| Writer | Project owner confirms installed detached signing and verification | Record exact LO build, OS build, extension version, OXT hash, and source commit |
| Calc | Project owner confirms installed detached signing and verification | Record exact LO build, OS build, extension version, OXT hash, and source commit |
| Impress | Adapter service path and automated tests exist | Run installed interactive sign/seal/verify tests or omit from compatibility claims |
| Draw | Adapter service path and automated tests exist | Run installed interactive sign/seal/verify tests or omit from compatibility claims |
| Windows x64 package | Native bridge build script and release workflow exist | Test exact universal OXT on a clean profile and record hash |
| Linux x64 package | Native bridge build script and release workflow exist | Test exact universal OXT on a clean profile and record hash |
| macOS arm64 | Packager target exists; not in initial release workflow | Treat as future optional target |
| Python/UNO CI | Ubuntu and Windows source/unit checks | Does not replace installed GUI testing |
| Rust bridge CI | Windows-only formatting/tests/Clippy/release build | Add Linux runner when feasible |
| TypeScript tooling CI | Ubuntu type-check | Does not validate native binaries |
| Installed LibreOffice integration CI | Integration scripts exist but are not executed by current workflows | Wire to an isolated LibreOffice runner or keep as explicit manual gate |

## Required release gates

### 1. Candidate source and artifact

- [ ] Choose the exact source commit and ensure the intended version is in `extension/description.xml`.
- [ ] Ensure `CHANGELOG.md` has a matching version entry.
- [ ] Build the Windows and Linux bridge binaries on native runners.
- [ ] Assemble the universal OXT from the exact candidate commit.
- [ ] Verify that the OXT contains the expected bridge binaries, extension metadata, project license, and changelog.
- [ ] Generate the SPDX SBOM, report, release manifest, and SHA-256 checksums.
- [ ] Run the release finalizer and verify the Majik Signature release manifest/signature.
- [ ] Confirm that the OXT, changelog, SBOM, manifest, checksums, and signature all describe the same version and source commit.

### 2. Installation and interactive testing

- [ ] Install the exact candidate universal OXT into a clean Windows x64 LibreOffice profile.
- [ ] Install the same OXT into a clean Linux x64 LibreOffice profile.
- [ ] Test install, update, disable/enable, and uninstall through Extension Manager or `unopkg`.
- [ ] Test account creation/import, lock/unlock, and data export.
- [ ] Test each signing preset and at least one Custom signing mix.
- [ ] Test a new signature, expected-signer append, issuer sealing, valid verification, tampered document rejection, alternate sidecar, and historical revision verification.
- [ ] Record OS build, LibreOffice version/build, architecture, extension version, source commit, OXT SHA-256, and test result.
- [ ] Test Impress and Draw separately before listing them as supported/validated modules.
- [ ] Complete keyboard-only, screen-reader, high-DPI, small-work-area, and high-contrast checks.

### 3. Security and dependency review

- [ ] Complete dependency license and redistribution-notice inventory.
- [ ] Review local SQLCipher storage, machine-ID key derivation, legacy migration, and export boundaries.
- [ ] Confirm recovery phrases, passphrases, and private keys are not written to logs, argv, environment, UNO settings, or temporary plaintext files.
- [ ] Verify bulk ZIP export warnings state that ZIPs are not password-encrypted.
- [ ] Keep TOFU, local-clock timestamps, and legal/notarization limitations explicit in user-facing materials.

### 4. Publication

- [ ] Confirm the public source repository or a public mirror is available.
- [ ] Capture screenshots from the actual release build.
- [ ] Re-check the current LibreOffice Extensions catalog policy, license eligibility, listing fields, and metadata rules.
- [ ] Publish the versioned GitHub Release with all generated artifacts.
- [ ] Submit the extension catalog listing separately; catalog acceptance is not guaranteed by a GitHub Release.

## Known limitations to disclose

- Majik Key PNG recovery import and ZIP archives containing PNG are unsupported. Majik Contact PNG cards are supported.
- No plaintext mnemonic-recovery backup export is currently provided.
- The SQLCipher database key is machine-bound and derived from an OS machine identifier; an OS credential-store-backed key is not implemented.
- Bulk ZIP archives are not password-encrypted.
- Live operation progress and in-flight cancellation are not provided.
- Signatures and seals use local system-clock timestamps, not TSA/RFC 3161 attestations.
- Embedded office-format signatures, remote/cloud documents, Math, and legal notarization are outside scope.
- Impress and Draw still need installed interactive validation.

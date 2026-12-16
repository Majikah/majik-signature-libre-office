# Project Checklist and Gap Register

**Last reviewed:** 2026-12-17  
**Project state:** Pre-alpha; core detached signing and verification are implemented.

This file is the operational checklist. A checked item means the implementation exists and has test or user-confirmed evidence. A feature being present in code is not the same as a platform/module being validated in an installed LibreOffice build.

## Current verified state

- [x] PR #32 merged into `main` (merge commit `a799c9fcf69d18dbcd5f797f31001cfa5bc60dbe`).
- [x] The extension has been installed and launched successfully in a real LibreOffice installation (project-owner confirmation).
- [x] Project owner confirms detached signing and verification work in Writer.
- [x] Project owner confirms detached signing and verification work in Calc.
- [x] Python/UNO shell checks pass on Windows and Ubuntu CI.
- [x] Rust bridge formatting, tests, Clippy, and release build pass on Windows and Ubuntu CI.
- [ ] Record the exact LibreOffice version, OS build, extension version, and OXT checksum used for the interactive Writer/Calc validation.
- [ ] Run the same interactive signing and verification flow in Impress and Draw before including either in release compatibility claims.
- [ ] Wire the existing headless LibreOffice integration scripts into CI; current workflows compile the integration scripts but do not execute them.

### What current CI actually runs

| Workflow | Platforms | Checks |
| --- | --- | --- |
| `.github/workflows/python-shell-ci.yml` | Windows, Ubuntu | Python compile, `tests/python` unittest discovery, extension XML parsing |
| `.github/workflows/bridge-ci.yml` | Windows, Ubuntu | Rust formatting, unit tests, Clippy with warnings denied, release build; Windows also parses the PowerShell build script |

The current `.github/workflows` directory does **not** contain an OXT build matrix or installed-LibreOffice job. `tests/integration/test_extension_dispatch.py` and `tests/integration/test_writer_signing.py` exist, but are not invoked by the current workflows. Do not describe them as passing CI integration tests until they are wired into a runner and executed.

## 1. Repository, policy, and compatibility

- [x] Repository scaffold, architecture, security policy, contribution guide, and PR template exist.
- [x] Apache-2.0 project license is present.
- [x] Stable extension identifier and UNO menu/protocol-handler registration are implemented.
- [x] `bridge/Cargo.lock` is committed; local bridge builds use locked dependencies.
- [ ] Complete a dependency license inventory, including native Rust dependencies and redistribution notices.
- [ ] Confirm current LibreOffice Extensions catalog rules, license eligibility, metadata, and submission workflow immediately before publishing.
- [ ] Record the minimum supported LibreOffice version from the actual extension descriptor/API requirements and successful installations.
- [ ] Establish a release-tested matrix of LibreOffice versions, operating systems, and architectures.
- [ ] Record exact environment/version/checksum details for the confirmed interactive Writer and Calc test.

## 2. Majik Key onboarding and account lifecycle

### Implemented

- [x] Generate 12- and 24-word BIP-39 recovery phrases.
- [x] Create an encrypted local account from a generated or user-supplied phrase.
- [x] Validate supported phrase word count, language, and checksum through the Rust Majik Key APIs.
- [x] Provide setup → reveal → random-word confirmation for newly generated phrases.
- [x] Restore from a directly entered 12- or 24-word phrase.
- [x] Import mnemonic recovery-backup JSON and create a fresh encrypted vault with a new passphrase.
- [x] Import encrypted Majik Key account JSON, preserve its encrypted identity/material, and unlock with its existing passphrase.
- [x] Import portable `.mjkkey` containers and unlock with the existing passphrase.
- [x] Import supported JSON-only backup ZIP archives.
- [x] Distinguish mnemonic recovery JSON from encrypted account JSON by validated content/schema, not filename extension.
- [x] Support multiple local accounts, account selection/rename/removal, unlock, and lock.
- [x] Persist account vaults in encrypted `.mjkkey` containers; migrate validated legacy encrypted account JSON after a replacement is committed.
- [x] Expose non-secret labels, fingerprints, key IDs, lock state, and default-hybrid readiness.
- [x] Keep phrases and passphrases out of persistent configuration and logs.

### Remaining / unsupported

- [ ] Implement or adopt the MajikByte-compatible Rust `PngCodec`; direct Majik Key PNG backup import/export remains unsupported.
- [ ] Support desktop backup ZIPs containing PNG only after codec support and matching/mismatching JSON/PNG interoperability tests exist.
- [ ] Add an explicit recovery-backup export flow with clear warnings that the exported mnemonic material is plaintext and sensitive.
- [ ] Add full malformed/truncated/oversized/wrong-version/wrong-passphrase import regression coverage for every supported source.
- [ ] Improve guidance for legacy/incomplete accounts that lack one of the default hybrid private keys and may require the original mnemonic.
- [ ] Add an end-to-end restore test that records and compares the expected deterministic fingerprint for representative recovery fixtures.
- [ ] Decide whether opt-in OS credential-store integration is in scope; it is not implemented.

**Important distinction:** Majik Contact PNG card import is supported separately from Majik Key account-recovery PNG import. Do not conflate the two.

## 3. Rust bridge and process security

### Implemented

- [x] Versioned JSONL protocol over stdin/stdout with request IDs, capability handshake, bounded lines, timeouts, and structured errors.
- [x] Persistent local bridge process for the LibreOffice Python runtime; no network listener.
- [x] Fixed in-package executable path, fixed argument list, and `shell=False`; no PATH fallback.
- [x] Strict request validation; stdout is protocol-only and diagnostics omit request payloads.
- [x] Protected secret input over JSONL stdin; no secrets in argv or environment variables.
- [x] Rust-side encrypted account storage, key lifecycle, signing, verification, and contact-store operations.
- [x] Rust zeroizing wrappers/buffers for sensitive bridge data where supported.
- [x] Structured protocol and Rust unit tests.
- [x] Source/sidecar path validation, symlink/reparse-point rejection, regular-file checks, file identity/metadata rechecks, and atomic sidecar writes.

### Remaining

- [ ] Add in-flight operation cancellation and deterministic cancellation cleanup.
- [ ] Add live progress events for large-file signing, appending, and verification.
- [ ] Continue auditing secret copies; Python/UNO immutable strings and interpreter copies cannot be guaranteed to be zeroized.
- [ ] Complete an independent threat-model/security review of the bridge, file race handling, and account lifecycle.
- [ ] Add automated stress tests for concurrent requests, shutdown during operation, permission failures, and interrupted writes.

## 4. LibreOffice shell and account UI

### Implemented

- [x] Register the Majik Signature menu and dispatch commands.
- [x] Marshal menu actions onto LibreOffice's UI event loop.
- [x] Implement Home/dashboard, About, key manager, trusted-contact manager, signing wizard, verification panel, and result panels.
- [x] Add account selection, create, restore, supported-file import, unlock, lock, rename, and removal flows.
- [x] Add signing-profile readiness checks for Ed25519 + ML-DSA-87.
- [x] Add issuer-only sealing from Home and the signing wizard.
- [x] Add external `.mjksig` loading for a later expected signer.
- [x] Add adaptive dialog sizing: native panels use at most 80% of LibreOffice's taskbar-aware work area; control geometry and fonts scale together.
- [x] Add bounded 12-hour custom time input; hour clamps to 1–12, minute clamps to 00–59, and the dropdown offers five-minute increments while manual entry remains available.
- [x] Add relative timestamp labels with absolute local date/time hover help.
- [x] Keep timestamps labeled as local system-clock values; no TSA attestation is implemented.

### Remaining

- [ ] Validate adaptive sizing on smaller displays, high-DPI scaling, mixed-DPI/multi-monitor setups, and different taskbar placements.
- [ ] Review keyboard navigation, focus order, tab order, screen-reader labels, and non-mouse operation across every panel.
- [ ] Review text overflow, long paths, large signer/contact lists, and localized text expansion.
- [ ] Record a consistent UI screenshot set from the installed build.
- [ ] Confirm every tooltip is discoverable and readable in the installed LibreOffice runtime.
- [ ] Add user-facing localization for dialog strings; locale-aware timestamp presentation does not mean the full UI is localized.

## 5. Detached signing and sealing

### Implemented

- [x] Require a selected, unlocked Majik Key with the default Ed25519 + ML-DSA-87 private keys.
- [x] Sign exact saved local document bytes through Majik Signature V2 streaming APIs.
- [x] Use bounded-memory 1 MiB chunks and a 100 GiB per-document ceiling.
- [x] Create a byte-identical `Signed_` copy and detached `.mjksig` sidecar for a new signature; preserve the source document.
- [x] Protect existing sidecars from accidental overwrite with no-clobber writes.
- [x] Support optional expiry and Majik Contact expected-signer allowlists.
- [x] Append only an authorized outstanding expected signer to an existing unsealed envelope; the sidecar may be in a different folder.
- [x] Require the exact originally signed file bytes when appending; saved read-only documents can be used without saving or modifying them.
- [x] Preserve the original expected-signer allowlist after the first signature.
- [x] Inspect issuer, signed/pending signers, and seal status.
- [x] Seal only when the selected key belongs to the original issuer and all expected signers are complete; write a separate `Sealed_` sidecar without overwriting the original.
- [x] Add Python and Rust regression tests for new signing, external sidecar append, read-only append, allowlist enforcement, and issuer-only sealing.

### Remaining

- [ ] Add live progress and in-flight cancellation.
- [ ] Add additional edge-case tests for permission errors, interrupted sidecar replacement, and concurrent document/sidecar modifications.
- [ ] Add a repeatable installed-LibreOffice end-to-end signing test to CI.

## 6. Detached verification and trust

### Implemented

- [x] Discover an adjacent `.mjksig` or allow an explicitly selected alternate sidecar for one verification attempt.
- [x] Validate bounded sidecar input (16 MiB ceiling; 32 signer records).
- [x] Stream the exact current saved document bytes through V2 signature verifiers.
- [x] Check envelope structure, signing policy, revision/signature integrity, version chain, and optional seal integrity.
- [x] Distinguish latest content verification from historical signature commitments.
- [x] Offer archive-assisted historical verification using user-selected retained prior files, streamed and matched against the signed revision chain.
- [x] Support TOFU, one local Majik Key account, or one trusted Majik Contact as explicit verification identity modes.
- [x] Keep embedded envelope keys integrity-only; do not treat them as a real-world identity trust source.
- [x] Keep local trusted signer records in a separate public-only store.
- [x] Require saved, unchanged local document state; verification does not save or modify the document. Saved read-only files may be verified.
- [x] Show signer status and time source, and distinguish local clock timestamps from TSA-attested timestamps.
- [x] Add Rust and Python regression coverage for integrity, identity matching, tampering, missing/moved sidecars, historical revisions, and read-only/no-save behavior.

### Remaining

- [ ] Add live progress and in-flight cancellation.
- [ ] Add installed-LibreOffice end-to-end verification to CI.
- [ ] Consider portable public-key/contact import and external trust-directory integrations; neither is implemented.
- [ ] Consider embedded-envelope verification only as a separately designed feature; it is not supported.
- [ ] Do not describe local system-clock values as trusted timestamps. Majikah TSA/RFC 3161 integration is not implemented.

## 7. Document-module and format coverage

| Module | Adapter implementation | Automated adapter tests | Interactive installed-build evidence |
| --- | --- | --- | --- |
| Writer | Implemented | Implemented | Project owner confirms signing + verification |
| Calc | Implemented | Implemented | Project owner confirms signing + verification |
| Impress | Implemented | Implemented with test doubles | Not yet confirmed |
| Draw | Implemented | Implemented with test doubles | Not yet confirmed |
| Math / other modules | Not supported | Unsupported-module rejection tested | Not supported |

- [x] Keep signing/verification format-agnostic: the bridge hashes the exact saved file bytes and does not parse Writer/Calc/Impress/Draw content.
- [x] Support module services for Writer, Calc, Impress, and Draw in the Python adapter.
- [ ] Exercise representative ODF and OOXML files through installed Writer and Calc (record actual extensions/formats).
- [ ] Exercise representative ODP/PPTX files through Impress.
- [ ] Exercise representative Draw documents through Draw.
- [ ] Publish only the module, format, OS, and LibreOffice-version combinations supported by recorded test evidence.

## 8. Packaging, automation, and CI

### Implemented

- [x] Standard-library OXT packager with manifest, archive, path, duplicate-entry, native-binary, executable-permission, and optional-icon checks.
- [x] Windows x86-64 PowerShell build script that runs locked Rust checks, Python checks, XML validation, packaging, and SHA-256 generation.
- [x] Committed `bridge/Cargo.lock`.
- [x] Rust bridge CI on Ubuntu and Windows.
- [x] Python/UNO shell CI on Ubuntu and Windows.
- [x] Unit tests for OXT package validation.

### Remaining

- [ ] Add CI jobs that build actual OXT packages for every declared OS/architecture.
- [ ] Add clean-profile Extension Manager/unopkg installation, update, disable/enable, and uninstall checks.
- [ ] Wire `tests/integration/test_extension_dispatch.py` into a Linux LibreOffice headless job.
- [ ] Wire `tests/integration/test_writer_signing.py` into an isolated headless LibreOffice + bundled Rust bridge job.
- [ ] Add Windows and macOS installation/use smoke tests where runners and GUI capability permit.
- [ ] Validate Linux x86-64, Windows x86-64, and macOS arm64 artifacts from clean checkouts; record package checksums.
- [ ] Record the minimum supported LibreOffice version and validate the executable manifest media-type requirement.
- [ ] Verify all packages use the committed lockfile with `--locked`.

## 9. Release and catalog readiness

- [ ] Produce a versioned release with changelog/release notes.
- [ ] Publish the OXT artifact(s), SHA-256 checksums, and build provenance.
- [ ] Review all third-party redistribution notices and Apache-2.0 compatibility.
- [ ] Confirm current Extension Center license, content, image, platform, and submission requirements.
- [ ] Prepare real screenshots, user-facing documentation, troubleshooting, and security/privacy notes.
- [ ] Record a tested compatibility matrix; avoid unsupported OS/module/format claims.
- [ ] Submit to the official LibreOffice Extensions catalog.
- [ ] Address catalog feedback and verify the public listing.

## 10. Next development batch

The next iteration is intentionally not fully specified yet. The expected direction is UI polish, readability, accessibility, and responsiveness, plus minor feature additions that the project owner will provide separately.

- [ ] Consolidate the next UI/readability/responsiveness requirements before implementation.
- [ ] Add the owner-supplied minor feature requests to this checklist before opening the next implementation PR.
- [ ] Keep the next PR scoped to the confirmed requirements and update the documentation/checklist with each merged outcome.

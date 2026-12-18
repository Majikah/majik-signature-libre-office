# Project Checklist and Gap Register

**Last reconciled:** 2026-12-18  
**Source baseline:** `main` at `963bbe2a52dc8c04a417abfcb0fbf7f10b6f9585`  
**Integrated feature baseline:** PR #34, merged to `main`  
**Extension version in source metadata:** 1.0.0

This checklist describes the current implementation and the work still required for a defensible distribution. A source feature, unit test, generated package, installed GUI test, and public release are different evidence levels; do not treat them as interchangeable.

## 1. Current verified state

### Integrated implementation

- [x] Native Python/UNO extension and local Rust bridge.
- [x] Main **File → Digital Signatures → Majik Signature** submenu and Home/key-management/About actions.
- [x] Detached signing of local document bytes, including explicit Save As preflight for an unsaved local document.
- [x] Four-step signing wizard: Choose → Configure → Review → Sign.
- [x] New `.mjksig` envelopes and byte-identical `Signed_` document copies without overwriting the source.
- [x] Sequential expected-signer signing, issuer-defined signer policy, sidecar append, envelope inspection, and issuer-only sealing.
- [x] Detached verification, explicit identity selection (TOFU/account/contact), alternate sidecar selection, and archive-assisted revision verification.
- [x] Local Majik Key account and trusted-contact management.
- [x] Guided account creation and import flows, including recovery phrase reveal/confirmation and signature-key provisioning choices.
- [x] Hybrid Standard, Hybrid Light, PQ Hybrid Compact, Maximum Post-Quantum, and Custom signing-profile choices.
- [x] Selected signature algorithms are forwarded through the UNO client and JSONL bridge; the Rust bridge validates them against the installed signing registry.
- [x] Searchable account/contact selectors and public-key fragment search without returning public-key bytes to Python.
- [x] Shared SQLCipher database for account records, trusted contacts, and application state.
- [x] Legacy account/contact file migration with validation, database read-back, and restart-safe cleanup.
- [x] Standalone MJKKEY export, standalone contact JSON export, and bulk ZIP export for all data, keys only, or contacts only.
- [x] Native UNO component primitives, host-theme adaptation, compact result panels, and responsive wizard geometry.
- [x] Cross-platform package tooling, locked Rust dependencies, SPDX SBOM tooling, release finalization, and versioned release automation.

### Installed interactive evidence

- [x] Project owner confirms installed detached signing and verification in Writer.
- [x] Project owner confirms installed detached signing and verification in Calc.
- [ ] Record the exact LibreOffice version/build, OS build, extension version, OXT SHA-256, and source commit for the Writer/Calc validation.
- [ ] Run the same end-to-end signing, sealing, and verification flows in Impress.
- [ ] Run the same end-to-end signing, sealing, and verification flows in Draw.
- [ ] Exercise representative ODF and OOXML files and record the tested formats.

The adapter recognizes Writer, Calc, Impress, and Draw. Recognition and automated adapter coverage do not make a module release-validated. Math and other unsupported modules are not included.

## 2. What CI actually runs

| Workflow | Runner(s) | Checks | Does not establish |
| --- | --- | --- | --- |
| `.github/workflows/python-shell-ci.yml` | Ubuntu and Windows | Python compilation, `tests/python` unittest discovery, extension XML parsing | Installed LibreOffice GUI behavior |
| `.github/workflows/bridge-ci.yml` | Windows only | Rust formatting, `cargo test --all-targets`, Clippy with warnings denied, release build, PowerShell build-script parsing | Linux/macOS Rust runner parity or installed OXT behavior |
| `.github/workflows/node-build-tools-ci.yml` | Ubuntu | TypeScript `npm run typecheck` | Native bridge or OXT behavior |
| `.github/workflows/release.yml` | Native Windows and Ubuntu jobs | Tag/dispatch Windows and Linux bridge builds, universal OXT assembly, SBOM, release signing, staging and optional publication | Installed GUI validation or catalog acceptance |

The test files under `tests/integration/` are present, and the Python CI compiles them, but the current workflows do not execute those integration scripts. Regular PR CI does not assemble the final universal OXT. The release workflow is a separate release path.

## 3. Signature profiles and account provisioning

### Implemented

- [x] Hybrid Standard — `classic:ed25519` + `pq:ml-dsa-87` (recommended default).
- [x] Hybrid Light — `classic:ed25519` + `pq:ml-dsa-44`.
- [x] PQ Hybrid Compact — `pq:ml-dsa-87` + `pq:slh-dsa-sha2-128s`.
- [x] Maximum Post-Quantum — `pq:ml-dsa-87` + `pq:slh-dsa-shake-256s`.
- [x] Custom signing mix limited to supported signing algorithms, with at least one post-quantum algorithm required for a new envelope.
- [x] Account creation always provisions the core Ed25519 and ML-DSA-87 keys; selected presets/custom provisioning add required optional signing keys.
- [x] Expected-signer contacts are filtered against every algorithm selected for the new envelope.
- [x] Continuing an existing envelope preserves its original signing algorithms and expected-signer allowlist.

### Remaining

- [ ] Add a visible compatibility/recovery explanation when an imported legacy account lacks a key needed by a selected profile.
- [ ] Add profile-specific end-to-end fixtures for all presets and custom mixes, including multiple expected signers with different key combinations.
- [ ] Keep the UI/profile catalog synchronized with the Rust SDK registry whenever the supported algorithm catalog changes.

## 4. Majik Key and contact lifecycle

### Implemented

- [x] Generate 12- or 24-word BIP-39 recovery phrases using supported mnemonic languages returned by the bridge.
- [x] Create an account with a name, vault passphrase, phrase length, and language.
- [x] Show the recovery phrase privately and require a random-word confirmation before account creation completes.
- [x] Select a recommended signing setup or add supported post-quantum signing keys through Custom.
- [x] Import a direct recovery phrase, mnemonic recovery JSON, JSON-only recovery ZIP, encrypted account JSON, or MJKKEY.
- [x] Preserve existing encrypted account material on encrypted JSON/MJKKEY import; import locked and require the existing passphrase.
- [x] Manage multiple accounts: select, rename, unlock, lock, export, and remove.
- [x] Import/export validated public-only Majik Contacts, including MajikBytes PNG contact cards.
- [x] Reject self-contacts whose fingerprint or supported signing public key matches a local account.

### Remaining / unsupported

- [ ] Implement or adopt a compatible Rust MajikByte PNG codec for Majik Key recovery.
- [ ] Support ZIP archives containing PNG only after matching and mismatching JSON/PNG interoperability tests pass.
- [ ] Add an explicit mnemonic-recovery backup export with deliberate plaintext warnings; it is not currently provided.
- [ ] Expand malformed/truncated/oversized/wrong-version/wrong-passphrase fixture coverage across every supported import type.
- [ ] Record deterministic identity/fingerprint fixtures for representative restore paths.
- [ ] Decide whether to add OS credential-store integration for protecting the SQLCipher database key.

**Do not conflate PNG formats:** Majik Contact PNG cards are supported; Majik Key PNG account-recovery backups are not.

## 5. Local storage and data export

### Implemented

- [x] Use one SQLCipher-encrypted database for accounts, contacts, and application state.
- [x] Store canonical passphrase-protected MJKKEY bytes in account BLOB records, not plaintext key JSON.
- [x] Store validated public-only Majik Contact JSON in the encrypted contacts table.
- [x] Derive the database key from the OS machine identifier with SHA-256 and application-specific domain separation; keep the key within Rust.
- [x] Enable WAL and secure-delete; use restrictive POSIX data-directory/file permissions.
- [x] Fail closed on a wrong database key, corrupt database, or unsupported newer schema; do not fall back to plaintext SQLite.
- [x] Validate migrated legacy sources, commit and read back the encrypted row, then remove the legacy source.
- [x] Export one selected account as a locked MJKKEY file.
- [x] Export all data, keys only, or contacts only to a no-overwrite ZIP archive.
- [x] Export one selected contact as normalized JSON.

### Remaining / operational limitations

- [ ] Add an OS-backed credential-store/key-wrapping option; a machine identifier is not a secret.
- [ ] Add a documented recovery path for users whose machine identifier changes and whose database no longer opens.
- [ ] Test upgrade/migration and backup-restore behavior across actual Windows/Linux release installations.
- [ ] Explain the non-password-encrypted ZIP boundary wherever users start a bulk export.
- [ ] Confirm whether database removal/cleanup should be offered as an explicit user workflow; row deletion is not forensic erasure.

The database is machine-bound. A machine-ID change can make it inaccessible. Bulk ZIP archives are not password-encrypted; MJKKEY entries retain their account passphrases, and contact exports contain public identity data. Users must protect exported archives.

## 6. Detached signing and sealing

### Implemented

- [x] Recognize local Writer, Calc, Impress, and Draw documents through UNO document services.
- [x] Require a local file URL; ask before invoking native Save As for an unsaved document.
- [x] Persist pending document edits before hashing the file for a new signature.
- [x] Sign exact file bytes through the Majik Signature V2 reader/streaming APIs.
- [x] Use 1 MiB hashing chunks and a 100 GiB per-document ceiling.
- [x] Create a non-overwriting `Signed_` byte-for-byte copy and an adjacent `.mjksig` sidecar for a new envelope.
- [x] Support expected-signer allowlists, optional per-signer expiry, and open signing when no additional expected signers are selected.
- [x] Append only from an outstanding authorized signer to the selected unsealed sidecar after rechecking the exact document bytes.
- [x] Preserve the issuer's allowlist and selected signing algorithms when appending.
- [x] Seal only as the original issuer after all expected signers have completed.
- [x] Create a separate non-overwriting sealed sidecar; preserve the unsealed original.
- [x] Reject symlinks/reparse points, non-regular files, invalid paths, and document/sidecar mutation races.

### Remaining

- [ ] Add live operation progress and in-flight cancellation with deterministic cleanup.
- [ ] Add repeatable installed-LibreOffice end-to-end coverage to CI.
- [ ] Test conflict handling, locked/readonly locations, network-mounted local paths, and large-file behavior on each release platform.

## 7. Detached verification and trust

### Implemented

- [x] Discover the adjacent `.mjksig` sidecar or explicitly select an alternate sidecar for one operation.
- [x] Require saved, unchanged local document bytes; verification does not save or modify the document.
- [x] Support TOFU, one selected local account, or one selected trusted contact as the explicit identity source.
- [x] Keep cryptographic integrity separate from independently selected identity trust.
- [x] Verify the latest document revision and report older signatures as commitments unless historical files are supplied.
- [x] Support archive-assisted historical revision verification using user-selected original files.
- [x] Expose signer status, signature algorithms, timestamp provenance, expiration, and seal status in result details.

### Remaining

- [ ] Add progress/cancellation for large-file and historical verification.
- [ ] Add installed GUI verification tests to CI.
- [ ] Consider a portable external trust directory; it is not implemented.
- [ ] Do not describe TOFU as identity authentication or local-clock time as trusted time.
- [ ] Embedded-envelope verification and remote/cloud document verification are not supported.

## 8. Native UI and accessibility

### Implemented

- [x] Reusable native UNO buttons, dropdowns, list selectors, typography helpers, and wizard shell.
- [x] Shared field/value presentation in wizard summaries and signing/sealing/verification results.
- [x] Searchable account and contact lists; deterministic name matching and Rust-side public-key fragment search.
- [x] Host LibreOffice appearance adaptation using native style settings and accessible native controls.
- [x] Responsive dialog geometry that scales within the taskbar-aware work area.
- [x] Compact signing, verification, and result panels, plus technical details hidden by default.
- [x] Relative timestamp labels with absolute local date/time in hover help.

### Remaining

- [ ] Complete keyboard-only testing and verify focus order/return in a live LibreOffice session.
- [ ] Verify screen-reader names, announcements, reading order, and status changes.
- [ ] Capture Windows/Linux screenshots at normal and high DPI, small work areas, and larger application font sizes.
- [ ] Test LibreOffice light, dark, automatic, and high-contrast appearances interactively.
- [ ] Review localization and long-string expansion; full UI localization is not implemented.

Source-level audits and static tests do not establish the actual native appearance or screen-reader experience.

## 9. Packaging, CI, and distribution

### Implemented

- [x] Commit `bridge/Cargo.lock` and use locked Rust build commands.
- [x] Windows x86-64 and Linux x86-64 native bridge build scripts.
- [x] macOS arm64 build-script/packager support when a native bridge is staged (not an initial release target).
- [x] Universal OXT packaging, package structure validation, SHA-256 checksums, changelog inclusion, and Apache-2.0 license inclusion.
- [x] TypeScript release tooling and SPDX SBOM generation/report.
- [x] Tag/dispatch release workflow with Windows and Linux native builds and release-signing environment support.

### Remaining

- [ ] Execute a clean-profile Extension Manager/unopkg install, update, disable/enable, and uninstall pass on Windows x64 and Linux x64.
- [ ] Test the exact same universal OXT on both initial release platforms and record its SHA-256.
- [ ] Add a Linux Rust bridge CI job when the current Windows-only SQLCipher pipeline can be expanded reliably.
- [ ] Add automated universal OXT build/install checks to normal PR CI where practical.
- [ ] Wire `tests/integration/test_extension_dispatch.py` and `tests/integration/test_writer_signing.py` into an isolated LibreOffice runner.
- [ ] Add installed GUI testing for macOS only after a native macOS bridge and OXT are available.
- [ ] Complete dependency license inventory and redistribution-notice review.

## 10. Release and catalog gates

- [ ] Confirm the exact source commit, extension version, release tag, OXT checksum, and generated SBOM for the candidate.
- [ ] Complete clean-profile installation and update/removal testing on Windows x64 and Linux x64.
- [ ] Record Writer/Calc environment details and finish Impress/Draw validation or omit them from release-validated compatibility claims.
- [ ] Complete the security review and dependency-license review.
- [ ] Publish release notes, OXT, checksums, SBOM, manifest, and Majik Signature release manifest/signature as one consistent bundle.
- [ ] Capture real screenshots from the release build.
- [ ] Make an appropriate public source repository or mirror available before public catalog submission.
- [ ] Re-check current LibreOffice Extensions catalog policy and metadata requirements immediately before submitting.
- [ ] Submit the catalog listing and handle any review feedback.

The source descriptor currently declares extension version **1.0.0**. A version value in source metadata is not, by itself, proof that a tagged OXT has been published or accepted by the LibreOffice Extensions catalog. See [Release Readiness](docs/RELEASE_READINESS.md).

## 11. Explicit product boundaries

- No Majik Key account-recovery PNG codec or ZIP-with-PNG import.
- No plaintext mnemonic recovery-backup export.
- No OS credential-store protection for the SQLCipher database key.
- No live operation progress or in-flight cancellation.
- No TSA/RFC 3161 timestamp attestation.
- No legal notarization or legal-validity determination.
- No embedded office-format signatures; evidence is detached `.mjksig`.
- No remote/cloud document signing or verification.
- No Math/other LibreOffice modules.
- No installed interactive validation yet recorded for Impress or Draw.

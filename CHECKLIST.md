# Project Checklist

This checklist tracks delivery. Mark an item complete only when the implementation and its evidence exist.

## Repository and requirements

- [x] Review and merge the initial scaffold.
- [ ] Confirm project license and third-party license inventory.
- [ ] Confirm the current LibreOffice Extensions catalog submission rules.
- [ ] Define the minimum supported LibreOffice version.
- [ ] Define initial operating systems and CPU architectures.
- [x] Inventory Majik Key create/import/unlock/backup APIs and Majik Signature signing APIs.
- [x] Review the Majik Signature Desktop and Majikah Solutions create/import onboarding flows.
- [x] Record bridge, account storage, key-unlock, PNG codec, Python-runtime, and packaging decisions.

## Majik Key account lifecycle

### Create from a phrase

- [x] Generate new 12-word BIP-39 mnemonic.
- [x] Generate new 24-word BIP-39 mnemonic.
- [x] Accept direct user-supplied 12-word mnemonic.
- [x] Accept direct user-supplied 24-word mnemonic.
- [x] Validate word count, wordlist language, and BIP-39 checksum before deriving keys.
- [x] Require a new vault passphrase when creating/recovering from a mnemonic.
- [x] Follow setup → reveal → confirm UX; require random-word confirmation for newly generated phrases.
- [ ] Verify deterministic identity/fingerprint after recovery.
- [x] Create the account using the Rust Majik Key API and verify core/signing key availability.
- [ ] Offer a deliberate recovery-backup export with clear plaintext mnemonic warnings.

### Import existing accounts and backups

- [ ] Import MajikByte PNG recovery backup.
- [ ] Implement or adopt a compatible Rust `PngCodec`; the Rust crate currently provides the trait but not the codec.
- [ ] Add TypeScript/Rust PNG interoperability fixtures and test vectors.
- [x] Import mnemonic backup JSON and validate its backup schema.
- [x] Import encrypted Majik Key account JSON and unlock with its existing passphrase.
- [x] Import portable `.mjkkey` account container and unlock with its existing passphrase.
- [ ] Import desktop-compatible ZIP backup containing `backup.json`, `backup.png`, and README.
- [ ] Bound ZIP input size, entry count, per-entry size, aggregate decompressed size, and compression ratio.
- [ ] Reject duplicate/conflicting ZIP entries and mismatched JSON/PNG backup identities.
- [x] Detect mnemonic backup JSON vs encrypted account JSON by validated content/schema, not extension alone.
- [x] Never interpret a plaintext mnemonic backup as an encrypted account file or vice versa.
- [x] Preserve encrypted account identity/material when importing `.mjkkey` or encrypted account JSON.
- [ ] Test corrupt, truncated, oversized, wrong-version, malformed, and wrong-passphrase files.

### Account manager and readiness

- [x] Support multiple local Majik Key accounts.
- [x] Select an active account explicitly.
- [x] Display non-secret label, fingerprint, lock state, and available key IDs.
- [x] Add unlock, lock, remove, and account-switch flows.
- [x] Persist only encrypted account data and non-secret preferences/metadata.
- [x] Do not persist recovery phrases or passphrases.
- [x] Enforce the default hybrid profile's Ed25519 + ML-DSA-87 private-key requirements.
- [x] Check required key IDs for every selected profile before enabling signing.
- [ ] Detect legacy/incomplete accounts and explain when the original mnemonic is required to add missing key material.
- [x] Test auto-lock/session cleanup and lock on shutdown.

## Phase 1 bridge implementation note

The current feature branch implements the Rust-side key lifecycle and versioned JSONL bridge. This does not complete LibreOffice UI onboarding or signing. PNG import and ZIPs containing PNG remain explicitly unsupported until a Rust MajikByte codec is available and cross-language consistency fixtures pass. CI and integration/security test evidence are still pending.

## Rust bridge

- [x] Specify and version the request/response contract.
- [x] Use Majik Key and Majik Signature Rust library APIs directly for key and signing operations.
- [x] Evaluate the existing `majik-key` CLI for standalone management, supported automation, diagnostics, and parity tests.
- [x] Do not invoke CLI operations that require plaintext mnemonic temp files or secret-bearing argv/environment variables.
- [x] Implement strict request validation and structured error codes.
- [x] Keep stdout machine-readable and send safe diagnostics to stderr.
- [x] Avoid shell execution and user-controlled command construction.
- [x] Keep passphrases and recovery phrases out of command-line arguments, environment variables, logs, and persistent files.
- [x] Implement protected input channel for secret material.
- [ ] Minimize secret copies and zeroize/lock secret material after use, error, cancellation, and session exit.
- [x] Use Rust file/stream APIs and bounded memory for detached Writer signing (100 GiB ceiling, 1 MiB chunks).
- [ ] Support cancellation and deterministic process cleanup.
- [ ] Add bridge protocol and security tests.

## LibreOffice extension shell and onboarding UI

- [ ] Create the Python/UNO extension structure.
- [ ] Register the Majik Signature menu and commands.
- [ ] Implement first-run gate when no usable Majik Key exists.
- [ ] Implement create wizard: setup → reveal → confirm.
- [ ] Implement import wizard: backup picker or manual phrase/account input.
- [ ] Add key account manager and active-account selector.
- [ ] Display supported key profile and account lock/readiness state.
- [x] Implement active Writer document and local file URL validation.
- [x] Reject unsaved documents and store pending edits before reading the saved file.
- [ ] Add accessible dialogs and actionable error states.
- [ ] Keep Python free of cryptographic implementation and private-key parsing.
- [ ] Avoid runtime package installation and undeclared system-Python assumptions.

## Signing

- [x] Gate signing on a selected, unlocked account.
- [x] Check selected profile's required private key IDs before starting.
- [ ] Implement protected key unlocking.
- [x] Use the default Ed25519 + ML-DSA-87 hybrid profile when key material supports it.
- [x] Sign exact saved document bytes with the V2 streaming detached-signing API.
- [x] Create an adjacent `.mjksig` sidecar without modifying the source document.
- [x] Protect existing sidecars from accidental overwrite using no-clobber commit semantics.
- [x] Recheck source identity/metadata around file processing to detect replacement races.
- [ ] Display signer and operation details without implying identity trust.

## Phase 3 — Writer detached signing MVP

- [x] Add the Rust JSONL operation for detached signing of one local file.
- [x] Enforce selected account, unlocked state, and Ed25519 + ML-DSA-87 key readiness in Rust.
- [x] Stream exact saved document bytes through the Majik Signature V2 detached batch API.
- [x] Add an adjacent .mjksig sidecar using atomic no-clobber commit semantics.
- [x] Preserve the source document and reject symlink/reparse-point sources.
- [x] Detect source file identity, size, or modification changes during signing.
- [x] Save pending Writer edits and reject unsaved, read-only, remote, and non-Writer documents.
- [x] Enable the dashboard signing action only when the selected account is hybrid-ready.
- [ ] Add live progress and in-flight cancellation to the bridge transport.
- [ ] Add a headless LibreOffice end-to-end test that drives the signing action with an unlocked test account.
- [ ] Complete interactive Writer testing on supported desktop platforms.

## Verification

- [x] Discover the adjacent <filename>.mjksig sidecar for a saved local Writer document.
- [x] Parse and structurally validate MJKSIG V2 evidence with bounded sidecar input.
- [x] Stream the exact saved document bytes through each V2 signature-record verifier (100 GiB ceiling, 1 MiB chunks).
- [x] Verify envelope policy, signature-to-revision, version-chain, and optional seal integrity.
- [x] Verify older signer records as signed revision commitments without claiming historical content verification.
- [x] Offer multi-select retained-file verification; stream and match historical digests before marking revision content verified.
- [x] Keep unmatched/missing historical revisions explicitly incomplete and report archive verification coverage.
- [x] Use the selected local Majik Key as an independent trust source only when its fingerprint and public-key set match a signer record; public keys remain usable while the account is locked.
- [x] Distinguish integrity-only, partially trusted, identity-pinned, and invalid results.
- [x] Reject unsaved/modified, remote, non-Writer, symlink/reparse-point, malformed, missing, and oversized inputs.
- [x] Keep verification read-only; never save or modify the active Writer document or sidecar.
- [x] Add Rust and Python tests for identity pinning, mismatched local account, integrity-only verification, tampering, missing/malformed sidecars, selected-sidecar recovery, symlink rejection, and no-save behavior.
- [x] Persist a separate public-only trusted-signer store with bounded/schema-validated entries and atomic no-clobber writes.
- [x] Add explicit UNO trust/untrust confirmations and allow multiple signer identities independently of the selected account.
- [x] Derive signer public keys from locked local/imported Majik Key accounts; never copy private keys, recovery phrases, or passphrases.
- [x] Keep trust entries independent from account removal and never auto-trust envelope-embedded keys.
- [x] Test trust persistence, safe metadata listing, algorithm coverage, duplicate rejection, invalid public keys, removal, and trusted-store verification.
- [ ] Add a user-supplied public-key/contact import format and integrations with external trust directories.
- [x] Verify historical multi-revision sidecars using retained prior files and bounded-memory streaming; older revisions remain commitment-only until matching original bytes are supplied.
- [x] Offer an explicit, per-verification sidecar recovery picker for moved, renamed, or incorrectly paired sidecars; verify selected paths without replacing or persisting them.
- [ ] Add a headless LibreOffice end-to-end test and interactive Writer verification tests.
- [ ] Add live progress and in-flight cancellation to the bridge transport.
- [ ] Add explicit format-handler fixtures for ODT and DOCX; expand only after compatibility tests.

## Document module coverage

- [ ] Writer: ODT and DOCX representative fixtures.
- [ ] Calc: ODS and XLSX representative fixtures.
- [ ] Impress: ODP and PPTX representative fixtures.
- [ ] Decide whether Draw is in scope.
- [ ] Publish only formats and workflows supported by actual tests.

## Packaging and quality

- [ ] Build valid `.oxt` with `description.xml` and `META-INF/manifest.xml`.
- [ ] Validate menu/configuration registration files.
- [ ] Decide multi-platform bundle vs per-platform package strategy.
- [ ] Build native Rust helpers reproducibly for declared targets.
- [ ] Test install, update, disable, enable, and uninstall with Extension Manager/`unopkg`.
- [x] Add Python document-adapter unit tests and Rust detached-signing/verification tests.
- [ ] Add key import, backup codec, MJKKEY, and TypeScript/Rust interoperability tests.
- [ ] Add LibreOffice headless/UNO integration tests.
- [ ] Add cross-platform CI and supported-version matrix.
- [ ] Test large documents, cancellation, read-only paths, missing files, permission errors, and concurrent operations.
- [ ] Review accessibility and localization.
- [ ] Run dependency and license audits.
- [ ] Verify no secrets, private keys, real customer documents, or generated local artifacts are committed.

## Release and official catalog

- [ ] Finalize user documentation and troubleshooting.
- [ ] Finalize key recovery, privacy, and security documentation.
- [ ] Prepare changelog, version, checksums, and release provenance.
- [ ] Prepare catalog title, categories, summary, and full description.
- [ ] Prepare contact, homepage, documentation, source, and issue-tracker URLs.
- [ ] Prepare logo and screenshots.
- [ ] Confirm license selection and compatibility claims with current catalog rules.
- [ ] Upload `.oxt` file(s) and verify download links.
- [ ] Submit for catalog review.
- [ ] Address review feedback and confirm public listing.

## Initial scaffold PR acceptance

- [ ] README describes the project accurately as pre-alpha.
- [ ] Masterplan covers architecture, key onboarding, security boundaries, phases, and release gates.
- [ ] Checklist is actionable and does not imply unimplemented work is complete.
- [ ] Key onboarding documentation distinguishes recovery backups from encrypted account files.
- [ ] Architecture and catalog-publishing documentation are present.
- [ ] Contribution, security, and PR guidance are present.
- [ ] No cryptographic implementation or unsupported compatibility claims are introduced.


## Native UNO shell

- [x] Add LibreOffice Python protocol-handler component.
- [x] Register Majik Signature menu commands for Writer, Calc, and Impress.
- [x] Add a native UNO dashboard with the Majik Signature palette.
- [x] Request Fira Sans through UNO FontDescriptor with host font fallback.
- [x] Enable Sign Document only for an unlocked hybrid-ready account; enable Verify Document only for a saved, unchanged local Writer document.
- [ ] Validate Addons.xcu registration and dialogs in real LibreOffice installations.
- [x] Connect the persistent Rust bridge process and expose live account state in the UNO source (platform binary staging is tracked under packaging).
- [x] Implement native create, direct phrase restore, supported file import, select, unlock, and lock dialogs.
- [ ] Add automated headless LibreOffice installation/smoke tests.


## Phase 2 — Rust bridge and UNO account UI integration

- [x] Resolve and launch only the platform-specific bridge bundled inside the extension package; do not fall back to PATH.
- [x] Keep one JSONL process alive per LibreOffice Python runtime so unlocked account state persists across dialogs.
- [x] Send protocol requests through stdin/stdout with no shell or secret-bearing argv/environment values.
- [x] Add a bounded response reader, request correlation, capability handshake, timeout, and structured error handling.
- [x] Send shutdown on Python runtime exit so the Rust store locks accounts.
- [x] Show live selected-account, lock, and default-hybrid readiness status in the dashboard.
- [x] Add create-new-key flow with 12/24-word selection and three-word recovery confirmation.
- [x] Add direct phrase restoration, file import, account selection, unlock, and lock flows.
- [ ] Stage release bridge binaries at bridge/bin/<os>-<arch>/ for declared targets.
- [ ] Build and install a real .oxt in headless/interactive LibreOffice smoke tests.
- [ ] Validate UI accessibility, font fallback, and platform-specific file picker behavior.



## Phase 3 — OXT packaging and installation

- [x] Add a standard-library package builder for the extension plus one platform-matched Rust executable.
- [x] Validate the OXT archive, XML manifest references, extension identifier, duplicate/path traversal entries, native binary presence, and Unix executable permissions.
- [x] Generate one Cargo.lock per workflow run and reuse it for every platform build.
- [x] Add Linux x86-64, Windows x86-64, and macOS arm64 OXT build targets.
- [x] Add OXT SHA-256 sidecar generation.
- [x] Add a local Windows PowerShell build script and step-by-step build/install guide.
- [x] Add a headless LibreOffice installation and UNO protocol-handler lookup smoke test on Linux.
- [x] Obtain a green multi-platform package workflow run (PR #5 baseline).
- [ ] Verify Writer/Calc/Impress menus and dialogs in interactive LibreOffice on supported desktop OSes.
- [ ] Commit the generated Cargo.lock before producing any tagged/reproducible release build.
- [ ] Confirm binary redistribution notices and target OS compatibility requirements.

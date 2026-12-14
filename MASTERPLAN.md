# Majik Signature for LibreOffice — Masterplan

**Status:** Phase 2 Rust bridge and UNO account-management integration / pre-alpha  
**Repository:** [Majikah/majik-signature-libre-office](https://github.com/Majikah/majik-signature-libre-office)  
**Distribution goal:** Installable LibreOffice `.oxt` package and a listing in the official LibreOffice Extensions catalog.

This document is the project roadmap and the source of truth for scope and release gates. Update it when an architectural decision changes.

## 1. Vision

Allow LibreOffice users to sign and verify office documents with Majik Signature directly from the application, without requiring users to understand the cryptographic command line.

The extension should feel native to LibreOffice while retaining the protocol behavior, key handling, and cryptographic implementation of the existing Majikah SDKs.

The long-term target includes **Writer, Calc, and Impress**, with an installable and maintainable extension package that can be submitted to the official LibreOffice Extensions catalog.

A catalog listing is an independent extension listing. It must not be represented as inclusion in LibreOffice core software or endorsement by The Document Foundation.

## 2. Product and engineering principles

1. **Reuse, do not re-port.** Rust Majik Signature and Majik Key are the primary implementation dependencies. Python/UNO is an integration adapter, not a new cryptographic implementation.
2. **Keep the UNO layer thin.** It owns menus, dialogs, active-document state, and user feedback. It must not implement signature algorithms, key derivation, hashing, mnemonic derivation, backup decoding, or envelope parsing.
3. **Key onboarding comes first.** Users must be able to create, restore, select, inspect, unlock, and lock Majik Key accounts before signing is offered.
4. **Distinguish key formats by meaning.** Mnemonic backup JSON and encrypted account JSON are different data types with different recovery and passphrase semantics.
5. **Sign saved bytes.** The extension must ensure the current document is saved, then sign the exact bytes on disk. A visual representation, clipboard export, or unsaved in-memory view is not a substitute for the original file.
6. **Detached by default.** The first release creates a separate .mjksig artifact and leaves the source document unchanged. Embedded signatures and format-specific modification are future work.
7. **Separate integrity from identity.** A cryptographically valid envelope does not independently prove a real-world identity. Verification must support caller-supplied trusted signer public keys and clearly distinguish unpinned integrity checks from identity-pinned verification.
8. **Local-first.** Signing and verification should work locally. No document upload, telemetry, or network call is required for core operations.
9. **No secret leakage.** Never pass passphrases or recovery phrases as command-line arguments, environment variables, document metadata, logs, crash details, or persistent UNO configuration. Do not create plaintext temporary key files.
10. **Safe process execution.** Invoke a local bridge with a fixed executable path and argument array; never construct shell commands from document paths or user input. Validate paths and handle symlinks, replacement races, cancellation, and process failures.
11. **Bounded memory and zeroization.** Use Rust SDK file/stream APIs where available. Minimize secret copies and lock/clear secret material after use and on cancellation.
12. **Reproducible distribution.** Build the .oxt and native bridge from source, version them together, record checksums, and test installation and removal.

## 3. Target architecture

```text
┌──────────────────────────────────────────────────────┐
│ LibreOffice Writer / Calc / Impress                  │
│ Active document, save state, document URL, UI events │
└──────────────────────────┬───────────────────────────┘
                           │ UNO
┌──────────────────────────▼───────────────────────────┐
│ Python extension adapter                             │
│ Menu/actions · dialogs · validation · progress       │
│ No cryptographic operations or private-key parsing  │
└──────────────────────────┬───────────────────────────┘
                           │ local structured IPC
┌──────────────────────────▼───────────────────────────┐
│ Rust bridge / host executable                         │
│ Request validation · key unlock boundary · file I/O  │
│ Stable JSON request/response contract                 │
└──────────────────────────┬───────────────────────────┘
                           │ Rust API
┌──────────────────────────▼───────────────────────────┐
│ majik-signature + majik-key Rust crates               │
│ Protocol V2 · signature/hash registries · streaming  │
│ detached .mjksig · trusted-signer verification        │
└──────────────────────────────────────────────────────┘
```

The bridge is a local helper process, not a remote service. The initial implementation should evaluate whether the existing `mjksig` CLI can meet the IPC and secret-handling requirements or whether a dedicated, narrowly scoped bridge executable is needed. Do not assume the current interactive CLI is automatically suitable for UNO subprocess use.


### Key onboarding and account lifecycle

The extension must provide a first-run gate. If no usable Majik Key exists, guide the user to create or import one before enabling Sign. Reuse the existing desktop/web onboarding behavior rather than creating a separate, inconsistent flow.

**Create/recover flow:** setup (label and new passphrase) → reveal (12/24-word phrase and language) → confirm (random-word challenge) → derive account → persist encrypted account data. Direct entry of an existing 12/24-word phrase uses the same validation/derivation path but must never display the phrase as a generated secret.

**Import sources and semantics:**

| Source | Contents | Required behavior |
| --- | --- | --- |
| Direct 12/24-word phrase | BIP-39 root recovery secret | Validate and derive a new encrypted local vault using a new passphrase. |
| PNG backup | MajikByte-encoded mnemonic backup | Decode using a compatible Rust codec, validate, and derive a new encrypted vault. |
| Mnemonic backup JSON | Plaintext recovery words and metadata | Validate backup schema and derive a new encrypted vault using a new passphrase. |
| Encrypted account JSON | Account snapshot with encrypted private-key material | Load existing account and unlock using its existing passphrase. |
| .mjkkey account | Portable binary account container with existing encrypted data | Validate, load locked, and unlock with its existing passphrase. |
| ZIP recovery backup | Desktop-compatible archive with JSON, PNG, and recovery instructions | Bound and validate archive; verify JSON/PNG identity agreement when both payloads exist. |

Do not classify JSON by extension alone. A mnemonic backup JSON and encrypted account JSON are different schemas and must route through different import paths. Recovery backups create a fresh encrypted vault; account containers preserve the existing account identity and encrypted private-key blobs.

**PNG compatibility gate:** the TypeScript Majik Key implementation supports MajikByte PNG backups. The Rust crate currently provides a host-provided PngCodec trait but does not bundle the codec; the Rust CLI documents PNG import as unsupported. Implement or adopt a compatible Rust codec and cross-language fixtures before advertising PNG support. Do not substitute a generic PNG decoder or invent a new container.

**CLI decision:** use Rust Majik Key library APIs directly from the Rust bridge for UI-driven create/import/unlock operations. The existing majik-key CLI remains useful for standalone workflows, diagnostics, and parity tests. Do not invoke it through temporary plaintext mnemonic files or secret-bearing environment variables simply to automate the UI.

**Signing readiness:** the default hybrid Majik Signature profile requires Ed25519 and ML-DSA-87 private material. Check the selected account is unlocked and contains the exact required key IDs before enabling signing. Older/incomplete accounts may need the original mnemonic and current passphrase to add missing keys; encrypted account files alone cannot recreate seed-derived missing keys.

### Architectural decisions to resolve before implementation

| Decision | Required investigation | Exit criterion |
| --- | --- | --- |
| Bridge protocol | Existing CLI vs dedicated Rust host; JSON over stdin/stdout vs another local IPC mechanism | Versioned contract, no shell, no secret in argv/env/logs, bounded file processing |
| Key storage/import | Encrypted account store vs retained source paths; create/restore paths and schema detection | Encrypted-at-rest storage, multi-account behavior, and format-specific passphrase flow tested |
| Key unlocking | Protected passphrase entry and in-memory lock/unlock lifecycle | No plaintext key export or persistent passphrase storage; cancellation and cleanup tested |
| PNG backup codec | Compatible MajikByte Rust PngCodec implementation | TypeScript-generated backup fixtures pass Rust interoperability tests |
| ZIP backup handling | Bounded import and JSON/PNG consistency validation | Size, entry, compression, duplicate-name, and mismatch tests pass |
| Binary distribution | One multi-platform `.oxt`, platform-specific `.oxt` builds, or catalog release files per OS | Clean install and correct binary selection on every declared platform |
| LibreOffice Python runtime | Supported LibreOffice releases and their bundled Python/UNO behavior | A documented minimum version and repeatable tests |
| Catalog license and workflow | Current Extension Center terms, accepted license choices, account and submission flow | License confirmed and current submission process recorded |
| Format coverage | Actual Rust SDK handlers and document fixtures | Explicit tested list; no unsupported-format claims |

## 4. User-facing experience

### Initial menu

Add a **Majik Signature** menu, with commands such as:

- **Sign Document** — sign the currently saved document and create a detached sidecar.
- **Verify Document** — select or discover a detached `.mjksig` sidecar and verify it against the document.
- **Signature Details** — inspect signer records, protocol version, algorithm identifiers, hash identifier, timestamp metadata, and verification outcome.
- **Accounts / Manage Keys** — create, import, select, unlock, lock, and remove local Majik Key accounts.
- **Settings** — configure safe defaults, sidecar location, and trusted signer sources.

The exact menu placement and dialog behavior should be tested against LibreOffice UI conventions and keyboard accessibility.

### First-run key onboarding

When no usable account exists, guide the user through **Create New Key** or **Import Existing Key**. Reuse the same create/import flow from the account manager. Do not allow an empty or unsupported key state to surface later as a confusing signing error.

### Signing flow

1. Detect the active document and its URL. Reject unsupported or unsaved locations with a clear save-first prompt.
2. Ask LibreOffice to save pending changes and confirm the save completed.
3. Obtain a stable filesystem path and verify that the source is a regular file.
4. Let the user select a Majik Key and signing profile. Use the SDK's default hybrid profile unless the selected key/profile explicitly supports another registered combination.
5. Unlock the key through a protected input channel. Do not put secrets in process arguments or environment variables.
6. Ask the Rust bridge to sign the exact saved file bytes using the detached signing API.
7. Write the `.mjksig` sidecar safely without overwriting an existing artifact unless the user explicitly approves.
8. Report the output path and signing result. Do not modify the original document.

### Verification flow

1. Resolve the original document and its detached signature artifact.
2. Select a trusted signer source or use a clearly labeled integrity-only verification mode.
3. Verify the exact current document bytes against the detached envelope.
4. Show distinct outcomes: invalid/tampered, cryptographically valid with a trusted signer match, or cryptographically valid but signer identity not independently pinned.
5. Display relevant metadata without treating self-reported names, timestamps, or embedded public keys as a trust anchor.

## 5. Scope

### Initial release

- LibreOffice Writer integration first.
- Detached signing and detached verification.
- Local Rust bridge using the existing Majik Signature Rust SDK.
- Majik Key first-run onboarding, local account manager, and protected unlock/lock flow.
- Direct 12/24-word phrase creation/recovery; mnemonic backup JSON and ZIP; encrypted account JSON and .mjkkey restore.
- Rust-compatible MajikByte PNG codec and cross-language tests, or an explicit release gate if not delivered.
- Account capability checks for the default Ed25519 + ML-DSA-87 hybrid signature profile.
- Clear trust-state and failure UX.
- `.oxt` packaging, install/update/uninstall tests, and release documentation.
- Supported operating systems and LibreOffice versions declared from actual test results.

### Follow-on releases

- Calc and Impress commands using the same document adapter and bridge contract.
- Multi-signer workflows and supported signing policies.
- Trusted timestamp display and supported timestamp workflows.
- Signing profiles and configurable trusted signer sources.
- Localized interface, accessibility improvements, and richer diagnostics.
- Format-specific embedded signatures only after separate interoperability design and testing.

### Explicit non-goals for the first release

- A new cryptographic language port.
- A new signature protocol or envelope format.
- Reimplementation of Majik Key or signature algorithms in Python.
- Automatic upload of documents or keys to Majikah services.
- Claiming compatibility with LibreOffice's native X.509/XML digital-signature panel.
- Modifying source documents by default.
- Guaranteeing that every format opened by LibreOffice is supported by a dedicated SDK format handler.

## 6. Delivery phases and gates

### Phase 0 — Repository and requirements

- Establish architecture, security principles, contribution workflow, and project-wide checklist.
- Inventory Majik Key create/import/unlock/backup APIs, Majik Signature APIs, and both CLIs.
- Review existing Majik Signature Desktop and Majikah Solutions onboarding flows as UX references.
- Confirm current official catalog license and submission requirements.
- Define initial operating-system and LibreOffice test targets.

**Gate:** approved architecture notes, key-source compatibility matrix, dependency inventory, and explicit unresolved decisions.

### Phase 1 — Majik Key lifecycle and Rust bridge proof of concept

**Current implementation on feat/rust-bridge-key-lifecycle:** a Rust JSONL process, versioned request/response model, direct Majik Key API integration, phrase generation and account creation, mnemonic backup JSON and JSON-only ZIP recovery, encrypted account JSON and MJKKEY import, local encrypted persistence, account list/select/lock/unlock/export/remove, and Ed25519 + ML-DSA-87 readiness reporting. The MajikByte PNG codec, GUI/UNO integration, signing commands, cancellation, and OS credential-store integration remain outstanding. The branch CI workflow must pass before merging this phase.

- Build a local Rust bridge around the existing Majik Key and Majik Signature crates.
- Support create/restore from direct 12/24-word mnemonics with a new vault passphrase.
- Support mnemonic backup JSON and ZIP restore.
- Support encrypted account JSON and portable .mjkkey loading and unlock using the existing passphrase.
- Implement or adopt a MajikByte-compatible Rust PngCodec and TypeScript/Rust interoperability tests.
- Validate required signing key IDs and report missing key material.
- Implement account metadata, list/select, lock/unlock, and safe encrypted persistence.
- Prototype versioned IPC, structured errors, cancellation, and bounded file processing.
- Keep secrets out of argv, environment variables, logs, and temporary plaintext files; zeroize temporary secret buffers.

**Gate:** an integration harness creates/imports every declared key source, unlocks the account, confirms signing-key availability, locks it again, and passes negative/security tests. PNG is not considered supported until cross-language fixtures pass.

### Phase 2 — LibreOffice extension shell and onboarding UI

- Implement Python/UNO entry points and command registration.
- Add the Majik Signature menu and accessible dialogs.
- Implement first-run onboarding gate and account manager.
- Implement create wizard (setup → reveal → confirm).
- Implement import wizard for direct phrase, PNG, mnemonic JSON, encrypted JSON, .mjkkey, and ZIP backup.
- Add account picker, key availability, and lock-state display.
- Build a minimal valid .oxt with description.xml, META-INF/manifest.xml, and required UNO configuration.
- Validate install, disable/enable, update, and removal.

**Gate:** clean installation in a supported LibreOffice build; create/import flows work through a mocked bridge and display correct key state.

### Phase 3 — Writer signing MVP

- Handle save prompts, URL/path validation, and unsaved documents.
- Connect key selection and the Rust signing bridge.
- Create detached `.mjksig` sidecars with overwrite protection.
- Report progress, cancellation, success, and actionable errors.
- Verify source document bytes remain unchanged.

**Gate:** end-to-end Writer workflow signs a fixture and produces an independently verifiable sidecar.

### Phase 4 — Verification and trust UX

- Add detached verification and signer pinning.
- Display metadata and distinguish integrity-only from identity-pinned results.
- Test tampered documents, swapped sidecars, wrong trusted keys, malformed envelopes, and unsupported versions.
- Ensure metadata inspection is never presented as cryptographic verification.

**Gate:** security-focused verification test suite passes and the UI does not overstate identity or trust.

### Phase 5 — Calc and Impress

- Add Calc and Impress document adapters.
- Reuse the same bridge request contract and signature format.
- Test representative ODS/XLSX and ODP/PPTX files, save behavior, and sidecar workflows.
- Add Draw support only after an explicit scope decision.

**Gate:** each declared module passes the same signing and verification acceptance tests.

### Phase 6 — Product hardening

- Improve accessibility, keyboard navigation, localization, and error handling.
- Add cancellation and progress reporting for large files.
- Test document replacement races, permissions, symlinks, path edge cases, interrupted operations, and concurrent invocation.
- Add privacy and security documentation.

**Gate:** complete threat-model review and no unresolved high-severity security defects.

### Phase 7 — Packaging, compatibility, and CI

- Build reproducible `.oxt` artifacts.
- Finalize native bridge packaging for supported operating systems and CPU architectures.
- Validate package metadata and manifest entries.
- Test with `unopkg` and the LibreOffice Extension Manager.
- Automate Python tests, Rust tests, package validation, and integration tests across the declared matrix.
- Generate checksums and release provenance.

**Gate:** clean install/use/update/uninstall on every platform and LibreOffice version claimed in release metadata.

### Phase 8 — Public release and official catalog submission

- Review Apache-2.0 and third-party dependency notices against current catalog requirements.
- Prepare project title, categories, summary, full description, contact, homepage, docs, source repository, issue tracker, logo, and screenshots.
- Prepare release version, release summary, changelog, license, tested compatibility, and platform-specific download files.
- Publish release assets and verify checksums/download links.
- Submit the project/release to the official LibreOffice Extensions catalog.
- Respond to catalog review feedback and update the compatibility declaration.

**Gate:** public release artifacts are reproducible, installable, documented, and accepted for catalog publication.

## 7. Definition of done for a public release

A release is not complete merely because the Rust SDK can sign a file. It must satisfy all of the following:

- The installable `.oxt` passes package validation and installs through the Extension Manager.
- The extension identifies unsupported LibreOffice/platform combinations instead of failing unpredictably.
- Key onboarding supports every advertised source format and validates it by content/schema.
- Imported and newly created accounts remain encrypted at rest.
- Signing is disabled until an unlocked account contains the required private signing keys.
- Writer signing uses the exact saved file bytes and preserves the original file.
- Verification supports independently trusted signer keys and communicates trust limitations.
- Secrets and private keys do not appear in arguments, environment variables, configuration, logs, temporary files, or documents.
- Large-file operations are bounded, cancellable where practical, and return actionable outcomes.
- Unit, bridge, integration, tampering, and installation tests pass.
- Third-party notices, license, documentation, changelog, checksums, and release metadata are included.
- Every advertised OS, LibreOffice version, and document format has test evidence.
- Catalog submission details are checked against the current official process.

## 8. Upstream dependency policy

- Keep Rust SDK dependencies explicit and pinned through Cargo lockfiles for application builds.
- Prefer released SDK versions for public release; use temporary Git dependencies only during coordinated development.
- Track TypeScript/Rust protocol and key-format compatibility, but do not duplicate TypeScript implementation code in this repository.
- Upgrade Majik Signature and Majik Key dependencies deliberately, with protocol and interoperability tests.
- Do not copy cryptographic logic into Python.

## 9. Project references

- [LibreOffice Extensions catalog](https://extensions.libreoffice.org/)
- [LibreOffice Extension Manager help](https://help.libreoffice.org/latest/en-US/text/shared/01/packagemanager.html)
- [LibreOffice SDK documentation](https://api.libreoffice.org/)
- [Majik Signature Rust SDK](https://github.com/Majikah/majik-signature-rs)
- [Majik Signature TypeScript SDK](https://github.com/Majikah/majik-signature)
- [Majik Key Rust SDK](https://github.com/Majikah/majik-key-rs)
- [Majik Key TypeScript SDK](https://github.com/Majikah/majik-key)
- [Majik Signature Desktop onboarding](https://github.com/Majikah/majik-signature-desktop)
- [Majikah Solutions onboarding](https://github.com/jedlsf/majikah-solutions)
- [Key onboarding details](./docs/KEY_ONBOARDING.md)
- [Official catalog publishing notes](./docs/OFFICIAL_PUBLISHING.md)


## Current Phase 2 implementation note

The native UNO shell contributes a Majik Signature menu and branded dashboard using the desktop palette (#EA7F05, #F8EEE2, #F2E0CB) and Fira Sans as a best-effort host font request. The Python UNO client connects to a persistent Rust key-lifecycle process and provides account create/import/select/unlock/lock screens. Platform-specific native binaries are packaged into OXTs by the merged target matrix. Writer detached signing and revision-aware detached verification are implemented; historical files are optionally supplied by the user and streamed against the signed revision chain, while the sidecar itself does not embed prior document bytes. Verification separates cryptographic integrity from identity pinned to the selected account or persistent trusted-signer store. See docs/UNO_SHELL.md, docs/BRANDING_AND_UI.md, docs/BRIDGE_INTEGRATION.md, and docs/WRITER_VERIFICATION.md.


## Current Phase 2 bridge-integration implementation note

The UNO source launches one persistent, fixed-path Rust bridge process per LibreOffice Python runtime. Requests use versioned JSONL over stdin/stdout, no shell, and no secret-bearing command-line arguments. The native account manager supports account listing/selection, unlock/lock, new 12/24-word phrase creation with a three-word confirmation challenge, direct phrase restoration, and supported file imports. The bridge exposes Writer detached-signing, latest-document and historical-commitment verification, archive-assisted historical verification, and a persistent public-only trusted-signer manager. Verification streams the exact saved local document and selected historical files, checks envelope policy/revision/version-chain/seal integrity, and uses the selected local Majik Key or an explicitly pinned trust-store entry only when signer identity and public-key coverage match. Embedded public keys are labeled integrity-only and do not establish identity. The Python layer validates and saves active Writer documents for signing, and requires unchanged saved Writer state for verification; it contains no cryptographic implementation. Secret buffers are minimized and mutable request/response transport buffers are overwritten where possible; Python cannot guarantee zeroization of all immutable string/parser copies. The expected packaged helper path is `bridge/bin/<os>-<arch>/majik-signature-office-bridge[.exe]`. PNG imports remain unsupported.


## Current Phase 3 packaging implementation note

A standard-library OXT packager and GitHub Actions target matrix are merged. The matrix builds and tests the Rust bridge from one shared generated Cargo.lock per workflow run, then packages Linux x86-64, Windows x86-64, and macOS arm64 OXTs with their matching bridge executable. Linux installs the OXT using unopkg and resolves the registered UNO protocol handler against a live headless LibreOffice Writer instance. The packaging PR's target matrix and Linux installation/dispatch smoke test passed. The generated lockfile is still shared as a workflow artifact rather than committed; commit a reviewed Cargo.lock before a tagged/reproducible release. See docs/OXT_PACKAGING.md.


## Current Phase 3 — Writer detached signing implementation note

The Writer detached-signing MVP adds a guarded Sign Document dashboard action and a versioned Rust JSONL operation. The UI enables signing only for the selected, unlocked account with both default hybrid private keys. The Python/UNO adapter requires a saved local Writer document, stores pending edits, and rejects remote, read-only, unsaved, or non-Writer documents. Rust independently rejects non-regular and final-component symlink/reparse-point sources, enforces a 100 GiB cap, and streams the exact saved bytes through the Majik Signature V2 detached batch API with 1 MiB chunks. It checks source identity/size/modification metadata before committing an adjacent .mjksig sidecar with atomic no-clobber semantics. Rust tests independently verify the sidecar and confirm the original file remains unchanged. Live progress, in-flight cancellation, Calc/Impress, a headless LibreOffice signing path, and interactive GUI testing remain follow-on gates. See docs/WRITER_SIGNING.md.


## Current Phase 4 — Writer detached verification implementation note

The Writer verification MVP adds a versioned Rust JSONL operation that discovers the adjacent <filename>.mjksig sidecar and streams the saved local Writer document through each V2 signature-record verifier. The sidecar is size-limited; the document is bounded at 100 GiB and read in 1 MiB chunks. The Rust bridge checks envelope structure, signer/algorithm policy integrity, signature-to-revision integrity, version-chain integrity, and a present seal. Earlier signer records are checked as commitments against the hash-linked revision chain. When the user selects retained prior document files, the bridge streams them through the required hash algorithms, matches their digests to historical revision entries, and verifies the associated signature records. The envelope does not contain historical document bytes.

The trust model separates cryptographic integrity from signer identity. The selected local Majik Key is used as a caller trust source only when the signer fingerprint and algorithm-indexed public-key set match. Otherwise the verifier may use the envelope's public keys for integrity-only verification, which is explicitly not an identity assertion. The UNO adapter requires a saved, unchanged local Writer document and never saves or modifies it during verification. Read-only documents may be verified.

The persistent trusted-signer manager is now implemented as a separate public-only store. Users explicitly pin signers from local/imported Majik Key accounts; the selected account and multiple stored signer entries can independently establish signer trust, and embedded keys remain integrity-only. Remaining follow-up gates are sidecar selection/recovery for moved or swapped files, historical revision archive verification, progress/cancellation, a headless LibreOffice end-to-end verification test, interactive Writer testing, and actual format fixtures. A portable public-key/contact import format and enterprise trust-directory integration remain future work. See docs/WRITER_VERIFICATION.md.

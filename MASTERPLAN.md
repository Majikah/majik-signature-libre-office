# Majik Signature for LibreOffice — Masterplan

**Status:** Integrated 1.0.0 implementation baseline; release and distribution hardening remain  
**Source version:** `extension/description.xml` declares 1.0.0  
**Primary platforms in the initial release pipeline:** Windows x86-64 and Linux x86-64  
**Distribution goal:** one universal LibreOffice `.oxt` containing the platform-native bridge executables, followed by an independently reviewed third-party catalog listing.

This document describes the current source implementation and its intended direction. The operational gate list is [CHECKLIST.md](./CHECKLIST.md), and the release operator instructions are in [RELEASE_GUIDE.MD](./RELEASE_GUIDE.MD).

## 1. Product boundary

Majik Signature for LibreOffice brings local-first detached document signing, multi-signer collection, sealing, and verification into LibreOffice through native UNO controls and a local Rust bridge.

The integration signs exact saved document bytes. It does not parse Writer, Calc, Impress, or Draw internals and does not create embedded ODF/OOXML signatures. It creates detached `.mjksig` signature evidence associated with the exact file bytes. New signing produces a byte-identical `Signed_` document copy and a separate sidecar; it does not overwrite the original source.

The adapter recognizes Writer, Calc, Impress, and Draw. Installed interactive signing and verification have been confirmed by the project owner in Writer and Calc. Impress and Draw remain release-validation gates. Math and other modules are outside the supported scope.

A catalog listing would be a third-party extension listing. It must not be represented as inclusion in LibreOffice core, certification, or endorsement by The Document Foundation.

## 2. User workflows

### Signing

The four-stage wizard is **Choose → Configure → Review → Sign**. It handles a saved local document, profile selection, optional expiry, and optional expected signer selection. An unsaved document requires explicit confirmation and completion of the native Save As flow before the wizard begins.

A new signature creates a non-overwriting `Signed_` copy and adjacent `.mjksig` sidecar. Expected signers receive the exact document bytes and current sidecar. Each authorized signer appends to that sidecar; the issuer's initial signer policy and algorithm set remain fixed. With no additional expected signers, the envelope uses an open signer policy.

Only the original issuer can seal the envelope, and only after all expected signers have completed. Sealing creates a separate sidecar and preserves the unsealed evidence.

### Verification

Verification requires a saved local document with no unsaved edits. It can use the adjacent sidecar or a user-selected alternate sidecar. The user selects one identity mode: TOFU (embedded envelope keys), one local Majik Key account, or one trusted Majik Contact.

Integrity and identity trust are separate. TOFU verifies cryptographic signatures using embedded keys; it does not independently authenticate the key owner. Historical revision signatures are commitment-only until the corresponding earlier document files are supplied for archive-assisted verification.

### Key and contact management

The local account manager supports guided creation, recovery phrase setup/confirmation, supported key-file imports, account selection, rename, unlock, lock, export, and removal. The contact manager accepts validated Majik Contact JSON and MajikBytes PNG contact cards. Contacts are public verification identities; they do not contain private signing keys.

## 3. Signing profiles

The Rust bridge obtains the available signing algorithms and presets from the Majik Signature registry. The recommended default is Hybrid Standard.

| Preset | Selected signature algorithms |
| --- | --- |
| Hybrid Standard | Ed25519 + ML-DSA-87 |
| Hybrid Light | Ed25519 + ML-DSA-44 |
| PQ Hybrid Compact | ML-DSA-87 + SLH-DSA-SHA2-128S |
| Maximum Post-Quantum | ML-DSA-87 + SLH-DSA-SHAKE-256S |
| Custom | Supported signing algorithms selected by the user; at least one PQ algorithm is required |

For account provisioning, Ed25519 and ML-DSA-87 remain core keys in every setup. Presets add further keys when needed, and Custom allows additional supported post-quantum signing keys. The actual new-envelope signing request carries the selected algorithm IDs; the bridge independently validates each ID and its handler before signing.

A contact is available as an expected signer only when its public key set contains every algorithm required by the selected profile. Continuing an existing envelope cannot change the original algorithms or expected-signer allowlist.

## 4. Architecture

The system has three principal layers:

1. **LibreOffice Python/UNO adapter** — menu registration, document-service checks, local-file preflight, native dialogs, account/contact UI, and JSONL client lifecycle.
2. **Local Rust bridge** — request validation, key lifecycle, SQLCipher storage, imports/exports, detached signing, envelope append/seal, verification, and revision-history checks.
3. **Upstream Majik Rust crates** — Majik Key, Majik Contact, and Majik Signature cryptographic and identity primitives.

The bridge is a local child process. It exchanges versioned JSON Lines through stdin/stdout, keeps stdout reserved for protocol responses, writes diagnostics to stderr, and opens no network listener. Secrets are sent in request bodies rather than command-line arguments or environment variables.

The bridge currently depends on Majik Key 1.4.0, Majik Contact 1.0.0, and Majik Signature 2.3.0. The bridge crate version remains independently versioned from the LibreOffice extension descriptor.

See [Architecture](docs/ARCHITECTURE.md), [Bridge Protocol](docs/BRIDGE_PROTOCOL.md), and [Bridge Integration](docs/BRIDGE_INTEGRATION.md).

## 5. Account storage and portability

Accounts, contacts, and application state share a SQLCipher-encrypted SQLite database in the user's local application-data directory. Account records are canonical passphrase-protected MJKKEY binary blobs. Contacts are validated public-only Majik Contact records.

The database key is derived from the OS machine identifier using SHA-256 and an application-specific domain. The identifier is not a secret; this mechanism is machine-bound at-rest encryption, not protection against a local attacker who can read the identifier. A machine-ID change can make the local database inaccessible. OS credential-store integration is not yet implemented.

The UI supports individual MJKKEY account export, individual contact JSON export, and ZIP export of all data, keys only, or contacts only. The ZIP is not password-encrypted. MJKKEY entries retain their existing account passphrase protection; contact JSON contains public identity data. Users should export before device migration or OS reinstallation.

## 6. Security and trust model

- Documents are processed locally; there is no remote document-upload path in this integration.
- Rust owns key derivation, validation, account encryption, key operations, and signature operations. Python/UNO is a UI and adapter layer.
- Secret bridge values use zeroizing wrappers/buffers where supported; raw protocol buffers are cleared after processing where practical.
- Database access fails closed on wrong keys, corrupt files, and unsupported newer schema. There is no plaintext SQLite fallback.
- Paths and regular-file types are validated; symlinks/reparse points and file mutation races are rejected for signing and verification.
- New sidecars and exports use atomic no-overwrite writes. Explicit append updates only the selected sidecar after rechecks.
- TOFU is not independent real-world identity authentication.
- Timestamps are local system-clock values, not TSA/RFC 3161 attestations.
- Removing a database row or deleting an export does not promise forensic erasure.
- Bulk ZIP archives are not password-encrypted.

The project is not a legal notarization service and does not make legal-validity determinations.

## 7. Native UI

The extension uses native UNO controls rather than a webview. Shared button, dropdown, list, text, field/value, and wizard-shell helpers standardize controls and layout. Host appearance settings are read through LibreOffice style settings; dialog bounds and typography adapt to the available work area.

Signing, sealing, and verification result panels use a common summary style with technical details collapsed by default. Relative timestamps have an absolute local-date tooltip. Source-level and static UI tests do not replace interactive checks for screen readers, keyboard traversal, high DPI, high contrast, small work areas, and platform-specific rendering.

See [Branding and Native UI](docs/BRANDING_AND_UI.md) and the source-audit notes under `.better-design/`.

## 8. Build and release model

The repository provides native bridge build scripts and one universal OXT packager. The initial automated release path builds Windows x86-64 and Linux x86-64 bridge binaries on native runners, packages the shared extension once, produces checksums and an SPDX SBOM, and signs the release bundle with a Majik Key configured through a protected GitHub Environment.

The packager recognizes macOS Apple Silicon when a matching bridge binary is staged, but macOS is not in the initial automatic release target. Do not claim macOS support based only on a target identifier or build script.

Current development CI:
- Python/UNO unit and shell checks: Ubuntu and Windows.
- Rust bridge formatting/tests/Clippy/release build: Windows only.
- TypeScript release-tooling type-check: Ubuntu.
- Installed LibreOffice GUI testing and integration scripts: not currently executed by CI.

The extension descriptor declares 1.0.0. That metadata is not proof of a published OXT, completed platform validation, or catalog acceptance. See [Release Readiness](docs/RELEASE_READINESS.md) before distribution.

## 9. Remaining priorities

1. Complete clean-profile installation, update, disable/enable, and uninstall testing on Windows x64 and Linux x64 using the exact candidate universal OXT.
2. Record the exact OS, LibreOffice build, extension version, source commit, OXT SHA-256, and workflow evidence for Writer and Calc.
3. Complete Impress and Draw installed validation or exclude them from release-validated compatibility claims.
4. Expand CI to run the existing integration harnesses against an isolated LibreOffice instance and add a Linux Rust runner where feasible.
5. Finish screen-reader, keyboard, high-DPI, small-work-area, high-contrast, and localization passes.
6. Add Majik Key PNG recovery support only with a compatible Rust codec and TypeScript/Rust fixtures.
7. Evaluate OS credential-store protection for the SQLCipher key and provide safe machine-migration guidance.
8. Add progress and cancellation to long-running document operations.
9. Complete dependency-license review, public release provenance, and catalog-policy verification.

The actionable list, including lower-level tests and known limits, remains in [CHECKLIST.md](CHECKLIST.md).

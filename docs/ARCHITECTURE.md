# Architecture

## Overview

Majik Signature for LibreOffice is a native UNO integration around the Majik Rust cryptographic SDKs. The extension is local-first: it processes local documents and local key/contact data through a child Rust process. It does not upload document contents and does not open a network listener.

The implementation is divided into three boundaries:

- **Python/UNO extension:** menu commands, document-module detection, local-file preflight, native dialogs, UI state, and bridge process/client management.
- **Rust bridge:** key lifecycle, account/contact persistence, data import/export, signing, sealing, verification, and revision-history verification.
- **Upstream Rust SDKs:** Majik Key, Majik Contact, and Majik Signature provide the underlying account, identity, and signature operations.

## LibreOffice adapter

The extension registers commands under **File → Digital Signatures → Majik Signature**, including Sign, Verify, Seal, Home, Manage Keys, and About. A separate Majik Signature menu also exposes Home and management shortcuts in registered modules.

The Python adapter recognizes the UNO document services for Writer, Calc, Impress, and Draw. It does not parse document formats. It works with local file URLs and signs/verifies the exact bytes on disk.

For a new unsaved document, signing requires an explicit user confirmation followed by LibreOffice's native Save As flow. The wizard opens only when the document has a local file URL. Existing saved documents pass through without a redundant prompt. Before a new detached signature is created, pending edits are stored so the file bytes hashed by Rust match the saved document.

Verification is stricter: it requires a saved document without unsaved edits and never saves the current document. Read-only documents can be verified. Remote/cloud URLs and Math/other unsupported modules are rejected.

## Native UI structure

The Python package is under `extension/python/majik_signature/`. Its modules are organized around the integration responsibilities:

| Module | Responsibility |
| --- | --- |
| `component.py` | UNO component registration, menu command dispatch, Home/actions, and bridge lifecycle |
| `document_actions.py` | Document-service support, save preflight, local path validation, and document state |
| `bridge_client.py` | JSONL subprocess lifecycle, request IDs, response routing, timeouts, and process-bound reader queues |
| `account_ui.py` | Majik Key create/import wizard, account list, selection, lock/unlock, rename, removal, and export |
| `trusted_signer_ui.py` | Contact import/export/removal and trusted-contact management |
| `sign_ui.py` | Four-stage signing wizard, preset/custom profile selection, expected signers, and expiry |
| `verify_ui.py` | Explicit TOFU/account/contact verification identity selection |
| `result_ui.py` | Signing, sealing, and verification summaries and expandable technical details |
| `ui_components.py` | Reusable native buttons, dropdowns, text, list selectors, and wizard shell |
| `field_ui.py` | Shared read-only field/value rows, technical metadata formatting, and size display |
| `uno_helpers.py` | UNO services, file operations, native dialog lifecycle, and safe diagnostics |

The UI is implemented with native UNO controls, not a webview. Shared controls are styled using the LibreOffice host appearance settings where supported. Dialog dimensions and fonts scale within the usable work area. This is source-level behavior; accessibility-tree announcements, keyboard-only usage, actual screen-reader operation, and cross-platform rendering still require interactive validation.

## Signing-profile flow

The Rust bridge's `capabilities` operation returns the supported key IDs, supported signing algorithms, and recommended signing profiles from the installed Majik SDK registry.

| Profile | Signature algorithms |
| --- | --- |
| Hybrid Standard | Ed25519 + ML-DSA-87 |
| Hybrid Light | Ed25519 + ML-DSA-44 |
| PQ Hybrid Compact | ML-DSA-87 + SLH-DSA-SHA2-128S |
| Maximum Post-Quantum | ML-DSA-87 + SLH-DSA-SHAKE-256S |
| Custom | Supported selected algorithms, with at least one PQ algorithm required |

The recommended default is Hybrid Standard. Account creation always includes the core Ed25519 and ML-DSA-87 keys; a preset or custom setup can add further signing keys. The signing wizard passes the selected algorithm IDs in `signature_algorithms` for a new envelope. The Rust bridge checks that each key ID is supported by Majik Key and resolves to a registered signature handler. A key-agreement/encryption algorithm or unsupported wallet key cannot be selected as a document-signature algorithm.

Expected signer contacts are filtered by the selected profile's complete algorithm set. For an existing envelope, the signer policy and original profile are retained; a later signer cannot change them.

## Rust bridge and IPC

The bridge crate is `bridge/`, with the executable name `majik-signature-office-bridge`. The current bridge package is version 0.1.0 and depends on:

- `majik-key = 1.4.0`
- `majik-contact = 1.0.0`
- `majik-signature = 2.3.0`
- `rusqlite` with bundled SQLCipher and vendored OpenSSL

The extension starts the bridge as a local child process using a fixed executable path and argument array. It does not invoke a shell or search PATH. The transport is versioned JSON Lines over stdin/stdout. One request is sent per line; one response is returned per line. Stdout is protocol-only; diagnostics go to stderr. Secret values are transported in request bodies, never argv or environment variables.

Protocol version 1 includes capabilities, mnemonic generation, account create/import/list/select/readiness/unlock/lock/export/remove, bulk data export, contact list/search/import/export/remove, detached sign/inspect/seal, detached verification, revision-history verification, and shutdown. See [Bridge Protocol](BRIDGE_PROTOCOL.md) for the request/response contract.

The bridge uses secret wrappers and zeroizing buffers where available. It enforces request/import limits, validates JSON schemas and file types, and avoids returning public-key bytes to Python during contact search.

## Local account/contact persistence

Accounts, contacts, and application state are stored in one SQLCipher-encrypted database named `majik-signature.sqlite3` in the operating-system-specific user-local application-data directory.

- Account rows contain canonical MJKKEY binary blobs produced by the Majik Key SDK. The MJKKEY vault remains protected by the account's existing passphrase.
- Contact rows contain validated Majik Contact JSON with public verification keys and metadata only.
- Application state is stored in the database rather than split into a separate plaintext settings file.

The SQLCipher key is derived in Rust from the OS machine identifier with SHA-256 and application-specific domain separation. It never crosses JSONL IPC and is not exposed to Python. A machine identifier is not a secret; this is machine-bound at-rest encryption, not protection from an attacker who can read the identifier. If the identifier changes, the database may become inaccessible. OS credential-store integration is not implemented.

The bridge applies the SQLCipher key before schema access, enables WAL and secure-delete, uses a versioned schema, and fails closed for wrong keys/corrupt databases/unsupported future schema. POSIX directories/files receive restrictive permissions; Windows data files inherit the user-local directory ACL, and the project does not claim custom Windows ACL management.

On startup, legacy account and contact files are validated and migrated. The bridge commits the migrated record, reads it back to verify identity, and only then removes the legacy source. An interrupted migration is restart-safe.

## Import and export

Majik Key imports include direct 12/24-word recovery phrases, mnemonic backup JSON, JSON-only backup ZIPs, encrypted account JSON, and MJKKEY files. Recovery sources create a fresh encrypted local account with a new passphrase. Existing encrypted account sources are imported locked and require the original passphrase.

Direct Majik Key recovery PNG and ZIP archives containing PNG are rejected because the Rust MajikByte PNG codec is not bundled. Majik Contact PNG cards are a separate format and are supported.

The UI can export a selected account as MJKKEY, a selected contact as normalized JSON, or a ZIP for all data, keys only, or contacts only. Bulk ZIPs contain a manifest, one MJKKEY entry per account, and one public contact JSON entry per contact. The ZIP itself is not password-encrypted; MJKKEY entries retain their account passphrases. Exports use a private temporary file and an atomic no-overwrite commit.

## Detached document operations

- **New sign:** persist pending edits, make a non-overwriting byte-for-byte `Signed_` copy, and create a `.mjksig` sidecar using the V2 streaming reader APIs.
- **Append:** inspect the existing unsealed envelope, check the current key against an outstanding expected signer, hash the exact original document, recheck file identity/state, and atomically replace only the selected sidecar.
- **Seal:** verify the original issuer and that no expected signers remain, then create a separate non-overwriting sealed sidecar.
- **Verify:** stream the saved local document against an adjacent or explicitly selected sidecar using the selected identity source.
- **History:** accept user-selected prior document files, match their bytes to signed revision commitments, and verify the associated signature records.

Document files are capped at 100 GiB per file. Hashing uses bounded chunks (1 MiB). Sidecars are capped at 16 MiB. The bridge rejects non-regular files, symlinks/reparse points, unsafe paths, and files whose identity or metadata changes during processing. Live in-operation progress and in-flight cancellation are not currently part of the protocol.

Signatures and seals use local system-clock timestamps; no TSA/RFC 3161 attestation is implemented. The integration is not a legal notarization service.

## Packaging and validation

The package descriptor declares extension version 1.0.0 and Windows/Linux x86-64. The universal packager creates one OXT with the shared extension and platform-specific bridge executables. The first automatic release path builds Windows and Linux bridges. A macOS Apple Silicon target can be included if a native bridge is staged, but it is not part of the initial automatic release target.

Current checks:
- Python/UNO shell CI: Ubuntu and Windows.
- Rust bridge CI: Windows only.
- Node release-tooling type-check: Ubuntu.
- Tag/dispatch release workflow: native Windows/Linux build, OXT packaging, SBOM, and signed release staging/publication.
- Installed-LibreOffice interactive tests: manual; the integration scripts are not currently executed by CI.

The owner-confirmed installed validation covers Writer and Calc. Impress and Draw still need installed interactive testing. A successful source test or OXT package validation does not establish GUI behavior on every platform or LibreOffice build.

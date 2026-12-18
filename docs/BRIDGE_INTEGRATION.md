# Python UNO and Rust Bridge Integration

## Process ownership

The Python UNO component resolves the installed extension directory through LibreOffice's PackageInformationProvider. It launches only the matching executable shipped inside the extension package:

```text
bridge/bin/linux-x86_64/majik-signature-office-bridge
bridge/bin/windows-x86_64/majik-signature-office-bridge.exe
bridge/bin/macos-aarch64/majik-signature-office-bridge
```

The client does not search PATH, accept a user-supplied executable path, or construct shell commands. It uses a fixed argument array with `shell=False`. Stderr is not surfaced as protocol data; diagnostics must never contain request content.

One persistent process is shared by dashboard, account-manager, signing, and verification actions within the LibreOffice Python runtime. Unlocked state belongs to the bridge's in-memory account objects and would be lost if every request started a new process. The client sends shutdown at Python runtime exit. The Rust process locks loaded accounts before normal termination.

## JSONL contract

The UNO client uses protocol version 1. It performs a capability handshake when the process starts, assigns a request ID to each operation, serializes calls, and requires matching response IDs and protocol versions.

- Requests are UTF-8 JSON lines written to stdin.
- Responses are UTF-8 JSON lines read from stdout by a dedicated reader thread.
- Stdout is protocol-only; stderr is not protocol data.
- The client enforces bounded response lines, request timeouts, and structured remote errors.
- The process is never exposed as a listening service.
- Calls are serialized so concurrent UI actions cannot interleave protocol records.
- Reader queues are tied to the specific child process so late responses cannot contaminate a later session.

## UI-to-bridge operation mapping

| User interaction | Bridge operations |
| --- | --- |
| Open Home/dashboard | capabilities, account_list |
| Refresh account manager | account_list |
| Create new key | capabilities, mnemonic_generate, account_create, account_select |
| Restore phrase | account_create, account_select |
| Import file | account_import; prompt for a new passphrase only for recovery sources |
| Select account | account_select, account_readiness |
| Unlock / lock | account_unlock / account_lock |
| Sign new document | sign_document_detached with the selected `signature_algorithms` |
| Continue existing envelope | inspect_document_detached, sign_document_detached with existing_sidecar_path |
| Seal completed envelope | inspect_document_detached, seal_document_detached |
| Verify document | verify_document_detached |
| Verify revision history | verify_document_revision_history |
| Manage trusted contacts | contact_list, contact_import, contact_export, contact_remove, contact_search |
| Export data, selected key, or selected contact | data_export, account_export, contact_export |
| LibreOffice Python shutdown | shutdown |

The create wizard follows **Account Setup → Signing Keys → Recovery Phrase → Confirm**. It supports 12- and 24-word phrases and the mnemonic languages reported by the bridge. Ed25519 and ML-DSA-87 are always included; preset and Custom selections provision additional supported signing keys. Newly generated phrases are shown transiently in a read-only field, and three randomly selected word positions must be confirmed before account creation.

Import classification is handled by Rust using magic bytes and validated JSON schema, not filename suffix. Recovery backups require a new vault passphrase; encrypted account JSON and MJKKEY are imported locked and use their existing passphrase at unlock. Majik Key recovery PNG and ZIP archives containing PNG remain unsupported until the Rust codec can validate cross-language consistency. Majik Contact card PNG is a different format and is supported.

For a new signature, the UI passes the selected profile's algorithm IDs in `signature_algorithms`. The bridge resolves each ID through the Majik Key supported-key catalog and Majik Signature handler registry, checks that the selected account is unlocked and contains the required private keys, and rejects unsupported signing identifiers. Contacts are filtered against the complete selected algorithm set. A continued envelope keeps its original algorithms and expected-signer policy.

## Secret-handling boundary

Passphrases, recovery phrases, and encoded backup payloads are sent only in JSONL stdin request bodies. They are never placed in argv or environment variables. Request/response transport bytearrays are overwritten after use where possible.

Python cannot guarantee complete memory zeroization: JSON encoding/decoding, UNO edit controls, immutable Python strings, and interpreter copies may retain data until reclaimed. The UI minimizes references, clears mutable buffers and form dictionaries, and does not persist recovery phrases or passphrases. Rust owns key derivation, encrypted persistence, and private-key lifecycle.

No passphrase or database key is stored in UNO configuration or extension files. The bridge owns one SQLCipher connection under the user's local application-data directory. It stores canonical passphrase-encrypted MJKKEY binary bytes in the accounts BLOB column and validated public-only contact records in the contacts table. Account, contact, and application-state persistence all use the same connection.

The database key is derived in Rust from the machine identifier returned by `machine-uid`, SHA-256, and the application-specific domain `majikah-signature-libreoffice-sqlcipher-v1`. The key never crosses JSONL IPC and is not exposed to Python. This follows the derivation pattern in Majik Signature Desktop, but a machine identifier is not a secret: a local attacker who can read it can reproduce the key. Changing or replacing the machine identifier can make the database inaccessible. Stronger at-rest protection would require a random database key protected by an OS credential store; that integration is not included in this change.

The database is opened and keyed before schema access, and a wrong key or corrupt database fails closed. WAL and secure-delete are enabled. POSIX database directories/files receive 0700/0600 permissions; on Windows, the database inherits the user-local directory ACL and the project does not claim custom Windows ACL management.

On first open, the bridge validates and migrates legacy `.mjkkey`, `.mjkey`, encrypted account JSON, and trusted-contact JSON files. It commits a validated record to SQLCipher and verifies the stored identity before deleting its legacy source. If a process stops between commit and cleanup, the next startup recognizes the database row and resumes cleanup.

The key manager supports standalone export of the selected account as a locked MJKKEY binary, plus bulk ZIP export of all data, keys only, or contacts only. The trusted-contact manager retains standalone JSON export for the selected contact. Bulk ZIPs are written by Rust to a user-selected destination with an atomic no-overwrite commit; each key remains individually protected by its existing account passphrase, while contact JSON is public identity data.

## Database build requirements

The bridge enables `rusqlite 0.44` with `bundled-sqlcipher-vendored-openssl`, plus `machine-uid`, `sha2`, and `hex`. SQLCipher and its vendored OpenSSL dependency are built into each native bridge binary; users do not need a separately installed SQLite or OpenSSL runtime.

## Export handling

The Python UNO layer asks for the destination using LibreOffice's native save picker. It does not open the database or receive the SQLCipher key. Single-key export uses the bridge's MJKKEY response and writes the selected file exclusively; single-contact export writes normalized JSON exclusively. Bulk export passes only the selected scope and destination path to Rust, which streams archive entries to a private temporary file before committing the ZIP without overwriting an existing file.

## Packaging status

The OXT packager and Windows PowerShell build script are present. `bridge/Cargo.lock` is committed and local build commands use locked dependencies. The packager can assemble Linux x86-64, Windows x86-64, and macOS arm64 packages when the corresponding prebuilt bridge binary is supplied. The Windows script compiles and packages the Windows x86-64 bridge locally.

The **current GitHub Actions workflows do not build OXT artifacts**. They run Rust checks on Ubuntu/Windows and Python/UNO shell checks on Ubuntu/Windows. The installed-OXT/UNO scripts under `tests/integration/` exist, but are not executed by the current CI workflows. A platform OXT build matrix and automated install/use tests remain release work.

See [OXT_PACKAGING.md](./OXT_PACKAGING.md), [BUILDING_ON_WINDOWS.md](./BUILDING_ON_WINDOWS.md), and [CHECKLIST.md](../CHECKLIST.md).

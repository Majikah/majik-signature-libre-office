# Security Policy

Majik Signature for LibreOffice handles documents, signing keys, recovery material, contact identities, detached signature artifacts, and native process execution. Security issues should be reported privately.

## Reporting a vulnerability

Do not publish exploitable vulnerability details in a public issue.

Use GitHub's private vulnerability reporting for this repository when enabled. Otherwise, contact the maintainer through a private channel listed by Majikah or the project website. Include affected versions, impact, reproduction steps, and relevant logs after removing sensitive data.

## Sensitive-data rules

- Never commit recovery phrases, private Majik Key backups, passphrases, tokens, or real customer documents.
- Never place secrets in process arguments, environment variables, UNO configuration, logs, telemetry, or document metadata.
- Do not create persistent plaintext key exports or unprotected temporary copies as part of normal operation.
- Avoid logging document contents, private-key material, passphrases, encoded import payloads, or sensitive absolute paths.
- Use synthetic keys, contacts, and documents in tests.

## Key provisioning and recovery

- Direct mnemonic phrases and mnemonic backup JSON are recovery credentials. Anyone who obtains them can recover the account.
- Keep recovery words transient and clear temporary buffers after use where the runtime permits.
- Distinguish plaintext mnemonic backup JSON from encrypted account JSON by validated schema, not filename suffix.
- Treat MJKKEY and encrypted account JSON as untrusted input. Parsing does not authenticate the source or prove ownership; unlock with the existing account passphrase.
- Bound ZIP parsing and decompression. Reject duplicate/conflicting entries and ZIPs containing PNG until the MajikByte PNG codec and matching/mismatching JSON/PNG validation are available.
- Majik Contact PNG cards are a separate public-identity format and must still pass strict contact-card validation.
- Never claim Majik Key PNG account-recovery support until the Rust codec has cross-language interoperability tests.

## Local SQLCipher database

- Open SQLCipher and apply the key before any schema query. A wrong key or corrupt database must fail closed; never fall back to plaintext SQLite.
- Account rows contain canonical passphrase-protected MJKKEY binary data. Do not persist plaintext mnemonics, passphrases, decrypted private keys, or plaintext account JSON.
- Contacts are public-only but their metadata and public-key records remain inside the encrypted database.
- Store accounts, contacts, and application state in the same bridge-owned SQLCipher database.
- The database key is derived from the OS machine identifier using SHA-256 and an application-specific domain string. A machine identifier is not a secret; this is machine-bound encryption, not protection from a local attacker who can read that ID.
- A machine-ID change can make the database inaccessible. Do not silently derive a new key over an existing database or fall back to plaintext.
- An OS credential-store-backed random database key is not yet implemented.
- On migration, validate source records, commit and read back the encrypted row, then remove the source. Migration must be restart-safe.
- POSIX database directories/files use restrictive permissions. On Windows, database files inherit the user-local directory ACL; do not claim custom Windows ACL management.
- Row removal and secure-delete do not promise forensic erasure from WAL files, snapshots, backups, filesystem journals, or SSD wear-leveling.

## Export handling

- A standalone `.mjkkey` export retains the account's existing passphrase protection.
- Bulk ZIP export supports all data, keys only, and contacts only. The ZIP archive itself is not password-encrypted.
- Bulk contact JSON contains public identity data and metadata. Users must be warned that the archive contains contact details and protected accordingly.
- Export files must use safe destinations, private temporary files, bounded size, and atomic no-overwrite commits.
- Never put an unprotected private-key export or recovery phrase into the bulk ZIP.

## Cryptographic trust and signing profiles

- Use the upstream Majik Signature, Majik Key, and Majik Contact Rust crates for cryptographic operations and identity validation.
- Resolve signing algorithms through both the Majik Key supported-key catalog and the Majik Signature handler registry.
- Reject unsupported identifiers, unknown algorithms, key-agreement/encryption algorithms used as signatures, and custom profiles without a post-quantum algorithm.
- A profile selected by the user is not a real-world identity assertion.
- Do not treat public keys embedded in a signature envelope as proof of who controls those keys.
- Keep integrity validity separate from account/contact identity trust.
- Do not silently downgrade a selected signing profile or replace an existing envelope's signer policy.

## File and process boundaries

- Sign the exact saved local document bytes. For an unsaved document, require explicit confirmation and a successful local Save As before signing.
- Verification must reject unsaved edits and must not save or mutate the active document.
- Validate paths and regular-file types; account for symlinks/reparse points, permissions, concurrent modification, replacement races, and partial writes.
- Create new sidecars and exports with atomic no-overwrite semantics. Only an explicit continue-signing request may update an existing sidecar, after rechecking document and sidecar identity/state.
- Invoke a fixed local helper executable without shell interpolation.
- Keep IPC structured, versioned, bounded, and resistant to malformed requests. Use stdin/stdout JSONL; do not expose a network listener.
- Keep stdout machine-readable. Diagnostics must not contain secrets or full request payloads.
- Use zeroizing secret wrappers/buffers where supported and clear temporary resources after operations.

## Timestamp and legal boundaries

Current detached signatures and sealing operations use the local system clock. The UI may render relative times and absolute local-time tooltips, but this is presentation only. The integration does not currently provide Majikah TSA or RFC 3161 timestamp attestations.

The extension is not a legal notarization service and does not determine the legal validity, authority, or enforceability of a document or signature.

## Supported versions and release claims

The source descriptor declares extension version 1.0.0. Do not infer from that value alone that a final OXT has been published, independently audited, or validated on every platform/module. Writer and Calc have project-owner-confirmed installed signing/verification evidence; Impress and Draw remain interactive validation gates. Release claims must match the tested OXT, OS, architecture, and LibreOffice build.

Security fixes are prioritized for the current supported source/release line. Report suspected vulnerabilities privately.

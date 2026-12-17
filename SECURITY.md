# Security Policy

Majik Signature for LibreOffice handles documents, signing keys, detached signature artifacts, and native process execution. Security is a core project requirement.

## Reporting a vulnerability

Please do not publish exploitable vulnerability details in a public issue.

Use GitHub's private vulnerability reporting for this repository when it is enabled. Otherwise, contact the repository maintainer through a private channel listed on the Majikah organization or project website. Include affected versions, impact, reproduction steps, and any relevant logs after removing sensitive data.

## Sensitive data rules

- Never commit recovery phrases, private Majik Key backups, passphrases, tokens, or real customer documents.
- Never place secrets in process arguments, environment variables, UNO configuration, logs, telemetry, or document metadata.
- Never create persistent plaintext key exports or unprotected temporary copies.
- Avoid logging document contents, private-key material, passphrases, or full sensitive filesystem paths.
- Use synthetic test keys and documents only.


## Recovery material and backup imports

- Treat direct mnemonic phrases, PNG/JSON/ZIP recovery backups, and any parsed recovery payload as credentials that grant control of the account.
- Never persist or log recovery words. Clear temporary buffers after derivation/import as far as the runtime permits.
- Distinguish plaintext mnemonic backup JSON from encrypted account JSON by validated schema, not file extension.
- Load .mjkkey and encrypted account JSON as untrusted input; parsing does not prove the source or authenticate its owner. Require the existing passphrase to unlock.
- Bound ZIP parsing and decompression; reject duplicate/conflicting entries and JSON/PNG identity mismatches.
- Do not claim Rust PNG support until a compatible MajikByte PngCodec has passed TypeScript/Rust interoperability tests.

## Local encrypted database

- The bridge must open SQLCipher and apply the key before running any schema query. A wrong key or corrupt database must fail closed; never fall back to plaintext SQLite.
- Account rows contain canonical passphrase-encrypted MJKKEY binary data. Do not persist `MajikKeyJSON`, plaintext mnemonics, passphrases, or decrypted private-key material in database columns.
- Contacts are public-only, but their metadata and public-key records must still remain inside the encrypted database.
- Standalone MJKKEY exports must retain the account passphrase protection. Lock the in-memory account before serialization.
- Bulk ZIP exports are not password-encrypted. Include only passphrase-encrypted MJKKEY files for accounts and normalized public contact JSON; tell users that contact details are included and protect the archive accordingly.
- Write exports to a same-directory private temporary file and commit without overwriting an existing destination. Reject unsafe destination paths and enforce an aggregate export-size limit.
- The database key is currently derived from the OS machine identifier using SHA-256 and an application-specific domain string. A machine identifier is not a secret and this derivation is not equivalent to a random key protected by the OS credential store. Do not describe it as protection against a local attacker who can read the machine ID.
- The machine-bound key makes the database dependent on the OS-provided machine identifier. If it changes, the database may become inaccessible; do not silently replace the key or create a new empty database over the existing one.
- Keep the database and WAL in the user-local application-data directory with restrictive filesystem permissions. Deleting a row or enabling secure-delete does not promise forensic erasure from snapshots, backups, filesystem journals, or SSD wear-leveling.
- Keep legacy migration restart-safe: validate source records, commit and read back the encrypted database row, then remove the source. Never delete source data before successful database verification.

## Cryptographic trust

- Use the upstream Majik Signature and Majik Key Rust crates for cryptographic operations.
- Do not treat public keys embedded in a signature envelope as proof of real-world signer identity.
- Provide an identity-pinned verification path using signer public keys obtained from an independently trusted source.
- Clearly label integrity-only verification when no trusted signer key has been supplied.
- Do not invent or silently downgrade protocol, signature, or hash algorithms.

## Timestamp provenance

Current detached signatures report a local system-clock timestamp source. The relative date/time labels and absolute hover text in the UNO UI are presentation only. Do not describe these timestamps as TSA-attested or independently trusted. Majikah TSA/RFC 3161 integration is not implemented.

## File and process boundaries

- Sign the exact saved document bytes, not an unsaved in-memory representation.
- Preserve the original document in the initial detached-signing workflow.
- Validate paths and file types; account for symlinks, permissions, concurrent modification, replacement races, and partial writes.
- Invoke a fixed local helper executable without shell interpolation.
- Keep IPC structured, versioned, bounded, and resistant to malformed or oversized requests.
- Keep stdout machine-readable; do not emit sensitive diagnostics.
- Clean up temporary resources on success, failure, cancellation, or process termination.

## Supported versions

Security fixes will be prioritized for the latest supported release. Until the project publishes its first stable release, this repository is pre-alpha and must not be treated as a production signing environment. Project-owner testing confirms installed Writer and Calc signing/verification, but that does not constitute a release security audit or validate every supported LibreOffice module/platform.

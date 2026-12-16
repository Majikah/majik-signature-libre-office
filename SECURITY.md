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

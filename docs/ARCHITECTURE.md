# Architecture and Security Boundaries

## Status

This document describes the **current implementation**, not just a proposed design. The core Rust bridge, native UNO shell, local key/account manager, detached signing, detached verification, trusted-contact handling, multi-module file adapter, and OXT packaging tools exist.

The project owner has confirmed live installation and signing/verification in Writer and Calc. Impress and Draw are recognized by the adapter and covered by adapter-level tests, but their interactive installed-build validation is still outstanding. The project remains pre-alpha and is not yet ready for a public release/catalog claim.

## Component responsibilities

| Layer | Technology | Owns | Must not own |
| --- | --- | --- | --- |
| Office host | LibreOffice + UNO | Active document, save lifecycle, module detection, menu, dialogs, file pickers | Cryptographic primitives or key serialization |
| Extension adapter | Python | UNO controllers, document-state/path validation, request mapping, user interaction, process lifecycle | Signature algorithms, private-key parsing, secret persistence |
| Local bridge | Rust executable | IPC validation, file streaming, account unlock boundary, SDK invocation, structured results | Office UI and document rendering |
| Cryptographic SDK | Majik Signature Rust + Majik Key Rust | Protocol, algorithms, envelopes, account/key operations, signing and verification | LibreOffice-specific UX |
| Package | `.oxt` | Extension metadata/configuration, Python components, resources, matching helper executable | Untracked downloads or undeclared runtime installs |

## Current execution architecture

```text
LibreOffice Writer / Calc / Impress / Draw
                  |
            Python + UNO adapter
      menus, document state, dialogs
                  |
       persistent local Rust bridge
          versioned JSONL pipes
                  |
      Majik Key + Majik Signature SDKs
      account lifecycle, sign, verify,
       inspect envelope, append, seal
                  |
      SQLCipher database (accounts + contacts)
      passphrase-encrypted MJKKEY BLOBs
      detached .mjksig evidence
```

The bridge is a local child process, not a network service. The Python client resolves the executable from the installed extension package through LibreOffice's package information provider. It uses a fixed executable path, fixed argument list, and `shell=False`; it does not search PATH.

## Majik Key account lifecycle

The native account manager and Rust bridge currently support:

- Generate and create 12- or 24-word BIP-39 accounts.
- Restore directly from a user-provided phrase.
- Import mnemonic recovery JSON and JSON-only recovery ZIP files.
- Import encrypted account JSON and portable `.mjkkey` files, preserving the existing encrypted account identity and passphrase.
- List, select, rename, unlock, lock, export an individual encrypted MJKKEY account, export all data/keys-only/contacts-only ZIP backups, and remove accounts.
- Enforce the default Ed25519 + ML-DSA-87 signing-key readiness check.

Recovery backups create a new encrypted local vault and require a new passphrase. Existing encrypted account JSON and MJKKEY preserve the account and are imported locked; they require the existing passphrase to unlock.

## Unified SQLCipher storage

The Rust bridge owns one SQLCipher database at the operating-system-specific application data directory:

`majik-signature.sqlite3`

| Table | Stored data |
| --- | --- |
| `accounts` | Account ID, fingerprint, and canonical MJKKEY binary bytes in the `mjkey` BLOB column |
| `contacts` | Validated public-only Majik Contact records as normalized JSON text |
| `app_state` | Reserved for future persistent application settings; current account selection remains session state |
| `schema_migrations` | Applied schema versions |

The account persistence boundary is binary: the bridge serializes a locked account snapshot through `MajikKey::to_mjkkey()` and stores those bytes directly. It does not store `MajikKeyJSON` as its local account format. The MJKKEY payload retains its existing account-passphrase protection; SQLCipher adds encryption for the complete database, including public contacts and metadata.

The bridge opens and keys the database in Rust before any schema or application query. Accounts and contacts share one `Arc<Mutex<rusqlite::Connection>>`. The bridge enables SQLCipher memory security, WAL, secure-delete, and foreign-key enforcement, and uses a versioned schema. On POSIX systems the database directory/file receive 0700/0600 permissions; on Windows, the database inherits the user-local directory ACL.

The database key follows the machine-identifier approach used by Majik Signature Desktop: SHA-256 over an application-specific domain string followed by the operating-system machine ID. LibreOffice uses the distinct domain `majikah-signature-libreoffice-sqlcipher-v1`. This is deterministic machine binding, not a strong secret—the machine ID can generally be obtained by a local attacker. A machine-ID change can also make the database inaccessible. The bridge fails closed when the ID is unavailable or the database cannot be opened; it does not fall back to plaintext SQLite or a key stored beside the database.

The manager exposes portable exports because accounts and contacts no longer exist as independently browsable files. Users can export all records, keys only, or contacts only as a ZIP, and can export an individual key as a locked `.mjkkey` or an individual contact as JSON. ZIP key entries retain their account passphrase encryption; the ZIP container itself is not encrypted and includes public contact JSON, so the user must protect the resulting archive.
On first open, the bridge migrates legacy encrypted account JSON, standalone MJKKEY files, and contact JSON files. Each record is validated and committed to SQLCipher before its source file is removed. The migration is repeatable after interruption: already-committed rows are checked before stale source files are cleaned up. Existing account import/export formats remain supported; the database is the only ongoing local persistence target.


Majik Key account-recovery PNG import/export and ZIP archives containing PNG are not implemented. The compatible MajikByte Rust codec and TypeScript/Rust interoperability fixtures are still required. Majik Contact PNG card import is a separate, implemented contact format and must not be confused with Majik Key recovery PNG.

## Process bridge

The bridge contract is JSONL over stdin/stdout:

- UTF-8 request/response objects are one per line.
- Protocol version 1 and request IDs are validated.
- Stdout carries protocol responses only; diagnostics do not contain request bodies.
- Requests and imports have bounded sizes.
- Secrets are sent over stdin, never argv or environment variables.
- The UI launches only the packaged executable and does not invoke a shell.
- A single process is reused within the LibreOffice Python runtime so unlocked account state persists. Shutdown locks loaded accounts.

The contract and supported operations are documented in [BRIDGE_PROTOCOL.md](./BRIDGE_PROTOCOL.md).

Rust secret wrappers and transport buffers use zeroization where supported. Python clears mutable buffers and references where possible, but immutable strings, JSON parser copies, and interpreter internals prevent a guarantee of complete Python memory zeroization. Optional OS credential-store integration is not implemented.

## Signing sequence

1. UNO identifies the active document and validates that it is a supported local Writer, Calc, Impress, or Draw document.
2. For a new signature, the adapter saves pending edits and requires a saved, writable local file. Existing-envelope append instead requires a saved, unchanged document and can use a read-only file because only the sidecar changes.
3. The selected local Majik Key must be unlocked and have the default Ed25519 and ML-DSA-87 private keys.
4. The Rust bridge opens the exact saved file and streams its bytes through the Majik Signature V2 detached signing API.
5. A new signing operation creates a byte-identical `Signed_` copy and detached `.mjksig` sidecar with no-clobber behavior.
6. An authorized expected signer can append to the explicitly selected existing sidecar after the bridge checks the signer allowlist and exact original document bytes. The sidecar may be in a separate folder and is replaced atomically after revalidation.
7. The original issuer can seal a completed envelope. A separate `Sealed_` sidecar is created; the unsealed original remains preserved.

The bridge is format-agnostic: it hashes the exact file bytes and does not parse ODT, DOCX, ODS, XLSX, ODP, or other office file structures. A successful module-service check is not by itself proof that every office-file variant has been interactively validated.

## Verification sequence and trust model

The adapter requires a saved, unchanged local document and does not call `store()` or modify the document/sidecar. Rust streams the exact current file bytes and verifies envelope, signature, policy, revision-chain, and optional seal integrity.

One explicit identity mode is selected for each verification:

- **TOFU:** embedded envelope keys are used for integrity verification only; this does not independently identify the signer.
- **Local account:** one selected local Majik Key is used as a trust source only when its fingerprint and signing-key set match a signer record.
- **Trusted contact:** one saved public-only Majik Contact is used as the trust source only when its identity and signing-key set match.

Historical signer commitments can be verified from the revision chain, but actual historical document content is verified only when the user supplies retained prior files and their hashes match the signed history.

Local time metadata is explicitly marked as a system-clock timestamp. The integration does not implement Majikah TSA or RFC 3161 attestation. Relative timestamp labels and absolute hover details are presentation-only and do not strengthen timestamp trust.

## File and resource boundaries

| Resource | Current limit |
| --- | --- |
| Document signing/verification | 100 GiB per document |
| Streaming chunk | 1 MiB |
| Detached sidecar | 16 MiB |
| Signer records | 32 |
| Historical files | 127 files, 100 GiB aggregate |
| JSONL request line | 44 MiB |
| Account import payload | 32 MiB |
| Contact JSON import | 16 MiB |

The bridge rejects final-component symlinks/reparse points, special files, and document/sidecar aliasing where applicable. It rechecks file identity and metadata around processing and uses atomic/no-clobber writes. Live progress and in-flight cancellation are not exposed by the current serial JSONL request/response contract.

## Package and CI state

The repository includes a standard-library OXT packager, a Windows x86-64 PowerShell build script, a committed `bridge/Cargo.lock`, and package-validation tests. The package builder accepts Linux x86-64, Windows x86-64, and macOS arm64 target identifiers, provided the matching native bridge binary is supplied.

Current CI runs Rust checks on Ubuntu and Windows and Python/UNO shell checks on Ubuntu and Windows. It does not currently build a full OXT platform matrix or execute the scripts under `tests/integration/`. See [OXT_PACKAGING.md](./OXT_PACKAGING.md) and [CHECKLIST.md](../CHECKLIST.md).

## Compatibility strategy

- Treat Writer, Calc, Impress, and Draw as implemented adapter modules; record interactive validation separately for each.
- Do not infer support from LibreOffice's ability to open a file. Test actual saved local files through sign and verify workflows.
- Maintain a tested operating-system and LibreOffice-version matrix.
- Use the Python/UNO runtime shipped with the tested LibreOffice installation. Do not assume arbitrary system Python or pip packages.
- Prefer the Python standard library. No third-party date/time library is required by the current UI.
- Do not claim native embedded digital-signature interoperability; this integration creates detached `.mjksig` evidence.

## References

- [LibreOffice SDK API documentation](https://api.libreoffice.org/)
- [Extension Manager help](https://help.libreoffice.org/latest/en-US/text/shared/01/packagemanager.html)
- [Bridge protocol](./BRIDGE_PROTOCOL.md)
- [OXT packaging](./OXT_PACKAGING.md)
- [Key onboarding](./KEY_ONBOARDING.md)
- [Detached signing and sealing](./WRITER_SIGNING.md)
- [Detached verification](./WRITER_VERIFICATION.md)

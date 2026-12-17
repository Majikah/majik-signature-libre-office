# Majik Key Onboarding and Compatibility

## Purpose

A supported Majik Key is required before the extension can sign. The native UNO account manager and Rust bridge implement phrase creation/restoration, supported account imports, local encrypted storage, account selection, unlock/lock, and hybrid-key readiness. This document records the implementation status, accepted key sources, remaining format gaps, and security constraints.

## Existing onboarding references

The existing apps provide useful patterns to reuse:

- [Majik Signature Desktop](https://github.com/Majikah/majik-signature-desktop) implements shared create/import flow hooks and presentation steps.
- [Majikah Solutions](https://github.com/jedlsf/majikah-solutions) uses a first-run onboarding gate that reuses the same create/import wizard components later used by account-management dialogs.

The create flow is **setup → reveal → confirm**. The import flow separates **backup-file selection** from **manual phrase entry**, then asks for an optional label. The extension uses native LibreOffice dialogs to preserve this sequence; it does not copy the desktop app's Tauri/React implementation.

## Supported sources

| User choice | File/input | Interpretation | Passphrase behavior |
| --- | --- | --- | --- |
| Enter recovery phrase | 12 or 24 BIP-39 words | Root recovery material | **Implemented:** validate and ask for a new passphrase to create a fresh encrypted local account. |
| Import PNG backup | MajikByte PNG | Recovery backup encoding a mnemonic payload | **Unsupported:** requires the compatible Rust MajikByte PngCodec and interoperability fixtures. |
| Import backup JSON | Majik Key mnemonic backup JSON | Plaintext recovery words plus backup metadata | **Implemented:** ask for a new passphrase to create a fresh encrypted local account. |
| Import encrypted account JSON | Serialized Majik Key account JSON | Existing encrypted account | **Implemented:** preserve the vault, import locked, then use the existing passphrase to unlock. |
| Import `.mjkkey` | Portable MJKKEY account container | Existing encrypted account in binary format | **Implemented:** preserve the vault, import locked, then use the existing passphrase to unlock. |
| Import backup ZIP | Supported JSON-only backup ZIP | JSON-only recovery archive | **Implemented for JSON-only ZIPs.** ZIPs containing PNG are rejected until the codec and consistency checks exist. |

The phrase "backup JSON" can refer to two different files. The UI must distinguish a **mnemonic recovery backup** from an **encrypted account JSON** using validated content/schema, not merely the filename suffix.

## Implementation status

The account create/restore and account-manager flows are present in the native UNO shell. The bridge imports mnemonic recovery JSON, JSON-only ZIP backup archives, encrypted account JSON, and MJKKEY. It validates import content/schema instead of trusting the filename suffix. The account manager supports create, select, rename, unlock, lock, export of encrypted account formats, and removal.

The account manager does **not** currently export a plaintext mnemonic recovery phrase or create the desktop three-file ZIP bundle. Majik Key PNG recovery import/export remains unsupported because the compatible Rust codec is not bundled. These gaps are release checklist items, not completed functionality.

## Direct mnemonic input

Support 12- and 24-word phrases. Validate word count, wordlist language, normalization, and BIP-39 checksum before derivation. Do not silently rewrite a phrase in ways that change words; show the normalized word count and validation error before proceeding.

For a phrase the user already owns, derive the same Majik Key identity with the original phrase. The vault passphrase protects the local account representation; it does not change the derived identity. Explain that losing the phrase can prevent full recovery even when a local encrypted account file remains.

## Generated mnemonic flow

1. **Setup:** display name and new vault passphrase.
2. **Reveal:** generate a 12- or 24-word phrase, select the wordlist language, display it privately, and explain that it is the root recovery secret.
3. **Confirm:** require the user to confirm randomly selected words.
4. **Create:** derive the account through the Rust Majik Key crate.
5. **Backup (future work):** a separate plaintext recovery-backup export is not implemented. If added, it must be an explicit user action with clear sensitive-plaintext warnings; do not silently store a mnemonic on disk.

The desktop implementation currently creates a backup ZIP with `backup.json`, `backup.png`, and a README. Replicating that full bundle requires compatible PNG encoding in Rust. Until the Rust PNG codec exists, do not imply the Rust bridge can create or decode the PNG portion.

## File-format details and Rust support

### Mnemonic backup JSON

A mnemonic backup JSON stores the recovery phrase in plaintext. It is not an encrypted account export. Treat its content as a recovery credential.

The Rust Majik Key crate provides backup model/validation APIs and mnemonic-based account creation/import APIs. On successful restoration, derive a fresh encrypted account vault using a new passphrase entered by the user. Do not assume a passphrase found in a backup payload is safe to reuse automatically.

### Encrypted account JSON

A regular Majik Key account JSON stores the account structure and encrypted private-key material. It is not the same schema as mnemonic backup JSON. Load it with the Rust account JSON API, then ask the user for the account's existing passphrase to unlock it.

### Portable `.mjkkey`

The MJKKEY v1 container is a binary, deterministic-CBOR account serialization with a fixed header. It preserves the existing encrypted account data; it is not an extra encryption layer, signature, or proof of who created the file.

The Rust API supports parsing the container and loading the account. The account is locked after loading and must be unlocked with the user's existing passphrase before private signing keys can be accessed. Do not re-create a different account from the container or silently change its passphrase.

### PNG backup and the Rust codec gap

The TypeScript Majik Key implementation supports `MajikKeyBackup.fromPNG()` and `toPNG()` through the optional `@majikah/majik-bytes` package.

The Rust Majik Key crate exposes a `PngCodec` trait for `is_valid_png`, `encode`, and `decode`, but the crate does not ship a MajikByte PNG implementation. The Rust CLI documentation also says PNG backup import is not yet available.

This is an implementation dependency for the LibreOffice target. The bridge must provide or adopt a compatible Rust codec and validate it against known TypeScript-generated fixtures. Do not substitute a plain PNG image decoder or alter the MajikByte container format.

### ZIP backup

The current desktop backup ZIP contains `backup.json`, `backup.png`, and `IMPORTANT README.txt`. The Rust Majik Key CLI documentation indicates TypeScript ZIP backups can be restored using the JSON entry, even though its PNG codec is not yet implemented.

For complete compatibility, implement bounded ZIP parsing and test:
- Maximum input bytes, file count, per-entry bytes, aggregate decompressed bytes, and compression ratio.
- No path traversal, duplicate entry names, unsupported/encrypted entries, or ZIP64 unless explicitly supported.
- Validate backup JSON and PNG payloads.
- When both JSON and PNG are present, reject mismatched account/seed identities rather than silently choosing one.
- Ensure decompressed recovery material is cleared from memory after use.

## Account readiness for Majik Signature

The account can be loaded and unlocked but still lack a key required by the chosen signature profile.

For the current default hybrid profile, check for:
- `classic:ed25519`
- `pq:ml-dsa-87`

The account must be unlocked and the corresponding private material must be available before signing. A presence check on public metadata is not sufficient by itself; the bridge must handle locked/missing private-key errors and fail closed.

Legacy accounts may be incomplete. The Rust Majik Key API supports adding missing keys when the user provides the original recovery phrase and current passphrase and the account identity is verified. An encrypted `.mjkkey` or account JSON file alone cannot reconstruct a missing seed-derived key because the mnemonic is not stored as plaintext inside the vault.

If the selected account cannot support the profile:
1. Explain which key IDs are missing.
2. Offer recovery using the original mnemonic when supported.
3. Or offer another signature profile only if the user explicitly selects it and the Majik Signature SDK supports every required key.
4. Never silently downgrade the default hybrid profile.

## CLI integration decision

Both Majik Key implementations have CLIs:

- TypeScript: [@majikah/majik-key CLI guide](https://github.com/Majikah/majik-key/blob/main/CLI_README.md)
- Rust: [majik-key Rust CLI guide](https://github.com/Majikah/majik-key-rs/blob/master/CLI_README.md)

The Rust CLI provides commands for generation, creation from a phrase, import/restore, info, key listing, passphrase verification, account format operations, and an in-memory session interface. It supports `.mjkkey` and JSON account files, and JSON/ZIP recovery backup import. PNG remains unsupported in the Rust CLI because the MajikByte Rust codec is not present.

**Recommendation:** use the Rust Majik Key library APIs directly from the bridge for extension-driven onboarding. This avoids parsing human-oriented CLI output and avoids creating temporary plaintext mnemonic files or using secret-bearing environment variables. Keep the CLI as a supported standalone tool, diagnostics path, and parity-test reference. If a CLI operation is invoked by the extension, it must use a reviewed machine interface and a protected input channel; never pass a secret as an argv value.

## Storage and session lifecycle

- The LibreOffice bridge stores local account vaults as passphrase-encrypted canonical MJKKEY binary bytes in the `accounts.mjkey` BLOB column of its SQLCipher database.
- The database is stored under the operating system's user-local application-data directory. Contacts and application state share that same encrypted database.
- Legacy passphrase-encrypted account JSON, standalone `.mjkkey`/`.mjkey` files, and trusted-contact JSON records are migrated on startup. A legacy source is removed only after its validated database record is committed and verified.
- Only non-secret metadata such as the key label and fingerprint is shown in the account manager. Renaming a key does not require unlocking it.
- The key manager can export one selected key as a locked `.mjkkey` binary, or export all data, keys only, or contacts only as a ZIP backup. The trusted-contact manager can export one selected contact as JSON.
- `.mjkkey` and encrypted account JSON imports preserve the existing vault and enter the local store locked. They unlock only with the existing account passphrase.
- MJKKEY is a serialization container, not an extra encryption layer. The encrypted secret blobs remain protected by the existing vault passphrase. SQLCipher adds whole-database encryption at rest.
- The bulk ZIP is not password-encrypted. Its MJKKEY entries retain their account passphrases; contact JSON contains public identity data and metadata.
- Never store a mnemonic, passphrase, decrypted private-key buffer, or unencrypted standalone keypair export in extension settings.
- Offer explicit lock and account removal.
- Lock after configured inactivity, operation completion when appropriate, user request, extension shutdown, and cancellation.
- The bridge should minimize secret copies and use the Rust crate's zeroizing/locking facilities.
- Optional OS credential-store integration may be considered later, after platform-specific design and review. It must be opt-in and must not silently replace a user's recoverable passphrase with an unrecoverable generated secret.

## Acceptance tests

- Valid 12- and 24-word phrases in supported languages restore expected deterministic fingerprints.
- Invalid word counts, unknown words, checksum failures, and language mismatch are rejected before key derivation.
- Newly generated phrase reveal and random-word confirmation work; cancellation leaves no account record.
- Backup JSON and encrypted account JSON are correctly distinguished.
- PNG fixtures generated by TypeScript decode in Rust with the expected backup identity.
- Desktop ZIP backup imports; malformed/oversized archives and mismatched JSON/PNG identities fail safely.
- `.mjkkey` imports locked, then unlocks only with the correct existing passphrase.
- Single-key export and bulk ZIP export preserve canonical MJKKEY binary bytes and leave all exported in-memory accounts locked.
- Contacts-only ZIP export and individual contact JSON export contain the same validated normalized contact records.
- Encrypted account JSON imports and unlocks with the correct existing passphrase.
- Wrong passphrase, truncated file, unknown version, malformed CBOR, and tampered account data produce safe errors.
- Accounts missing Ed25519 or ML-DSA-87 cannot use the default hybrid profile.
- Imported/new account can sign after unlocking and locks again according to policy.
- No mnemonic, passphrase, or private key appears in process arguments, environment, logs, or temporary plaintext files.

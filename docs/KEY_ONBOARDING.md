# Majik Key Onboarding and Compatibility

## Purpose

A supported Majik Key account supplies the private signing keys used by the LibreOffice extension. Account creation, import, key provisioning, unlocking, and persistence are performed by the local Rust bridge; Python/UNO presents the native LibreOffice workflow and passes structured requests.

This guide describes the implementation currently present in the 1.0.0 source baseline. It distinguishes recovery material from an existing encrypted account and documents the profile-specific key requirements.

## Create a new Majik Key

The native account wizard has four stages:

1. **Account Setup** — enter an account label, new vault passphrase, recovery phrase length (12 or 24 words), and mnemonic language.
2. **Signing Keys** — choose a recommended signing profile or a Custom signing mix. The core Ed25519 and ML-DSA-87 signing keys are always included; the selected profile can add other supported signing keys.
3. **Recovery Phrase** — reveal the generated phrase privately, store it offline, and confirm that it has been saved.
4. **Confirm** — enter the randomly requested recovery words. The bridge creates the account only after the confirmation succeeds.

The recovery phrase is the root recovery secret. Anyone who obtains it may recover the account. Do not send it to another person, store it in the document, put it in the signature sidecar, or include it in logs or diagnostics.

The vault passphrase protects the local encrypted account representation. It does not change the identity derived from the phrase.

## Signing profiles and key provisioning

The account wizard exposes the profiles returned by the Rust bridge:

| Profile | Signing keys provisioned in addition to the core pair |
| --- | --- |
| **Hybrid Standard** | None; core Ed25519 + ML-DSA-87 satisfies this profile. |
| **Hybrid Light** | ML-DSA-44; core keys remain included. |
| **PQ Hybrid Compact** | SLH-DSA-SHA2-128S; core keys remain included. |
| **Maximum Post-Quantum** | SLH-DSA-SHAKE-256S; core keys remain included. |
| **Custom** | User-selected supported post-quantum signing keys in addition to the core pair. |

The built-in signature algorithm sets are:

- Hybrid Standard: `classic:ed25519` + `pq:ml-dsa-87`.
- Hybrid Light: `classic:ed25519` + `pq:ml-dsa-44`.
- PQ Hybrid Compact: `pq:ml-dsa-87` + `pq:slh-dsa-sha2-128s`.
- Maximum Post-Quantum: `pq:ml-dsa-87` + `pq:slh-dsa-shake-256s`.

Custom selection is limited to signing algorithms supported by both the installed Majik Key key catalog and Majik Signature handler registry. At least one post-quantum algorithm is required. Key-agreement/encryption algorithms such as ML-KEM and Web3 wallet options are not document-signature algorithms and are not offered as signing choices.

See [Signing Profiles](./SIGNATURE_PROFILES.md) for the algorithm sets, validation rules, and expected-signer compatibility.

## Supported import sources

| User input | Meaning | Import behavior |
| --- | --- | --- |
| 12- or 24-word recovery phrase | Root recovery material | Validates the phrase and creates a new encrypted account using a new vault passphrase. |
| Mnemonic recovery JSON | Plaintext recovery phrase plus backup metadata | Creates a new encrypted account using a new vault passphrase. |
| JSON-only recovery ZIP | Supported JSON recovery archive | Creates a new encrypted account using a new vault passphrase. ZIPs containing PNG are rejected. |
| Encrypted account JSON | Existing encrypted account | Preserves the existing vault, imports locked, and requires the existing passphrase to unlock. |
| `.mjkkey` | Existing encrypted account in MJKKEY binary format | Preserves the existing vault, imports locked, and requires the existing passphrase to unlock. |
| Majik Key PNG backup | Recovery backup image | Unsupported until a compatible Rust MajikByte PNG codec passes cross-language interoperability tests. |

The bridge classifies JSON by validated schema and file magic, not by filename suffix. Mnemonic backup JSON and encrypted account JSON are different formats even though both may use a `.json` extension.

Majik Contact PNG cards are a separate format and are supported by the trusted-contact manager. Do not confuse them with Majik Key account-recovery PNG files.

## Existing encrypted account imports

Encrypted account JSON and MJKKEY preserve the existing encrypted account identity and key material. The bridge imports the account locked. The user unlocks it with the original account passphrase; the importer must not silently replace the vault with a new passphrase or derive a different identity.

MJKKEY is a serialization container, not an additional encryption layer. The account's encrypted secret material remains protected by its existing vault passphrase. SQLCipher provides whole-database encryption for local persistence.

Mnemonic recovery sources behave differently: a direct phrase, mnemonic backup JSON, or supported JSON-only ZIP is used to derive a fresh local vault with a new passphrase.

## Direct mnemonic entry

The bridge supports 12- and 24-word BIP-39 phrases and reports supported mnemonic languages through its capabilities response. Invalid word counts, unsupported languages, invalid phrases, and derivation errors are rejected by the Rust layer. The phrase is sent through the local JSONL request body; it is not passed as a process argument or environment variable.

## Account readiness for signing

An account may be imported and unlocked but still lack a key required by the selected signing profile. The bridge reports available signing algorithms and checks selected account, unlocked state, and required private keys again when a signing operation arrives.

For example:

| Selected profile | Required signing keys |
| --- | --- |
| Hybrid Standard | `classic:ed25519`, `pq:ml-dsa-87` |
| Hybrid Light | `classic:ed25519`, `pq:ml-dsa-44` |
| PQ Hybrid Compact | `pq:ml-dsa-87`, `pq:slh-dsa-sha2-128s` |
| Maximum Post-Quantum | `pq:ml-dsa-87`, `pq:slh-dsa-shake-256s` |
| Custom | Every selected algorithm ID |

If an account does not satisfy the chosen profile, the operation must fail safely. The extension must not silently switch the user to a weaker or different profile. An encrypted account backup alone cannot recreate missing seed-derived keys when the original recovery phrase is unavailable.

## Trusted Majik Contacts

A Majik Contact is a public verification identity, not a local account and not a source of private signing keys. Contacts are imported from validated Majik Contact JSON records or MajikBytes PNG contact cards.

Expected-signer eligibility depends on the algorithm set of the new envelope. The contact must contain a public key for every algorithm selected in the signing profile. A contact that supports Hybrid Standard may not necessarily support Maximum Post-Quantum, for example.

The bridge rejects self-contacts whose fingerprint or supported signing public key matches a local account. Public-key-fragment search executes in Rust and returns matching contact IDs, not public-key bytes.

## Local storage and portable export

The bridge stores accounts, contacts, and application state in one SQLCipher-encrypted database under the operating-system-specific user-local application-data directory.

- Account rows contain canonical passphrase-protected MJKKEY binary data.
- Contact rows contain validated public-only Majik Contact records.
- Legacy encrypted account and contact files are validated, migrated, committed, and read back before the original source is removed.
- The bridge fails closed on a wrong database key, a corrupt database, or an unsupported newer schema. It does not fall back to plaintext SQLite.

The database key is derived from the OS machine identifier using SHA-256 and an application-specific domain string. A machine identifier is not a secret; this is machine-bound at-rest encryption, not protection against a local attacker who can read that identifier. A machine-ID change may make the database inaccessible. OS credential-store integration is not implemented.

The account manager supports:

- Exporting one selected account as a standalone locked `.mjkkey` file.
- Exporting all data, keys only, or contacts only as a ZIP archive.
- Importing the exported account/contact records into another compatible installation.

The trusted-contact manager can export one selected contact as normalized JSON. Bulk ZIP exports contain a manifest, MJKKEY account entries, and public contact JSON entries. The ZIP archive itself is **not password-encrypted**; each MJKKEY entry retains its existing account passphrase protection. Protect the archive because it contains contact names, fingerprints, and public-key metadata.

The current account manager does not export a plaintext mnemonic recovery phrase or create the full desktop backup ZIP/PNG bundle. Keep the original recovery phrase separately.

## Session and secret handling

- Select an account explicitly. Selection does not imply that it is unlocked.
- Unlock only when an operation needs private signing material.
- Lock the account when finished; the bridge also locks accounts during shutdown.
- Recovery phrases and passphrases travel only in local JSONL stdin request bodies.
- Do not put secrets in argv, environment variables, UNO preferences, logs, telemetry, or temporary plaintext files.
- The Rust bridge owns derivation, signing-key access, encrypted storage, and import validation. Python/UNO must not perform cryptographic operations.

## Supported behavior and remaining gaps

Implemented: guided create/import flows, phrase confirmation, profile-aware key provisioning, multiple account management, SQLCipher persistence and migration, MJKKEY and contact exports, and bulk ZIP data export.

Not currently implemented:

- Majik Key PNG recovery import/export.
- ZIP recovery archives containing PNG.
- Plaintext mnemonic recovery-backup export.
- OS credential-store-backed protection for the SQLCipher database key.

See [Project Checklist](../CHECKLIST.md) for the current development and release gates.

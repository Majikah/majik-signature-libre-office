# Local Rust Bridge Protocol v1

## Transport

The bridge is a child process controlled by the LibreOffice extension.

- One UTF-8 JSON object per stdin line.
- One UTF-8 JSON response per stdout line.
- The extension launches a fixed executable path with a fixed argument array; no shell interpolation.
- Secrets are sent only through JSONL stdin. They must never appear in argv, environment variables, UNO preferences, logs, or temporary files.
- Stdout is protocol-only. Stderr diagnostics must not include request payloads.
- EOF and shutdown lock all in-memory account objects before process exit.
- Request lines are limited to 44 MiB; decoded account import payloads are limited to 32 MiB and contact JSON imports to 16 MiB.

## Request envelope

    {
      "protocol_version": 1,
      "request_id": "optional-client-correlation-id",
      "op": "capabilities"
    }

The op property selects a command. A protocol mismatch returns unsupported_protocol. Malformed JSON or an unknown operation returns invalid_request.

## Operations

| Operation | Required fields | Behavior |
| --- | --- | --- |
| capabilities | — | Reports protocol and SDK versions, wordlists, import formats, supported signing algorithms, built-in profile presets, supported document modules, storage capabilities, and size limits. |
| mnemonic_generate | word_count, language | Generates a 12- or 24-word recovery phrase. The response is sensitive. |
| account_create | mnemonic, passphrase, language, optional label, keys | Derives and stores a new encrypted account. Optional key IDs add supported signing algorithms to the core Ed25519 and ML-DSA-87 keys. |
| account_import | data_base64, optional new_passphrase, label, language, keys | Imports mnemonic recovery JSON, JSON-only ZIP, encrypted account JSON, or MJKKEY. Recovery sources also require new_passphrase; optional label, language, and supported signing key IDs are accepted where applicable. Existing encrypted accounts retain their current vault and import locked. |
| account_list | — | Lists non-secret local account summaries and current selection. |
| account_select | fingerprint | Selects an account without unlocking it. |
| account_rename | fingerprint, label | Renames the non-secret local account label and persists the encrypted vault without unlocking it. |
| account_readiness | optional fingerprint | Reports lock state, available key IDs, missing default signing keys, and readiness for the account's required core signing keys. |
| account_unlock | fingerprint, passphrase | Unlocks one local account in memory. |
| account_lock | fingerprint | Locks an account and clears the key store's decrypted secret material. |
| account_export | fingerprint, format | Exports encrypted account JSON or an MJKKEY container. MJKKEY export locks the account first and confirms the resulting lock state. |
| data_export | scope, output_path | Writes a no-overwrite ZIP backup containing all data, keys only, or contacts only. Key entries are locked passphrase-protected MJKKEY binaries; contacts are normalized public-only JSON. Includes a manifest. |
| account_remove | fingerprint | Locks the account and deletes its encrypted MJKKEY database row. |
| sign_document_detached | source_path, optional overwrite_sidecar, expected_contact_ids, valid_until, existing_sidecar_path | Creates a new detached V2 envelope using the selected unlocked default-hybrid issuer and optional Majik Contact allowlist/expiry, or appends the selected key to an explicitly supplied unsealed envelope when existing_sidecar_path is supplied. The sidecar may be stored separately from the document. Append requires the exact original document bytes and an outstanding allowlisted signer; only the selected sidecar is replaced atomically. |
| inspect_document_detached | sidecar_path | Reads and validates a detached envelope and returns the issuer, signed/pending expected signer state, seal state, and technical envelope information without modifying the sidecar. |
| seal_document_detached | sidecar_path | Seals only a completed, unsealed envelope when the selected local account is the original issuer. Creates a separate non-overwriting Sealed_ sidecar and preserves the original. |
| contact_list | — | Lists locally stored Majik Contact identities without exposing their public-key bytes. |
| contact_import | data_base64 | Validates and imports a Majik Contact record/contact-card JSON or a MajikBytes PNG contact card (integrity-checked PNG, Base64 gzip invite, bounded decompression, then strict card validation). Rejects local-account fingerprints and signing public keys. |
| contact_export | id | Exports one normalized Majik Contact record as portable JSON. |
| contact_remove | id | Removes the trusted contact without changing any local Majik Key account. |
| verify_document_detached | source_path, optional sidecar_path, verification_mode | Verifies the document using exactly one selected identity source: embedded envelope keys (tofu), one local account (account), or one contact (contact). |
| verify_document_revision_history | source_path, revision_paths, optional sidecar_path, verification_mode | Performs archive-assisted revision verification using the same explicit identity source. |
| shutdown | — | Locks all in-memory accounts and terminates the process. |

## Recovery vs existing-account import

Mnemonic backup JSON and supported ZIP recovery backups contain plaintext recovery words. They derive a fresh encrypted local account and require a new vault passphrase.

Encrypted account JSON and MJKKEY contain an existing encrypted vault. They preserve account identity and encrypted key material, import locked, and require the existing passphrase in a separate unlock operation.

The bridge detects these types using magic bytes and validated content shape, not filename suffix. A JSON object with both or neither supported schema is rejected.

## Portable data exports

The account manager offers three bulk ZIP scopes: all data, keys only, and contacts only. A backup contains a `manifest.json`, one `.mjkkey` entry per account under `keys/`, and one normalized contact JSON entry per contact under `contacts/`. Archive paths are opaque URL-safe encodings of the key fingerprint/contact ID, not user-controlled labels.

Each key is explicitly locked before its MJKKEY bytes are serialized. The MJKKEY container remains protected by that key's existing account passphrase. Contact JSON contains public verification keys and contact metadata. The ZIP archive itself is not password-encrypted, so users should protect the exported archive as they would any backup containing contact information.

The Rust bridge writes ZIP exports to a user-selected absolute local path using a private temporary file and an atomic no-overwrite commit. It validates the destination directory, rejects existing destinations, and limits exports to 512 records and 256 MiB of combined uncompressed record data. A failed or cancelled export does not replace an existing destination. Single-key export remains available as a standalone `.mjkkey`; single-contact export remains available as a standalone JSON file.

## PNG and ZIP integrity

The Rust Majik Key crate exposes a host-provided PngCodec trait but does not bundle the MajikByte codec. Direct PNG import is therefore reported as unsupported.

The upstream ZIP reader can skip a PNG payload when no codec is supplied and still return the JSON backup. That fallback is not acceptable when both are present because they may describe different recovery material. The bridge first inspects ZIP entries and rejects archives containing a PNG signature. JSON-only ZIP backups remain supported. Full ZIP support with PNG is gated on a Rust codec plus cross-language fixtures for matching and mismatched JSON/PNG pairs.

## Signing readiness and detached LibreOffice file signing

The default hybrid signing profile requires:

- classic:ed25519
- pq:ml-dsa-87

The readiness flag is true only when the account is unlocked and both key IDs exist. The bridge checks these conditions again when a signing request arrives; the dashboard's enabled state is not an authorization boundary.

### sign_document_detached

Request:

    {"protocol_version":1,"request_id":"r2","op":"sign_document_detached","source_path":"/absolute/local/path/report.odt"}

The operation:

- Requires an absolute local path to a regular file and rejects a final-component symlink/reparse point.
- Uses the currently selected account. The account must be unlocked and contain both default hybrid private keys.
- Streams the exact source bytes through the Majik Signature V2 detached-signing API. The source is not rewritten and existing embedded data is not stripped.
- Is capped at 100 GiB per document and uses bounded-memory streaming.
- Rechecks source file identity, size, and modification state before committing output.
- Creates an adjacent `<filename>.mjksig` sidecar using a temporary file and no-clobber commit. An existing sidecar is never replaced.

Success includes `sidecar_path`, `bytes_processed`, `signer_id`, and `source_modified: false`. The signer fingerprint is operation metadata, not an independent trust decision.

Stable error codes include `no_account_selected`, `account_locked`, `signing_keys_missing`, `invalid_document_path`, `document_not_found`, `document_not_regular`, `document_too_large`, `document_changed_during_signing`, `sidecar_exists`, and `sidecar_write_failed`.

The LibreOffice adapter supports saved local Writer, Calc, Impress, and Draw documents. Signing is format-agnostic: it streams the exact saved file bytes without parsing the office document format. The project owner has confirmed installed signing and verification for Writer and Calc; Impress and Draw still require interactive installed-build validation. Math and other modules, live progress, and in-flight cancellation are not implemented by this integration.

## Module support and timestamp provenance

The Python adapter recognizes Writer, Calc, Impress, and Draw through their LibreOffice document services. The Rust bridge is module-neutral and signs/verifies exact saved file bytes; it does not parse or validate the internal ODF/OOXML structures. The owner-confirmed installed test currently covers Writer and Calc. Impress and Draw have adapter-level test coverage but still need real interactive validation.

Signing and verification responses identify generated timestamps as `local_system_clock`. These values are not TSA/RFC 3161 attestations. UI relative-time labels and absolute hover help are presentation-only.

## Detached LibreOffice file verification

### verify_document_detached

Request:

    {"protocol_version":1,"request_id":"r3","op":"verify_document_detached","source_path":"/absolute/local/path/report.odt","verification_mode":"tofu"}
    {"protocol_version":1,"request_id":"r3a","op":"verify_document_detached","source_path":"/absolute/local/path/report.odt","verification_mode":"account","account_fingerprint":"<selected local account fingerprint>"}
    {"protocol_version":1,"request_id":"r3b","op":"verify_document_detached","source_path":"/absolute/local/path/report.odt","verification_mode":"contact","contact_id":"<selected trusted contact id>","sidecar_path":"/absolute/local/path/recovered-signature.mjksig"}

The bridge resolves the adjacent sidecar as report.odt.mjksig unless the request includes an explicit sidecar_path. An explicit sidecar path is intended for moved or incorrectly paired artifacts; the bridge independently validates it as a separate regular local file. The operation:

- Requires an absolute path to an unchanged local regular file and rejects final-component symlinks/reparse points.
- Opens the selected or adjacent sidecar as a regular local file and rejects symlinks, special files, source/sidecar aliasing, missing files, malformed envelopes, and oversized sidecars.
- Streams the exact current document bytes through the V2 signature records associated with the latest revision using 1 MiB chunks; documents are capped at 100 GiB.
- Verifies older records as signed commitments against the envelope revision chain. This checks the signature over the digest but does not claim to verify unavailable historical file bytes.
- Checks envelope structure, policy integrity, revision integrity, version-chain integrity, and seal integrity when a seal is present.
- Uses only the identity source named by verification_mode. The default is "tofu" for older clients that omit the field.
- In "tofu" mode, verifies against the public keys embedded in the envelope only. It does not load local accounts or contacts as trust sources.
- In "account" mode, requires account_fingerprint (or the currently selected account when omitted) and uses that one account only when the fingerprint and signing key set match a signer record.
- In "contact" mode, requires contact_id and uses that one saved Majik Contact only when its fingerprint and signing key set match a signer record. The contact is rechecked against all local accounts before verification.
- Signers not matching the single selected account/contact still use their envelope keys for integrity verification and remain untrusted.
- Rechecks source file identity, size, and modification state. It does not modify the source or sidecar.

The operation accepts at most 32 signer records and 16 MiB sidecars. The optional sidecar_path must be absolute and resolve to a separate regular local file; it is opened without following the final symlink/reparse point and rechecked after verification. For multi-revision envelopes it verifies the latest document and reports older signature records as commitment-only until prior file bytes are supplied. The response includes revision_count, history_verification_status, history_verification_complete, historical_revisions, and archive_files.

Success includes:

- integrity_valid: all applicable cryptographic and envelope-integrity checks passed.
- identity_trusted: every signer matched the selected account/contact identity. It is false in TOFU mode.
- trust_status: identity_pinned, partially_trusted, integrity_only, or invalid.
- signatures: per-signer validity, key_source (caller, trusted_store, or embedded), algorithm list, timestamp, revision version, and verification level.

An integrity_only result is not an identity assertion. Embedded public keys can verify cryptographic integrity but do not independently establish who controls those keys. A selected account or contact that does not match a signer does not make that signer trusted. TOFU intentionally performs no independent identity check. A contact match is reported with key_source=trusted_store; a selected local account match retains key_source=caller.

Stable errors include signature_sidecar_missing, signature_sidecar_not_regular, signature_sidecar_invalid, signature_envelope_invalid, invalid_signature_sidecar_path, signature_sidecar_is_document, document_too_large, and document_changed_during_verification.

### Explicit sidecar selection

For a moved, renamed, or incorrectly paired sidecar, the extension may ask the user to select another file and send its absolute path in sidecar_path. This field is optional for both verification operations; older clients that omit it continue to use the adjacent sidecar. A selected sidecar is never copied, moved, renamed, or overwritten by verification.

The selected path must resolve to a regular local file separate from the document. The bridge rejects symbolic links/reparse points, special files, and paths that identify the document itself. It enforces the same 16 MiB limit, parses and validates the envelope, verifies the exact current document bytes, and checks the sidecar's identity and modification state after processing. A different candidate is not accepted merely because it was selected; its signatures must verify against the open document.

### verify_document_revision_history

Request:

    {"protocol_version":1,"request_id":"r4","op":"verify_document_revision_history","source_path":"/absolute/local/path/report.odt","revision_paths":["/absolute/local/path/report-v1.odt"],"verification_mode":"account","account_fingerprint":"<selected account fingerprint>"}

The extension sends only absolute file paths selected by the user. The bridge independently validates each file, streams it through every hash algorithm needed by the revision chain, and matches its digest to the signed revision content hashes. A matching historical file is then checked against the signature records associated with that revision. Filenames and selection order are not trusted as evidence.

The bridge accepts at most 127 historical files, 100 GiB aggregate and 100 GiB per file. Files must be distinct paths and must not be the current document or sidecar. Symlinks/reparse points and special files are rejected. Files are rechecked for identity and modification during processing. An unmatched file is reported as unmatched; it does not alter or invalidate the cryptographic status of the latest document, but historical coverage remains incomplete.

The UNO adapter supports saved, unchanged local Writer, Calc, Impress, and Draw documents. It does not save pending edits during verification; users must save first. Read-only documents may be verified. Math and other modules and embedded-envelope verification are not included.

## Response envelope

Success:

    {"protocol_version":1,"request_id":"r1","ok":true,"result":{}}

Failure:

    {"protocol_version":1,"request_id":"r1","ok":false,"error":{"code":"account_not_found","message":"The requested local account was not found."}}

Clients branch on stable error codes, not English error messages.

## Key storage and removal

The bridge stores all local accounts, contacts, and application persistence in the SQLCipher database `majik-signature.sqlite3` under the operating-system-specific user-local application-data directory. Account rows contain canonical MJKKEY binary BLOBs; they are not stored as `MajikKeyJSON`. Existing encrypted account JSON, standalone `.mjkkey`/`.mjkey` files, and contact JSON files are validated and migrated on startup before legacy sources are removed.

Removing an account locks it in memory and deletes its database row. This is not forensic erasure from WAL files, snapshots, backups, filesystem journals, or SSD wear-leveling. It does not delete any exports, recovery phrases, or external backups.

Uninstalling the LibreOffice extension does not remove the SQLCipher database. LibreOffice's `ExtensionManager` exposes `XModifyBroadcaster` notifications for changes to the deployed extension set, but the broadcaster documents that notifications are posted immediately after the modification; it is not a pre-removal veto hook. The `XExtensionManager.removeExtension()` API likewise exposes no extension-provided cancellation callback. Users should export a backup before uninstalling or moving to another machine. See the [LibreOffice ExtensionManager API](https://api.libreoffice.org/docs/idl/ref/singletoncom_1_1sun_1_1star_1_1deployment_1_1ExtensionManager.html) and [XModifyBroadcaster API](https://api.libreoffice.org/docs/idl/ref/interfacecom_1_1sun_1_1star_1_1util_1_1XModifyBroadcaster.html).

## Secret handling

- Secret strings are deserialized into a zeroizing wrapper without a Debug implementation.
- The raw JSONL request buffer is zeroized after parsing.
- Decoded import bytes and response buffers use zeroizing storage where available.
- Mnemonic generation returns recovery words by design; the UI must keep them transient and clear them when the recovery flow ends.
- New account vaults are stored as passphrase-encrypted MJKKEY binary containers; legacy encrypted account JSON remains readable and is migrated on load.
- The SQLCipher contacts table stores validated Majik Contact JSON identities with public verification keys only. Contact records are bounded, schema-validated, and are never populated automatically from embedded signature data.
- The bridge rejects a contact when its fingerprint or any supported signing public key matches one of the user's locally stored accounts. Verification rechecks this rule if a new account is imported after a contact was saved.
- The upstream MJKKEY serializer locks the account before export.
- Removing an account row is not forensic erasure. Standalone MJKKEY exports remain protected by their existing account passphrase; contact JSON exports contain public identity data. The bulk ZIP is not password-encrypted.


## Trusted contact public-key search

The optional `contact_search` operation accepts a query string and returns only matching saved contact IDs:

```json
{"protocol_version":1,"op":"contact_search","query":"AQIDBAUG"}
```

Response:

```json
{"protocol_version":1,"request_id":"...","ok":true,"result":{"contact_ids":["contact-id"]}}
```

The local bridge searches the saved public keys in standard Base64, URL-safe Base64, and hexadecimal form. The query must contain at least eight non-whitespace characters. Public-key bytes are never returned to the UI. The UI combines these ID matches with its local name, contact-ID, and fingerprint ranking.

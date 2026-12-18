# Majik Signature local Rust bridge

This is the local Rust process used by the LibreOffice extension to call the existing Majik Key and Majik Signature SDKs. It uses newline-delimited JSON on stdin/stdout and is not a network service.

## Current implementation

The bridge implements the Rust-side Majik Key lifecycle, detached V2 signing/verification for saved local LibreOffice documents, sequential expected-signer append, envelope inspection, and issuer sealing:

- Generate 12- and 24-word recovery phrases using Majik Key-supported BIP-39 languages.
- Create a new encrypted local account from a user-supplied or generated phrase.
- Import mnemonic recovery JSON and ZIP archives containing JSON but no PNG.
- Import encrypted account JSON and portable MJKKEY containers without changing their existing passphrase.
- List, select, unlock, lock, export a selected account as a locked `.mjkkey`, and remove local accounts.
- Export all data, keys only, or contacts only as a portable ZIP backup; export one trusted contact as portable JSON.
- Report supported signing algorithms and built-in profile requirements from the Majik Signature registry, and check readiness for the profile selected by the caller.
- Sign the exact saved bytes of a supported local Writer, Calc, Impress, or Draw document through the Majik Signature V2 streaming detached-signing API, with optional RFC 3339 expiry and a Majik Contact expected-signer allowlist.
- Append each outstanding expected signer to the existing detached V2 envelope using bounded-memory reader hashing; verify the document still matches the issuer's original signed bytes before atomically replacing the sidecar.
- Inspect an existing envelope's issuer and signed/pending signer state without changing it.
- Seal a completed envelope only when every expected signer has signed and the selected account is the original issuer; create a separate Sealed_ sidecar without overwriting the unsealed original.
- Verify latest document bytes and historical signer commitments in adjacent or explicitly selected `.mjksig` sidecars for supported local Writer, Calc, Impress, and Draw documents.
- Optionally verify retained historical revisions by matching streaming digests to the sidecar revision chain and verifying the associated signatures.
- Create an adjacent `.mjksig` sidecar atomically without overwriting an existing artifact. When continuing a multi-signer envelope, append to the explicitly selected `.mjksig` path; it may be stored separately from the document.
- Recheck source file identity and metadata around signing; reject symlink/reparse-point sources.
- Persist passphrase-encrypted Majik Key accounts as canonical MJKKEY binary BLOBs in one SQLCipher database; do not store `MajikKeyJSON` as the account persistence format.
- Store validated public-only Majik Contact records in the same encrypted database; reject self-contacts and require expected contacts to contain every algorithm selected for the new envelope.

Not yet implemented: MajikByte PNG account-recovery codec, ZIP files containing PNG, live progress and in-flight cancellation, and OS credential-store integration. The Python adapter recognizes Writer, Calc, Impress, and Draw; the project owner has confirmed installed signing/verification for Writer and Calc, while Impress and Draw still need interactive validation. The initial automatic OXT release workflow builds Windows x86-64 and Linux x86-64 into one universal package; macOS is an optional future target. Current PR CI does not run installed-LibreOffice integration tests; see `docs/OXT_PACKAGING.md`.

## Build and test

Run from this directory:

    cargo fmt --all -- --check
    cargo test --all-targets
    cargo clippy --all-targets -- -D warnings
    cargo build --release

The current GitHub Actions workflows run Python/UNO shell checks on Ubuntu and Windows, Rust bridge checks on Windows only, and the TypeScript release-tooling type-check on Ubuntu. The release workflow separately builds the Windows and Linux native bridges and assembles the universal OXT from a version tag or workflow dispatch.

## Process lifecycle

Start the binary and keep it alive while the UI needs its in-memory unlocked accounts:

    ./target/release/majik-signature-office-bridge

One JSON request is sent per stdin line, and one response is returned per stdout line. Stdout is reserved for protocol data. Diagnostics use stderr and must not contain request contents.

On EOF or a shutdown request, the bridge locks every account before exiting. The LibreOffice extension should launch the fixed executable with a fixed argument array; do not use a shell.

## Request samples

Capabilities:

    {"protocol_version":1,"request_id":"r1","op":"capabilities"}

Generate a phrase:

    {"protocol_version":1,"request_id":"r2","op":"mnemonic_generate","word_count":24,"language":"en"}

Create a local account:

    {"protocol_version":1,"request_id":"r3","op":"account_create","mnemonic":"<12 or 24 words>","passphrase":"<new passphrase>","label":"Office signing","language":"en"}

Import selected file bytes (Base64-encoded in memory by the extension):

    {"protocol_version":1,"request_id":"r4","op":"account_import","data_base64":"<base64 file bytes>","new_passphrase":"<new passphrase for recovery material>"}

For encrypted account JSON and MJKKEY, omit new_passphrase. They retain the existing vault and are imported locked; use account_unlock with the existing passphrase.

Other operations:

    {"protocol_version":1,"op":"account_list"}
    {"protocol_version":1,"op":"account_select","fingerprint":"<fingerprint>"}
    {"protocol_version":1,"op":"account_readiness"}
    {"protocol_version":1,"op":"account_unlock","fingerprint":"<fingerprint>","passphrase":"<existing passphrase>"}
    {"protocol_version":1,"op":"account_lock","fingerprint":"<fingerprint>"}
    {"protocol_version":1,"op":"account_export","fingerprint":"<fingerprint>","format":"mjkkey"}
    {"protocol_version":1,"op":"data_export","scope":"all","output_path":"/absolute/local/path/majik-signature-backup.zip"}
    {"protocol_version":1,"op":"account_remove","fingerprint":"<fingerprint>"}
    {"protocol_version":1,"op":"sign_document_detached","source_path":"/absolute/local/path/report.odt"}
    {"protocol_version":1,"op":"sign_document_detached","source_path":"/absolute/local/path/Signed_report.odt","existing_sidecar_path":"/absolute/local/path/Signed_report.odt.mjksig"}
    {"protocol_version":1,"op":"sign_document_detached","source_path":"/absolute/local/path/report.odt","existing_sidecar_path":"/absolute/local/path/received/issuer-envelope.mjksig"}
    {"protocol_version":1,"op":"sign_document_detached","source_path":"/absolute/local/path/report.odt","expected_contact_ids":["contact-alice","contact-bob"],"valid_until":"2027-01-15T08:30:00.000Z"}
    {"protocol_version":1,"op":"inspect_document_detached","sidecar_path":"/absolute/local/path/Signed_report.odt.mjksig"}
    {"protocol_version":1,"op":"seal_document_detached","sidecar_path":"/absolute/local/path/Signed_report.odt.mjksig"}
    {"protocol_version":1,"op":"verify_document_detached","source_path":"/absolute/local/path/report.odt"}
    {"protocol_version":1,"op":"verify_document_detached","source_path":"/absolute/local/path/report.odt","sidecar_path":"/absolute/local/path/recovered-signature.mjksig"}
    {"protocol_version":1,"op":"verify_document_revision_history","source_path":"/absolute/local/path/report.odt","revision_paths":["/absolute/local/path/report-v1.odt"]}
    {"protocol_version":1,"op":"contact_list"}
    {"protocol_version":1,"op":"contact_import","data_base64":"<base64-encoded Majik Contact JSON or PNG file bytes>"}
    {"protocol_version":1,"op":"contact_export","id":"<contact id>"}
    {"protocol_version":1,"op":"contact_remove","id":"<contact id>"}
    {"protocol_version":1,"op":"verify_document_detached","source_path":"/absolute/local/path/report.odt","verification_mode":"tofu"}
    {"protocol_version":1,"op":"verify_document_detached","source_path":"/absolute/local/path/report.odt","verification_mode":"account","account_fingerprint":"<account fingerprint>"}
    {"protocol_version":1,"op":"verify_document_detached","source_path":"/absolute/local/path/report.odt","verification_mode":"contact","contact_id":"<contact id>"}
    {"protocol_version":1,"op":"shutdown"}

## Import classification

The bridge uses file magic and validated JSON schema rather than filename extension.

Majik Contact imports additionally accept the desktop contact-card PNG format. The bridge validates the MajikBytes v1 PNG sentinel and SHA3-512 footer, extracts the UTF-8 invite string, decodes its Base64 gzip payload with a 16 MiB decompressed JSON cap, and then runs the same strict Majik Contact card/record validator. This is separate from Majik Key account-backup PNG import, which remains unsupported.

| Source | Behavior |
| --- | --- |
| Direct 12/24-word phrase | Create a fresh encrypted local account with a new passphrase. |
| Mnemonic backup JSON | Create a fresh encrypted local account with a new passphrase. |
| ZIP with backup.json and no PNG | Create a fresh encrypted local account with a new passphrase. |
| Encrypted account JSON | Preserve account identity; import locked and unlock with the existing passphrase. |
| MJKKEY | Preserve account identity; import locked and unlock with the existing passphrase. |
| MajikByte PNG | Rejected until a Rust PngCodec passes cross-language tests. |
| ZIP containing PNG | Rejected until PNG can be decoded and checked against backup.json. |

The upstream Rust Majik Key crate exposes a PngCodec trait but does not bundle the MajikByte codec. Its ZIP reader can skip a PNG when no codec is present and return a JSON copy. That is not acceptable if both recovery entries exist because they may disagree. This bridge checks for PNG entries and refuses such archives.

## Default signing readiness

The bridge exposes the Hybrid Standard, Hybrid Light, PQ Hybrid Compact, and Maximum Post-Quantum presets through `capabilities`. A Custom set is also accepted when every selected identifier resolves through the installed Majik Key and Majik Signature registries and at least one post-quantum algorithm is included. Hybrid Standard is the default when the request omits `signature_algorithms`. The bridge checks the selected account's unlocked state and required private keys again when a detached signing operation arrives. The result's signer fingerprint is operation metadata, not an independent identity trust decision.

## Detached verification trust

The verify_document_detached operation streams the saved local document against its adjacent .mjksig sidecar by default. The optional sidecar_path request field allows an individual recovery attempt to use a user-selected moved or renamed sidecar. The selected path must be a separate regular local file; links/reparse points, special files, and the document itself are rejected. The candidate is still verified cryptographically against the exact saved document bytes, and verification never moves or overwrites it. The operation verifies the latest revision's actual bytes and checks older signer records as signed commitments; those historical records are not described as content-verified without their original files. The verify_document_revision_history operation accepts paths selected by the user, streams each retained file using the revision chain's hash algorithms, matches the digest to its signed revision, and verifies the corresponding signature records. The sidecar does not contain old document bytes, so the owner must retain and select prior copies. Historical inputs are bounded to 127 files and 100 GiB aggregate.

Verification takes one explicit mode: "tofu" uses only the envelope's embedded keys; "account" uses only the selected local Majik Key account; "contact" uses only the selected trusted contact. Signers that do not match the selected identity can still be cryptographically checked using envelope keys, but are not identity-trusted. The contact manager imports/exports Majik Contact records and card JSON, normalized through the majik-contact crate and stored as JSON text inside the SQLCipher-encrypted database. It never creates contacts by copying a local account. The bridge rejects any contact whose fingerprint or supported signing public key matches a local account.

## Security boundaries

- Secret fields deserialize into a wrapper without Debug or Serialize and are zeroized when dropped.
- Raw JSONL request, decoded import, and serialized response buffers use zeroizing storage.
- The generated mnemonic response is plaintext by design; the UI must keep it transient and clear it when the recovery flow ends.
- Account rows store the canonical binary output of `MajikKey::to_mjkkey()` in the `accounts.mjkey` BLOB column. The bridge does not persist `MajikKeyJSON`; the MJKKEY payload remains protected by the account passphrase, with SQLCipher adding whole-database encryption.
- Trusted contacts are validated Majik Contact JSON records containing public verification keys only. Their normalized JSON representation is stored in the encrypted database and is never inferred from embedded signature data.
- Accounts, contacts, and application state share one bridge-owned SQLCipher connection. The database uses WAL mode, secure-delete, a versioned schema, and owner-only POSIX directory/file permissions.
- The database key is derived from the OS machine identifier using SHA-256 and the application-specific domain `majikah-signature-libreoffice-sqlcipher-v1`. A machine identifier is not a secret: this is machine-bound encryption, not protection against a local attacker who can read the ID. A machine-ID change can make the database inaccessible; the bridge fails closed and does not fall back to plaintext storage.
- Contact imports reject the user's own account fingerprint or any matching signing public key. A selected contact is rechecked against local accounts before every verification.
- The bridge does not write mnemonics or passphrases to disk.
- Never put secrets in argv, environment variables, UNO preferences, logs, or temporary files.
- POSIX database directories are set to 0700 and database files to 0600. Windows files inherit the user-local directory ACL; no custom Windows ACL is claimed.
- Removing an account deletes its database row but does not promise forensic erasure from WAL files, snapshots, backups, filesystem journals, or SSD wear-leveling.
- Standalone `.mjkkey` and ZIP exports are created without overwriting an existing file. MJKKEY account blobs remain protected by their existing passphrase. ZIP archives themselves are not password-encrypted; contacts export as public JSON records.

Limits: 44 MiB JSONL line, 32 MiB decoded account import, 16 MiB decoded contact JSON import, 32 MiB MJKKEY vault files, 512 records and 256 MiB uncompressed data per bulk ZIP export; 5 MiB legacy encrypted account JSON inputs, 100 GiB per signed/verified document, 100 GiB aggregate historical inputs, 127 historical files, 16 MiB per detached sidecar, and 32 signer records per sidecar. Writer signing and verification are bounded-memory; the current request/response contract does not provide live progress events or in-flight cancellation. No network listener is opened.


## LibreOffice bundle layout

The UNO client resolves the installed extension root using LibreOffice's PackageInformationProvider and expects the platform-specific native helper at:

    bridge/bin/linux-x86_64/majik-signature-office-bridge
    bridge/bin/windows-x86_64/majik-signature-office-bridge.exe
    bridge/bin/macos-aarch64/majik-signature-office-bridge

The build/release process must stage only the binary matching the target package/platform, retain executable permissions on Unix, and include the helper checksum in release metadata. The UNO client does not search PATH or invoke a shell.


## Timestamp semantics

Signature and seal timestamps reported by the current integration are generated from the local system clock and include `timestamp_source=local_system_clock`. They are not TSA-attested timestamps. The UI may render them as relative local times with an absolute local date/time tooltip; this changes presentation only and does not change or strengthen the signed timestamp evidence.

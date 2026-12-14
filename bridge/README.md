# Majik Signature local Rust bridge

This is the local Rust process used by the LibreOffice extension to call the existing Majik Key and Majik Signature SDKs. It uses newline-delimited JSON on stdin/stdout and is not a network service.

## Current Phase 1 implementation

The bridge currently implements the Rust-side Majik Key lifecycle:

- Generate 12- and 24-word recovery phrases using Majik Key-supported BIP-39 languages.
- Create a new encrypted local account from a user-supplied or generated phrase.
- Import mnemonic recovery JSON and ZIP archives containing JSON but no PNG.
- Import encrypted account JSON and portable MJKKEY containers without changing their existing passphrase.
- List, select, unlock, lock, export, and remove local accounts.
- Report readiness for the default hybrid signing profile (Ed25519 + ML-DSA-87).
- Persist only passphrase-encrypted account JSON in the per-user data directory.

Not yet implemented: MajikByte PNG codec, ZIP files containing PNG, document signing/verification, OS credential-store integration, and reproducible .oxt packaging. The Python UNO account manager is implemented in source; a matching native binary still needs to be staged into the OXT at `bridge/bin/<os>-<arch>/`.

## Build and test

Run from this directory:

    cargo fmt --all -- --check
    cargo test --all-targets
    cargo clippy --all-targets -- -D warnings
    cargo build --release

The GitHub Actions workflow runs these checks on Linux and Windows.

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
    {"protocol_version":1,"op":"account_remove","fingerprint":"<fingerprint>"}
    {"protocol_version":1,"op":"shutdown"}

## Import classification

The bridge uses file magic and validated JSON schema rather than filename extension.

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

The default hybrid signing profile requires:

- classic:ed25519
- pq:ml-dsa-87

The bridge reports both key presence and whether the account is unlocked. This is a readiness check, not a trust or authorization decision. Signing is a later phase.

## Security boundaries

- Secret fields deserialize into a wrapper without Debug or Serialize and are zeroized when dropped.
- Raw JSONL request, decoded import, and serialized response buffers use zeroizing storage.
- The generated mnemonic response is plaintext by design; the UI must keep it transient and clear it when the recovery flow ends.
- Account files contain only the upstream Majik Key passphrase-encrypted account JSON.
- The bridge does not write mnemonics or passphrases to disk.
- Never put secrets in argv, environment variables, UNO preferences, logs, or temporary files.
- POSIX account directories are set to 0700 and files to 0600. Windows files inherit the user-local directory ACL; no custom Windows ACL is claimed.
- Removing an account unlinks the encrypted account file but does not promise forensic erasure from snapshots, journals, backups, or SSDs.

Limits: 44 MiB JSONL line, 32 MiB decoded import, 5 MiB encrypted account JSON. No network listener is opened.


## LibreOffice bundle layout

The UNO client resolves the installed extension root using LibreOffice's PackageInformationProvider and expects the platform-specific native helper at:

    bridge/bin/linux-x86_64/majik-signature-office-bridge
    bridge/bin/windows-x86_64/majik-signature-office-bridge.exe
    bridge/bin/macos-aarch64/majik-signature-office-bridge

The build/release process must stage only the binary matching the target package/platform, retain executable permissions on Unix, and include the helper checksum in release metadata. The UNO client does not search PATH or invoke a shell.

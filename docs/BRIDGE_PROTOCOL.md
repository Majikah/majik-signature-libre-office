# Local Rust Bridge Protocol v1

## Transport

The bridge is a child process controlled by the LibreOffice extension.

- One UTF-8 JSON object per stdin line.
- One UTF-8 JSON response per stdout line.
- The extension launches a fixed executable path with a fixed argument array; no shell interpolation.
- Secrets are sent only through JSONL stdin. They must never appear in argv, environment variables, UNO preferences, logs, or temporary files.
- Stdout is protocol-only. Stderr diagnostics must not include request payloads.
- EOF and shutdown lock all in-memory account objects before process exit.
- Request lines are limited to 44 MiB; decoded import payloads are limited to 32 MiB.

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
| capabilities | — | Reports protocol, SDK versions, wordlists, formats, and default hybrid key requirements. |
| mnemonic_generate | word_count, language | Generates a 12- or 24-word recovery phrase. The response is sensitive. |
| account_create | mnemonic, passphrase, language | Derives and stores a new encrypted account. Optional label. |
| account_import | data_base64 | Imports mnemonic recovery JSON, JSON-only ZIP, encrypted account JSON, or MJKKEY. Recovery sources also require new_passphrase; optional label and language. |
| account_list | — | Lists non-secret local account summaries and current selection. |
| account_select | fingerprint | Selects an account without unlocking it. |
| account_readiness | optional fingerprint | Reports lock state, available key IDs, missing default-hybrid signing keys, and readiness. |
| account_unlock | fingerprint, passphrase | Unlocks one local account in memory. |
| account_lock | fingerprint | Locks an account and clears the key store's decrypted secret material. |
| account_export | fingerprint, format | Exports encrypted account JSON or an MJKKEY container. |
| account_remove | fingerprint | Removes the local encrypted account file. |
| shutdown | — | Locks all in-memory accounts and terminates the process. |

## Recovery vs existing-account import

Mnemonic backup JSON and supported ZIP recovery backups contain plaintext recovery words. They derive a fresh encrypted local account and require a new vault passphrase.

Encrypted account JSON and MJKKEY contain an existing encrypted vault. They preserve account identity and encrypted key material, import locked, and require the existing passphrase in a separate unlock operation.

The bridge detects these types using magic bytes and validated content shape, not filename suffix. A JSON object with both or neither supported schema is rejected.

## PNG and ZIP integrity

The Rust Majik Key crate exposes a host-provided PngCodec trait but does not bundle the MajikByte codec. Direct PNG import is therefore reported as unsupported.

The upstream ZIP reader can skip a PNG payload when no codec is supplied and still return the JSON backup. That fallback is not acceptable when both are present because they may describe different recovery material. The bridge first inspects ZIP entries and rejects archives containing a PNG signature. JSON-only ZIP backups remain supported. Full ZIP support with PNG is gated on a Rust codec plus cross-language fixtures for matching and mismatched JSON/PNG pairs.

## Signing readiness

The default hybrid signing profile requires:

- classic:ed25519
- pq:ml-dsa-87

The readiness flag is true only when the account is unlocked and both key IDs exist. This phase only reports key readiness; signing and document trust checks are implemented later.

## Response envelope

Success:

    {"protocol_version":1,"request_id":"r1","ok":true,"result":{}}

Failure:

    {"protocol_version":1,"request_id":"r1","ok":false,"error":{"code":"account_not_found","message":"The requested local account was not found."}}

Clients branch on stable error codes, not English error messages.

## Secret handling

- Secret strings are deserialized into a zeroizing wrapper without a Debug implementation.
- The raw JSONL request buffer is zeroized after parsing.
- Decoded import bytes and response buffers use zeroizing storage where available.
- Mnemonic generation returns recovery words by design; the UI must keep them transient and clear them when the recovery flow ends.
- Only passphrase-encrypted account JSON is written to local storage.
- The upstream MJKKEY serializer locks the account before export.
- Removing an encrypted file is not forensic erasure.

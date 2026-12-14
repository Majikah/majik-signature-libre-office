# Python UNO and Rust Bridge Integration

## Process ownership

The Python component resolves the installed extension directory through LibreOffice's PackageInformationProvider. It launches only the matching executable shipped inside the extension package:

    bridge/bin/linux-x86_64/majik-signature-office-bridge
    bridge/bin/windows-x86_64/majik-signature-office-bridge.exe
    bridge/bin/macos-aarch64/majik-signature-office-bridge

The client does not search PATH, accept a user-supplied executable path, or construct shell commands. The child receives a fixed argument array with shell=False. Standard error is discarded by the UI client; diagnostics must never include request content.

The persistent process is shared by dashboard and account-manager actions within the LibreOffice Python runtime. This is intentional: unlock state belongs to the bridge's in-memory Majik Key account objects and would be lost if every request started a new process. The client sends a shutdown request at Python runtime exit. The Rust process locks all accounts before normal termination.

## JSONL contract

The UNO client uses protocol version 1. It performs a capabilities handshake when the process starts, assigns a unique request ID to every operation, serializes requests, and requires matching response IDs and protocol versions.

- Requests are UTF-8 JSON lines written to stdin.
- Responses are UTF-8 JSON lines read from stdout on a dedicated reader thread.
- Stderr is not used for protocol data.
- The Python client uses a bounded response line, a request timeout, and structured remote errors.
- The child process is never exposed as a listening service.

The client serializes calls under a lock so concurrent menu actions cannot interleave protocol records. Reader queues are tied to the specific child process so a late response from a stopped process cannot contaminate a later session.

## UI-to-bridge operation mapping

| User interaction | Bridge operations |
| --- | --- |
| Open dashboard | capabilities, account_list |
| Refresh account manager | account_list |
| Create new key | mnemonic_generate, account_create, account_select |
| Restore phrase | account_create, account_select |
| Import file | account_import; if the bridge reports new_passphrase_required, request a new passphrase and retry |
| Select account | account_select, account_readiness |
| Unlock | account_unlock |
| Lock | account_lock |
| LibreOffice Python shutdown | shutdown |

Newly generated phrases are shown once in a read-only field. The UI selects three random word positions and requires the user to confirm them before account creation. It supports 12- and 24-word phrase lengths. Direct phrase restoration accepts a language code supported by the bridge (for example en, fr, es, it, ja, ko, czech, pt, zh-cn, or zh-tw).

Import is content-classified by the Rust bridge, not extension suffix. Recovery backups require a new vault passphrase; encrypted account JSON and MJKKEY are imported locked and use their existing passphrase at unlock. MajikByte PNG and ZIP archives that contain a PNG payload remain unsupported until the Rust codec can validate cross-language consistency.

## Secret-handling boundary

Passphrases, recovery phrases, and encoded backup payloads are sent only in JSONL stdin request bodies. They are never placed in argv or environment variables, and request/response transport bytearrays are overwritten after use where possible.

Python cannot guarantee complete memory zeroization: the JSON encoder/decoder, UNO edit controls, immutable Python strings, and copies held by the interpreter may retain data until reclaimed. The UI minimizes references, clears mutable buffers and form dictionaries, and does not persist recovery phrases or passphrases. The Rust process remains responsible for key derivation, encrypted persistence, and private-key lifecycle.

No passphrase is stored in UNO configuration or the extension files. The bridge stores only the upstream passphrase-encrypted account JSON in its user-local data directory.

## Packaging gates

The current source client expects the binary path above, but the repository does not yet stage release binaries into the extension package. Before user installation can work, the packaging workflow must:

1. Build the Rust helper for each declared OS/architecture target using the locked Rust dependency graph.
2. Stage only the matching executable under bridge/bin/<os>-<arch>/.
3. Preserve executable permissions for Unix packages.
4. Build and validate the OXT manifest and package contents.
5. Install the OXT into actual LibreOffice versions and test process startup, account creation/import, lock/unlock, and clean shutdown.

The extension must fail with a clear bridge-unavailable message when no matching binary is present; it must never fall back to another executable on PATH.

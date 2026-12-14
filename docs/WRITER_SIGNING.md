# Writer Detached Signing MVP

## Scope

The detached-signing workflow signs saved local LibreOffice Writer documents only. Calc, Impress, Draw, and remote/cloud documents are not included. Detached verification is implemented separately; see [Writer Detached Verification](./WRITER_VERIFICATION.md).

## User workflow

1. Open a Writer document and save it to a local file. A document without a filesystem location must be saved first; the extension does not perform Save As on the user's behalf.
2. Open the Majik Signature dashboard. The Sign Document action is enabled only when the selected Majik Key account is unlocked and contains both default hybrid signing keys:
   - classic:ed25519
   - pq:ml-dsa-87
3. Choose Sign Document. The extension asks LibreOffice to store pending edits before resolving the document URL.
4. The extension accepts only a local `file:` URL and verifies that the resolved source is a regular local file.
5. The Rust bridge independently validates and opens the file, then streams the exact saved file bytes into the Majik Signature V2 detached batch-signing API.
6. A detached sidecar named `<original-filename>.mjksig` is created in the same directory. For example, `report.odt.mjksig`.
7. The original Writer file is not rewritten. If the sidecar already exists, the operation fails and preserves the existing sidecar.

## Rust and file-safety behavior

- Signing and key use happen in Rust. Python/UNO handles document state, local URL validation, and user-facing messages only.
- The Rust bridge requires an explicitly selected, unlocked account with both Ed25519 and ML-DSA-87 private keys.
- The bridge uses the Majik Signature V2 streaming detached-batch API with 1 MiB chunks and a 100 GiB per-document ceiling.
- The bridge rejects non-absolute paths, missing/non-regular files, final-component symlinks/reparse points, and files that change identity, size, or modification time during processing.
- Sidecar data is written to a temporary file in the destination directory, flushed, and committed with no-clobber semantics. Existing sidecars are never replaced.
- The signing operation returns the sidecar path, signer fingerprint, and byte count. These values describe the operation; they do not establish independent signer identity trust.

## Current limitations

- Writer only; Calc, Impress, and Draw are not enabled.
- The source document must already have a local file location. The extension saves pending edits but does not show a Save As dialog.
- Live progress UI and in-flight cancellation are not implemented in the current serial JSONL request loop.
- A persistent trusted-public-key manager, multi-revision archive verification, and sidecar recovery/selection remain follow-on work; see [Writer Detached Verification](./WRITER_VERIFICATION.md).
- Large-file processing is bounded at 100 GiB, but cancellation and stress tests remain hardening work.
- Interactive LibreOffice GUI testing is still required in addition to CI.

## Tests

The Rust bridge tests create a synthetic Majik Key, sign a synthetic document through the streaming API, independently verify its .mjksig sidecar with the trusted signer descriptor, confirm the original bytes are unchanged, refuse an existing sidecar, and reject a symlink source on Unix. Python unit tests validate Writer service, saved/read-only state, save-before-sign, local file URL handling, regular-file checks, and structured bridge invocation.

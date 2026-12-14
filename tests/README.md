# Tests and fixtures

Test layers:

- Python unit tests for document-state handling, save-before-sign behavior, local URL validation, and UI-independent adapter logic.
- Rust detached-signing tests for unchanged source bytes, independently verified MJKSIG sidecars, existing-sidecar protection, and symlink rejection.
- Rust detached-verification tests for identity-pinned, trusted-store, and integrity-only outcomes; locked public-key trust; mismatched selected accounts; tampering; missing/malformed sidecars; and sidecar symlink rejection.
- Rust trusted-signer-store tests for persistence, public-only metadata, algorithm coverage, duplicate rejection, invalid key material, and explicit removal.
- Python tests for trusted-signer UI metadata formatting without exposing public-key fields to the dialog.
- Python Writer verification-adapter tests for saved/unchanged state, read-only behavior, non-mutation, local-only paths, and structured bridge results.
- Rust bridge unit and protocol-contract tests.
- Generated document fixtures for ODF and OOXML formats.
- Tampering, wrong-key, missing-sidecar, malformed-envelope, path, cancellation, and large-file cases.
- Linux installed-OXT integration: isolated test account creation, lock/unlock, real headless Writer document creation, protocol-handler frame initialization and asynchronous callback probe, production Writer action adapters, bundled bridge signing and verification, source-byte preservation, tamper rejection, and explicit relocated-sidecar verification. This checks the integration layer and bridge without automating modal dialogs.
- Structured error-diagnostic helpers: stable error-code formatting, temporary log-path resolution, safe folder launching, and traceback logging that cannot propagate secondary failures. Dashboard and nested UNO listener callbacks share a guarded error path. Interactive error-dialog layout remains part of the desktop smoke test.
- Separate interactive desktop tests remain necessary for menu rendering, dialog accessibility, file pickers, and platform-specific behavior.

Only synthetic keys and generated documents may be committed. Never commit production keys, passphrases, recovery phrases, or customer files.

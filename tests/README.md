# Tests and fixtures

Planned test layers:

- Python unit tests for document-state handling, save-before-sign behavior, local URL validation, and UI-independent adapter logic.
- Rust detached-signing tests for unchanged source bytes, independently verified MJKSIG sidecars, existing-sidecar protection, and symlink rejection.
- Rust detached-verification tests for identity-pinned, trusted-store, and integrity-only outcomes; locked public-key trust; mismatched selected accounts; tampering; missing/malformed sidecars; and sidecar symlink rejection.
- Rust trusted-signer-store tests for persistence, public-only metadata, algorithm coverage, duplicate rejection, invalid key material, and explicit removal.
- Python tests for trusted-signer UI metadata formatting without exposing public-key fields to the dialog.
- Python Writer verification-adapter tests for saved/unchanged state, read-only behavior, non-mutation, local-only paths, and structured bridge results.
- Rust bridge unit and protocol-contract tests.
- Generated document fixtures for ODF and OOXML formats.
- Tampering, wrong-key, missing-sidecar, malformed-envelope, path, cancellation, and large-file cases.
- LibreOffice installation and end-to-end tests using isolated profiles.

Only synthetic keys and generated documents may be committed. Never commit production keys, passphrases, recovery phrases, or customer files.

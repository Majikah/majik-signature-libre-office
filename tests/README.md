# Tests and fixtures

Planned test layers:

- Python unit tests for document-state handling, command dispatch, and UI-independent adapter logic.
- Rust bridge unit and protocol-contract tests.
- Generated document fixtures for ODF and OOXML formats.
- Tampering, wrong-key, missing-sidecar, malformed-envelope, path, cancellation, and large-file cases.
- LibreOffice installation and end-to-end tests using isolated profiles.

Only synthetic keys and generated documents may be committed. Never commit production keys, passphrases, recovery phrases, or customer files.

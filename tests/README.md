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
- Linux installed-OXT integration: isolated test account creation, lock/unlock, real headless Writer document creation, protocol-handler frame initialization, headless-safe Writer-frame XWindowPeer capability detection (a native peer is optional because CI has no interactive desktop), asynchronous callback probe, production Writer action adapters, bundled bridge signing and verification, source-byte preservation, tamper rejection, and explicit relocated-sidecar verification. Visible dialog creation uses the documented null-parent fallback when the frame container is not an XWindowPeer; modal rendering remains a desktop-only test.
- OXT packaging tests verify that the injected platform-specific Rust bridge is listed in the extension manifest as `application/vnd.sun.star.executable`, not merely present in the ZIP archive. UNO dialog lifecycle tests assert that model/control geometry stays in AppFont units, converts through LibreOffice's `XUnitConversion` before `createPeer()`, and that unexpected native peer bounds are repaired or rejected before modal display. List-box tests cover `XItemList.insertItemText()` population. UI tests cover listener-owned standard-button submission, packaged logo resolution, centered About branding, and OXT packaging of an optional repository-level `assets/icon.png`. Structured error-diagnostic helpers also cover stable error codes, temporary log-path resolution, safe folder launching, and privacy-preserving traceback logging.
- Separate interactive desktop tests remain necessary for menu rendering, dialog accessibility, file pickers, and platform-specific behavior.

Only synthetic keys and generated documents may be committed. Never commit production keys, passphrases, recovery phrases, or customer files.

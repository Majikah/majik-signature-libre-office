# Tests and fixtures

Test layers:

- Python unit tests for document-state handling, save-before-sign behavior, local URL validation, and UI-independent adapter logic.
- Rust detached-signing tests for unchanged source bytes, independently verified MJKSIG sidecars, existing-sidecar protection, and symlink rejection.
- Rust detached-verification tests for identity-pinned, trusted-store, and integrity-only outcomes; locked public-key trust; mismatched selected accounts; tampering; missing/malformed sidecars; and sidecar symlink rejection.
- Rust trusted-signer-store tests for persistence, public-only metadata, algorithm coverage, duplicate rejection, invalid key material, and explicit removal.
- Python tests for trusted-signer UI metadata formatting without exposing public-key fields to the dialog.
- Python LibreOffice document-verification adapter tests for saved/unchanged state, read-only behavior, non-mutation, local-only paths, and structured bridge results.
- Rust bridge unit and protocol-contract tests.
- Adapter unit tests use fake Writer, Calc, Impress, and Draw document services. They confirm module dispatch and file-state behavior but are not substitutes for representative real ODT/DOCX/ODS/XLSX/ODP/PPTX files in an installed LibreOffice build.
- Tampering, wrong-key, missing-sidecar, malformed-envelope, path, cancellation, and large-file cases.
- Installed-OXT integration scripts are present: `test_extension_dispatch.py` checks registration and asynchronous UI-thread dispatch, and `test_writer_signing.py` exercises the installed OXT with a disposable bridge account and headless Writer document. These scripts are not executed by the current GitHub Actions workflows; do not count them as passing CI integration tests until they are wired into a job.
- OXT packaging tests verify that the injected platform-specific Rust bridge is listed in the extension manifest as `application/vnd.sun.star.executable`, not merely present in the ZIP archive. UNO dialog lifecycle tests assert that model/control geometry stays in AppFont units, converts through LibreOffice's `XUnitConversion` before `createPeer()`, and that unexpected native peer bounds are repaired or rejected before modal display. List-box tests cover `XItemList.insertItemText()` population. UI tests cover listener-owned standard-button submission, packaged logo resolution, centered About branding, and OXT packaging of an optional repository-level `assets/icon.png`. Structured error-diagnostic helpers also cover stable error codes, temporary log-path resolution, safe folder launching, and privacy-preserving traceback logging.
- Project-owner manual testing confirms installation plus Writer and Calc signing/verification. Interactive desktop checks are still needed for Impress, Draw, high-DPI/responsive dialog sizing, accessibility, file pickers, mixed-DPI/multi-monitor behavior, and the full OS/LibreOffice compatibility matrix.

The current CI workflows run `tests/python` unit tests and Rust bridge tests on Windows and Ubuntu; they do not execute `tests/integration` or build OXT artifacts. Only synthetic keys and generated documents may be committed. Never commit production keys, passphrases, recovery phrases, or customer files.

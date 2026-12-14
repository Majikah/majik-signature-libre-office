# Project Checklist

This checklist tracks delivery. Mark an item complete only when the implementation and its evidence exist.

## Repository and requirements

- [ ] Review and merge the initial scaffold.
- [ ] Confirm project license and third-party license inventory.
- [ ] Confirm the current LibreOffice Extensions catalog submission rules.
- [ ] Define the minimum supported LibreOffice version.
- [ ] Define initial operating systems and CPU architectures.
- [ ] Inventory the Rust SDK's detached signing, verification, streaming, and Majik Key APIs.
- [ ] Record bridge, key-unlock, Python-runtime, and packaging architecture decisions.

## Rust bridge

- [ ] Specify and version the request/response contract.
- [ ] Decide whether the current `mjksig` CLI is suitable or a dedicated bridge executable is required.
- [ ] Implement strict request validation and structured error codes.
- [ ] Keep stdout machine-readable and send safe diagnostics to stderr.
- [ ] Avoid shell execution and user-controlled command construction.
- [ ] Keep passphrases out of command-line arguments, environment variables, logs, and persistent files.
- [ ] Implement safe key selection and in-memory unlock lifecycle.
- [ ] Use Rust file/stream APIs and bounded memory.
- [ ] Support cancellation and deterministic process cleanup.
- [ ] Add bridge protocol and security tests.

## LibreOffice extension shell

- [ ] Create the Python/UNO extension structure.
- [ ] Register the Majik Signature menu and commands.
- [ ] Implement active-document and URL validation.
- [ ] Handle unsaved documents and save prompts.
- [ ] Add accessible dialogs and actionable error states.
- [ ] Keep Python free of cryptographic implementation and private-key parsing.
- [ ] Avoid runtime package installation and undeclared system-Python assumptions.

## Signing

- [ ] Implement key selection.
- [ ] Implement protected key unlocking.
- [ ] Use the default hybrid signing profile when supported by the selected key.
- [ ] Sign exact saved document bytes with detached signing.
- [ ] Create a `.mjksig` sidecar without modifying the source document.
- [ ] Protect existing sidecars from accidental overwrite.
- [ ] Recheck source identity/metadata around file processing to detect replacement races.
- [ ] Display signer and operation details without implying identity trust.

## Verification

- [ ] Implement detached envelope discovery/selection.
- [ ] Implement integrity verification.
- [ ] Support expected signer public keys from a trusted source.
- [ ] Distinguish integrity-only success from identity-pinned success.
- [ ] Display invalid, tampered, malformed, unsupported, and untrusted-key outcomes clearly.
- [ ] Test swapped sidecars, changed documents, wrong keys, malformed envelopes, and version mismatch.
- [ ] Ensure inspection never masquerades as verification.

## Document module coverage

- [ ] Writer: ODT and DOCX representative fixtures.
- [ ] Calc: ODS and XLSX representative fixtures.
- [ ] Impress: ODP and PPTX representative fixtures.
- [ ] Decide whether Draw is in scope.
- [ ] Publish only formats and workflows supported by actual tests.

## Packaging and quality

- [ ] Build valid `.oxt` with `description.xml` and `META-INF/manifest.xml`.
- [ ] Validate menu/configuration registration files.
- [ ] Decide multi-platform bundle vs per-platform package strategy.
- [ ] Build native Rust helpers reproducibly for declared targets.
- [ ] Test install, update, disable, enable, and uninstall with Extension Manager/`unopkg`.
- [ ] Add Python unit tests and Rust bridge tests.
- [ ] Add LibreOffice headless/UNO integration tests.
- [ ] Add cross-platform CI and supported-version matrix.
- [ ] Test large documents, cancellation, read-only paths, missing files, permission errors, and concurrent operations.
- [ ] Review accessibility and localization.
- [ ] Run dependency and license audits.
- [ ] Verify no secrets, private keys, real customer documents, or generated local artifacts are committed.

## Release and official catalog

- [ ] Finalize user documentation and troubleshooting.
- [ ] Finalize security and privacy documentation.
- [ ] Prepare changelog, version, checksums, and release provenance.
- [ ] Prepare catalog title, categories, summary, and full description.
- [ ] Prepare contact, homepage, documentation, source, and issue-tracker URLs.
- [ ] Prepare logo and screenshots.
- [ ] Confirm license selection and compatibility claims with current catalog rules.
- [ ] Upload `.oxt` file(s) and verify download links.
- [ ] Submit for catalog review.
- [ ] Address review feedback and confirm public listing.

## Initial scaffold PR acceptance

- [ ] README describes the project accurately as pre-alpha.
- [ ] Masterplan covers architecture, security boundaries, phases, and release gates.
- [ ] Checklist is actionable and does not imply unimplemented work is complete.
- [ ] Architecture and catalog-publishing documentation are present.
- [ ] Contribution, security, and PR guidance are present.
- [ ] No cryptographic implementation or unsupported compatibility claims are introduced.

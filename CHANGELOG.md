# Changelog

All notable user-facing changes for Majik Signature for LibreOffice are recorded here.

## 1.0.0 — Integrated implementation baseline (release publication pending)

This source version consolidates the native LibreOffice extension, Rust bridge, account lifecycle, configurable signing, detached document workflows, and universal OXT release tooling. The extension descriptor declares version 1.0.0. This changelog entry records the implementation baseline; it does not, by itself, indicate that a final OXT has been published or accepted by the LibreOffice Extensions catalog.

### LibreOffice integration and document workflows

- Native UNO integration with commands under **File → Digital Signatures → Majik Signature**, plus Home, Manage Keys, and About shortcuts.
- Detached signing for local Writer, Calc, Impress, and Draw document services using exact saved file bytes.
- Explicit save-before-sign confirmation and LibreOffice Save As preflight for new unsaved documents.
- Four-stage Choose → Configure → Review → Sign workflow.
- Non-overwriting `Signed_` document copy and detached `.mjksig` sidecar for a new envelope.
- Expected-signer allowlists, optional expiration, sequential signature append, envelope inspection, and issuer-only sealing.
- Detached verification with TOFU, local-account, and trusted-contact identity modes.
- Explicit alternate-sidecar selection and archive-assisted historical revision verification.
- Compact signing/sealing/verification result panels with expandable technical details.

### Signing profiles and key management

- Four recommended signing presets: Hybrid Standard, Hybrid Light, PQ Hybrid Compact, and Maximum Post-Quantum.
- Custom signing profile selection, constrained to the installed signing algorithm registry and requiring at least one post-quantum algorithm.
- Guided Majik Key creation with account setup, signing-key selection, recovery phrase reveal, and random-word confirmation.
- Guided import of recovery phrases and supported account/recovery files.
- Core Ed25519 and ML-DSA-87 signing keys remain included in newly provisioned accounts; additional profile-specific keys can be provisioned.
- Local account selection, rename, unlock, lock, removal, and export.
- Trusted Majik Contact management with JSON and MajikBytes PNG contact-card imports, search, export, and removal.

### Local encrypted storage and portability

- Unified SQLCipher database for accounts, contacts, and application state.
- Canonical passphrase-protected MJKKEY account blobs stored in the encrypted database.
- Restart-safe migration from legacy account/contact files after validating the migrated database records.
- Standalone MJKKEY and contact JSON exports.
- Bulk ZIP export for all data, keys only, or contacts only.

### Native UI and developer tooling

- Shared native UNO component primitives for buttons, dropdowns, searchable selectors, typography, and wizard layout.
- Host appearance adaptation, bounded dialog geometry, responsive typography, and consolidated field/value result presentation.
- Rust bridge, Python/UNO shell, TypeScript release tooling, packaging validation, SBOM generation, checksum generation, and tag/dispatch release automation.
- Windows x86-64 and Linux x86-64 native bridges in the initial universal OXT release pipeline.

### Current limits and release gates

- Writer and Calc have project-owner-confirmed installed signing and verification; Impress and Draw still need interactive validation.
- The initial automatic release target is one universal OXT with Windows x86-64 and Linux x86-64 bridges. macOS Apple Silicon remains optional future work.
- Majik Key PNG recovery and ZIP archives containing PNG are unsupported; Majik Contact PNG cards are supported.
- Bulk ZIP exports are not password-encrypted; MJKKEY entries retain their account passphrases.
- The SQLCipher database key is machine-bound and derived from an OS machine identifier; it is not protected by an OS credential store.
- Live operation progress and in-flight cancellation are not implemented.
- Signature and seal timestamps use the local system clock, not TSA/RFC 3161 attestation.
- The integration is not a legal notarization service.
- Exact installed environment records, clean-profile package validation, dependency-license review, and catalog submission remain release gates.

# Changelog

All notable user-facing changes to Majik Signature for LibreOffice are documented here.

## 1.0.0 — Release preparation snapshot (publication pending)

This is the initial release-preparation snapshot for one universal OXT containing Windows x86-64 and Linux x86-64 native bridges. The version is declared in the extension descriptor and About panel. Do not treat this entry as evidence that a public binary release has already been published.

### Added

- LibreOffice menu integration under **File → Digital Signatures → Majik Signature**, with Sign, Verify, Seal, Open Majik Signature, Manage Keys, and About commands.
- A separate Majik Signature menu for Home, key management, and About shortcuts in the registered modules.
- Local Majik Key account creation, 12- and 24-word recovery phrase onboarding, supported account/recovery imports, account selection, unlock, lock, rename, export, and removal.
- Local trusted Majik Contact management, including supported JSON and MajikBytes PNG contact-card imports.
- Detached signing of saved local document bytes using the default hybrid Ed25519 + ML-DSA-87 profile.
- A separate Signed_ document copy and detached .mjksig sidecar for new signatures, preserving the original source document.
- Optional expiration and expected-signer policies.
- Sequential signing by authorized expected signers using the same document bytes and existing envelope sidecar.
- Issuer-only sealing after the expected-signer policy is complete, producing a separate Sealed_ sidecar.
- Verification modes for embedded envelope keys (TOFU), one selected Majik Key account, or one selected Majik Contact.
- Verification of current document bytes, envelope policy, signer records, revision commitments, optional seal integrity, and archive-assisted historical document content.
- Native UNO dialogs with adaptive host appearance, readable controls, contextual key onboarding, and explicit destructive-action confirmations.
- Python/UNO and Rust regression coverage for protocol validation, account/key handling, signing, multi-signer flows, sealing, verification, tampering, and sensitive diagnostic handling.

### Security and trust behavior

- Cryptographic operations remain in the existing Majik Signature and Majik Key Rust SDKs.
- The local bridge uses structured JSONL over stdin/stdout and does not expose a network listener.
- A passing integrity check does not independently establish a signer's real-world identity.
- TOFU verification uses public keys embedded in the envelope and is not an independent identity source.
- Signature and sealing timestamps use the local system clock; no TSA/RFC 3161 timestamp attestation is included.
- The extension is not a legal notarization service.

### Known limitations for the initial distribution

- The first planned distributable is one universal Windows x86-64 + Linux x86-64 OXT. macOS arm64 is a recognized future target and is not included in the initial automatic release workflow.
- Writer and Calc have project-owner-confirmed installed signing and verification. Impress and Draw are recognized by the document adapter but are not yet confirmed through release-specific interactive testing.
- Majik Key PNG recovery and ZIP archives containing PNG are not supported. Majik Contact PNG cards are a separate supported import type.
- Live operation progress and in-flight cancellation are not implemented.
- Historical document files are not embedded in a .mjksig envelope; users must retain earlier files for archive-assisted content verification.
- Exact minimum LibreOffice version and release test-environment records still need confirmation before publication.

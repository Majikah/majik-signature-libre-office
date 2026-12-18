# Majik Signature for LibreOffice

## Short summary

Sign, verify, and seal local LibreOffice documents with detached Majik Signature evidence, multi-party signing workflows, and configurable hybrid/post-quantum profiles.

## Long description

**Majik Signature for LibreOffice** brings local-first document signing and verification to LibreOffice Writer and Calc, with document-adapter support for additional LibreOffice modules.

The extension lets users create detached cryptographic signature evidence for saved local documents, invite expected signers into a signing workflow, collect signatures sequentially, seal completed signature envelopes, and verify document integrity and signer records. Hybrid Standard is the recommended default (Ed25519 + ML-DSA-87); the signing wizard also offers Hybrid Light, PQ Hybrid Compact, Maximum Post-Quantum, and Custom supported signing profiles. ML-DSA is standardized in NIST FIPS 204; this does not mean the extension is NIST-certified.

### Detached signing without changing the source file

Signing operates on the exact bytes of a saved local document. The extension creates a separate Signed_ document copy and a .mjksig detached signature sidecar, leaving the original source document unchanged. The signature evidence can travel separately from the document and can be verified by compatible Majik Signature tools.

### Multi-party signing and sealing

An issuer can configure an envelope policy with expected Majik Contact signers. Each expected signer can append their signature to the same envelope in sequence. Once the signing policy is complete, the original issuer can seal the envelope. The sealed evidence is stored separately from the source document.

### Verification and identity trust

The verification workflow checks the selected document bytes, signature records, envelope policy, revision commitments, and optional seal integrity. Users can choose to verify with public keys embedded in the envelope (TOFU), one selected local Majik Key account, or one selected Majik Contact.

A successful cryptographic verification confirms that the checked signature evidence matches the checked bytes and public keys. TOFU does not independently prove the real-world identity of the person controlling a key; users should select an identity source appropriate to their trust requirements.

### Local key and contact management

The extension includes local Majik Key account management for creating or importing supported key accounts, selecting an account, unlocking it when an operation requires private-key use, and locking it after use. It also supports local trusted Majik Contact management, including supported JSON contact records and Majik Contact PNG cards.

Recovery phrases and passphrases remain under the user's control. The extension's local Rust bridge communicates with the LibreOffice integration through structured local process input/output; it does not expose a network listener.

### Revision history and document integrity

The extension can verify revision commitments and signing history. When retained earlier document files are supplied, it can compare their actual bytes against the historical revision chain. Earlier document contents are not automatically embedded in a detached signature envelope, so users should preserve prior versions when historical file-content verification is important.

### Universal Windows and Linux package

The initial planned distribution is one universal .oxt package containing the shared LibreOffice extension plus separate native Rust bridge executables for Windows x64 and Linux x64. Users on either declared platform install the same OXT; the extension selects the matching bridge at runtime.

The build tooling recognizes macOS Apple Silicon as a future optional target. Mac is not part of the initial automatic release matrix and should not be advertised as supported until its native bridge is included and the exact OXT has passed clean-profile installation and interactive tests on macOS.

### Compatibility and limitations

Writer and Calc have project-owner-confirmed installed signing and verification. Impress and Draw are recognized by the document adapter but still require release-specific installed interactive validation before they should be represented as fully validated.

The extension operates on saved local documents. Remote/cloud document URLs are not supported. Verification requires the document bytes to match the signature evidence; unsaved edits must be saved or discarded before verification.

Signature and sealing timestamps currently use the local system clock. They are not trusted timestamp-authority (TSA) or RFC 3161 timestamp attestations. Majik Signature for LibreOffice is not a legal notarization service and does not make a legal-validity determination.

**Majik Signature for LibreOffice** is a third-party extension. It is not built into LibreOffice and is not endorsed by The Document Foundation.

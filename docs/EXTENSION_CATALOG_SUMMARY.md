# LibreOffice Extensions Listing — Majik Signature for LibreOffice

Copy-ready listing material for a LibreOffice Extensions catalog submission. Review the release's actual platform, LibreOffice version, and module validation matrix before publishing.

## Extension name

Majik Signature for LibreOffice

## Short summary

Sign, verify, and seal local LibreOffice documents with detached Majik Signature evidence, expected-signer workflows, and configurable hybrid/post-quantum signing profiles.

## Matching tags

Use the most relevant tags available in the catalog's current tag selector. Suggested tags:

- LibreOffice
- Writer
- Calc
- Impress
- Draw
- Digital Signature
- Electronic Signature
- Document Signing
- Document Verification
- Document Integrity
- Cryptography
- Public-Key Cryptography
- Ed25519
- ML-DSA
- Post-Quantum Cryptography
- Workflow

Do not add a tag for a module, platform, or capability unless it is available and validated in the release being submitted.

## Full description

**Majik Signature for LibreOffice** brings local-first document signing and verification powered by the Majik Signature cryptographic ecosystem into LibreOffice.

Create a detached signature envelope for a saved local document, collect signatures from expected signers, seal a completed envelope, and verify the resulting evidence. Hybrid Standard is the recommended default; users can also choose Hybrid Light, PQ Hybrid Compact, Maximum Post-Quantum, or a Custom set of supported signing algorithms. ML-DSA is standardized in NIST FIPS 204; this describes the algorithm standard and does not imply that the extension is NIST-certified.

### Key features

- **Detached document signing:** signs the exact saved file bytes and creates a separate Signed_ document copy with a .mjksig signature sidecar. The original source document is left unchanged by detached signing.
- **Configurable signing:** offers Hybrid Standard (Ed25519 + ML-DSA-87), Hybrid Light (Ed25519 + ML-DSA-44), PQ Hybrid Compact (ML-DSA-87 + SLH-DSA-SHA2-128S), Maximum Post-Quantum (ML-DSA-87 + SLH-DSA-SHAKE-256S), and Custom supported signing mixes.
- **Expected signers:** let the issuer select trusted Majik Contacts as expected signers before creating the envelope.
- **Sequential signing:** allow each expected signer to append their signature to the same envelope after the issuer.
- **Envelope sealing:** let the original issuer seal the envelope after all expected signers have signed. The sealed evidence is written to a separate sidecar.
- **Verification:** check the current document bytes, signature records, envelope policy, revision chain, and optional seal integrity.
- **Explicit identity selection:** verify using embedded signature keys (TOFU), one selected local Majik Key account, or one selected trusted Majik Contact.
- **Revision history:** verify historical signature commitments and optionally match retained earlier document files to the signed revision chain.
- **Local-first processing:** signing and verification run on the user's computer through a bundled Rust service. Document content is not uploaded to Majikah by this integration.

### How it works

The extension adds Majik Signature commands to LibreOffice's Digital Signatures menu. The user opens a saved local document and starts Sign, Verify, or Seal. Signing uses a four-stage Choose, Configure, Review, and Sign workflow. The issuer can configure an optional expiry and expected signers. Additional signers use the exact same document bytes and append to the detached .mjksig sidecar in sequence.

Verification separates document integrity from identity trust. TOFU checks signatures using public keys embedded in the envelope and does not independently authenticate who controls those keys. Account and contact modes compare signer records against one identity explicitly selected by the user.

### Key and contact management

The extension supports Majik Key creation from 12- or 24-word recovery phrases, mnemonic recovery JSON, JSON-only recovery ZIP archives, encrypted account JSON, and portable .mjkkey account files. Trusted Majik Contacts can be imported from JSON records or MajikBytes PNG contact cards.

Majik Key PNG recovery imports and ZIP archives containing PNG are not supported by the current Rust bridge. This limitation does not apply to Majik Contact PNG cards.

### Compatibility and validation

The document adapter recognizes local saved Writer, Calc, Impress, and Draw documents. The project release notes must identify the exact modules, operating systems, processor architectures, and LibreOffice versions that have been interactively tested for the submitted package. The repository's recorded installed interactive sign/verify validation confirms Writer and Calc; Impress and Draw require release-specific interactive confirmation.

The initial release is one universal OXT containing separate native Rust bridge executables for Windows x86-64 and Linux x86-64. The extension selects the appropriate executable at runtime, so users on either declared platform install the same OXT; separate Windows and Linux OXT downloads are not required. The packager also recognizes macOS Apple Silicon and includes it when its native bridge is present, but Mac is a future optional target and must not be advertised until the exact package has passed installed testing on a clean Apple Silicon/macOS/LibreOffice environment.

### Security and trust

Majik Signature provides cryptographic signature evidence. A passing integrity check does not by itself prove a signer's real-world identity, legal authority, or affiliation. Signature timestamps currently use the local system clock and are not TSA/RFC 3161 attestations.

The extension is not a legal notarization service and does not make a legal-validity determination. Users remain responsible for protecting recovery phrases, passphrases, and account backups.

## Suggested category

Choose the categories that are actually available in the current catalog interface. Relevant categories may include office/document productivity, signing, security, or cryptography. Do not assume a category exists if it is not offered by the catalog.

## Suggested website and project links

- Project website: https://majikah.solutions/products/majik-signature
- Source repository: https://github.com/Majikah/majik-signature-libre-office
- Documentation: repository README and the user guides linked from it.
- Issue tracker: https://github.com/Majikah/majik-signature-libre-office/issues

The repository links above currently resolve to private repositories. Create or identify a public source repository/public mirror and a public issue tracker before submission; do not submit a private development repository as the public source or support destination.

## Publisher note — do not include unless appropriate

Majik Signature for LibreOffice is a third-party extension. It is not built into LibreOffice and is not endorsed by The Document Foundation.

## Pre-publication checks

- [ ] Use the final release version and matching OXT artifact(s).
- [ ] Confirm the current catalog's field limits, available categories, and tag selector.
- [ ] Confirm all website, source, documentation, and support links are public and correct.
- [ ] List only operating systems, architectures, LibreOffice versions, and modules validated for the submitted release.
- [ ] Verify the OXT checksum and package contents for every published download.
- [ ] Review the Apache-2.0 license and all bundled dependency notices against the current catalog rules.
- [ ] Prepare screenshots captured from the actual release build.
- [ ] Ensure the description does not imply LibreOffice endorsement, built-in status, legal notarization, TSA attestation, or independent real-world identity proof.


## Initial release platform note

The first distributable is one universal OXT containing Windows x86-64 and Linux x86-64 bridge binaries. Writer and Calc have installed interactive sign/verify confirmation; do not claim Impress or Draw as release-validated without additional installed testing. macOS Apple Silicon is a recognized future target but is not included in the initial automatic release matrix.

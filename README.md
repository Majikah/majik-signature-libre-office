# Majik Signature for LibreOffice

[![Version](https://img.shields.io/badge/extension-1.0.0-EA7F05)](extension/description.xml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Developed by Zelijah](https://img.shields.io/badge/Developed%20by-Zelijah-red?logo=github&logoColor=white)](https://thezelijah.world)

Bring local-first Majik Signature document signing and verification into LibreOffice. Create detached signature evidence, collect signatures from expected signers, seal completed envelopes, and verify document integrity without modifying the original source document.

This repository contains the LibreOffice Python/UNO extension, a local Rust bridge, tests, build tooling, and release documentation. It is an integration adapter around the Majik cryptographic SDKs, not a separate cryptographic implementation.

[![Majik Signature](https://github.com/user-attachments/assets/8b5df018-b42a-465c-919a-c72e3663a11f)](https://majikah.solutions/products/majik-signature)

---

## What it does

- **Detached signing:** signs the exact bytes of a saved local document and creates a separate `Signed_` copy with a `.mjksig` signature sidecar. An unsaved document can enter the workflow only after an explicit save confirmation and a successful local Save As.
- **Multi-signer envelopes:** let an issuer specify expected Majik Contacts, collect signatures sequentially against the same document bytes, and seal the completed envelope as the original issuer.
- **Verification:** check signature integrity, document bytes, signer policy, revisions, and seal state. Select one explicit verification identity source: embedded keys (TOFU), one local Majik Key account, or one trusted Majik Contact.
- **Local key management:** create or import supported Majik Keys, manage multiple accounts, and lock/unlock them for signing.
- **Trusted contacts:** import public-only Majik Contact records or MajikBytes PNG contact cards; search by name, fingerprint, or public-key fragment.
- **Portable export:** export one selected key as a passphrase-protected `.mjkkey`, one contact as JSON, or all data / keys only / contacts only as a ZIP archive.
- **Native LibreOffice UI:** use native UNO dialogs and controls, reusable UI components, searchable lists, host-theme adaptation, and compact responsive wizard/result layouts.

## Where to find the commands

The main commands are available from **File → Digital Signatures → Majik Signature**:

- Sign
- Verify
- Seal
- Open Majik Signature (Home)
- Manage Keys
- About

A separate **Majik Signature** menu also exposes Home and management shortcuts in the registered modules.

## Signing profiles

The signing wizard offers four recommended presets and a Custom profile. Hybrid Standard is the recommended default.

| Profile | Algorithms used for the signature |
| --- | --- |
| **Hybrid Standard** | Ed25519 + ML-DSA-87 |
| **Hybrid Light** | Ed25519 + ML-DSA-44 |
| **PQ Hybrid Compact** | ML-DSA-87 + SLH-DSA-SHA2-128S |
| **Maximum Post-Quantum** | ML-DSA-87 + SLH-DSA-SHAKE-256S |
| **Custom** | A user-selected set of supported signing algorithms; at least one post-quantum algorithm is required |

The account-creation wizard always provisions the core Ed25519 and ML-DSA-87 signing keys. A selected preset adds any further keys that it needs; a custom setup can add supported post-quantum signing keys. The signing wizard uses the exact selected profile for a new envelope. When continuing an existing envelope, its original profile and expected-signer policy remain unchanged.

Algorithm names and availability come from the installed Rust signing registry. Encryption/key-agreement algorithms such as ML-KEM and Web3 wallet options are not selectable as document-signature algorithms. See [Signature Profiles](docs/SIGNATURE_PROFILES.md) for the profile and key-compatibility rules.

## Document support and validation

[![Majik Signature](https://github.com/user-attachments/assets/a34cdd2a-9b6b-4e1d-a0e4-ab90ed3aff35)](https://majikah.solutions/products/majik-signature/ext/libre-office)

The adapter recognizes local **Writer, Calc, Impress, and Draw** documents. Signing and verification are format-agnostic: the bridge hashes the exact file bytes and does not parse the internal ODF or OOXML structure. Math and other modules are not supported.

The project owner has confirmed installed interactive signing and verification in **Writer and Calc**. Impress and Draw adapter paths have automated coverage but still need installed interactive validation before they are described as release-validated. Exact operating-system, LibreOffice-build, extension-build, and OXT-checksum evidence for the confirmed tests still needs to be recorded.

Documents must be local files. Remote/cloud URLs are not supported. Verification requires the document to be saved with no unsaved edits; verification does not save or modify it. Saved read-only files may be verified.

## Local storage and backups

The Rust bridge stores accounts, contacts, and application state in one SQLCipher-encrypted database under the operating-system-specific user-local application-data directory. Account rows contain canonical, passphrase-protected MJKKEY binary data; trusted contacts are public-only records in the same database.

The database key is derived from the operating-system machine identifier using SHA-256 and application-specific domain separation. A machine identifier is not a secret, so this is machine-bound at-rest encryption—not protection against a local attacker who can read that identifier. A machine-ID change can make the database inaccessible. Export portable data before moving to another computer, reinstalling an operating system, or changing system identity.

Bulk ZIP exports are **not password-encrypted**. The MJKKEY entries inside retain their existing account passphrase protection; contact JSON contains public identity data and metadata. Protect the ZIP as sensitive backup material.

## Supported import formats

Majik Key account import supports:

- A 12- or 24-word recovery phrase.
- Mnemonic recovery JSON.
- JSON-only recovery ZIP archives.
- Encrypted account JSON.
- Portable `.mjkkey` files.

Encrypted account JSON and MJKKEY preserve the existing encrypted account and require its existing passphrase to unlock. Recovery phrases, mnemonic JSON, and supported JSON-only ZIP backups create a fresh local vault with a new passphrase.

Majik Key PNG recovery and ZIP archives containing PNG are **not supported** by the current Rust bridge. This is separate from Majik Contact PNG cards, which are supported.

## Build and test

Requirements: Node.js 22 or newer, Python 3.11 or newer, stable Rust (with rustfmt and Clippy), and platform-native build tools for the bridge target.

```bash
npm ci
npm run typecheck
npm run test:python
npm run build:windows
npm run build:linux
npm run build:macos
```

The initial automatic OXT release pipeline builds Windows x86-64 and Linux x86-64 bridge executables and packages them into one universal OXT. The packager can include macOS Apple Silicon when its native bridge is staged, but macOS is not part of the initial release target and must not be advertised until independently built and interactively validated.

The final universal package is assembled with the release tooling documented in [Release Guide](RELEASE_GUIDE.MD). A local build or passing source tests do not establish installed compatibility on every LibreOffice version or platform.

### Current CI behavior

- **Python/UNO shell checks:** Ubuntu and Windows; Python compilation, Python unit tests, and extension XML validation.
- **Rust bridge checks:** Windows runner only; formatting, all-target tests, Clippy with warnings denied, release build, and PowerShell build-script parsing.
- **Node release-tooling checks:** Ubuntu; TypeScript type-check.
- **Release workflow:** builds Windows and Linux bridge binaries and the universal OXT from a version tag or explicit workflow dispatch. It is not an installed-LibreOffice GUI test.

The scripts under `tests/integration/` are not currently executed by the GitHub Actions workflows.

## Documentation

### User documentation

- [Complete User Guide](docs/USER_GUIDE.md)
- [Installation](docs/INSTALLATION.md)
- [Signing Profiles](docs/SIGNATURE_PROFILES.md)
- [Key Onboarding and Account Lifecycle](docs/KEY_ONBOARDING.md)
- [Detached Signing and Sealing](docs/WRITER_SIGNING.md)
- [Detached Verification](docs/WRITER_VERIFICATION.md)
- [FAQ](docs/FAQ.md)

### Engineering and operations

- [Architecture](docs/ARCHITECTURE.md)
- [Project Checklist and Gap Register](CHECKLIST.md)
- [Masterplan](MASTERPLAN.md)
- [Bridge Protocol](docs/BRIDGE_PROTOCOL.md)
- [Bridge Integration](docs/BRIDGE_INTEGRATION.md)
- [Rust Bridge Guide](bridge/README.md)
- [Security Policy](SECURITY.md)
- [Branding and Native UI](docs/BRANDING_AND_UI.md)
- [OXT Packaging](docs/OXT_PACKAGING.md)
- [Windows Bridge Build](docs/BUILDING_ON_WINDOWS.md)
- [Linux Bridge Build](docs/BUILDING_ON_LINUX.md)
- [macOS Bridge Build](docs/BUILDING_ON_MACOS.md)

### Release and distribution

- [Release Readiness](docs/RELEASE_READINESS.md)
- [Release Guide](RELEASE_GUIDE.MD)
- [Official Catalog Publishing](docs/OFFICIAL_PUBLISHING.md)
- [LibreOffice Extensions Listing Copy](docs/EXTENSION_CATALOG_SUMMARY.md)
- [Changelog](CHANGELOG.md)

## Security and trust notes

- Documents and keys are processed locally by the extension and Rust bridge. The bridge does not expose a network listener and does not upload document contents to Majikah.
- A TOFU verification result checks signatures using keys embedded in the envelope; it does not independently authenticate the real-world identity of the key owner.
- Integrity validity and identity trust are separate outcomes. A valid signature is not proof of legal authority, affiliation, or identity.
- Signature and sealing timestamps currently use the local system clock. They are not TSA or RFC 3161 attestations.
- The integration is not a legal notarization service.
- Live in-operation progress and in-flight cancellation are not currently provided.
- Never share recovery phrases, account passphrases, private keys, or unprotected backups.

## Upstream cryptographic projects

- [Majik Signature for Rust](https://github.com/Majikah/majik-signature-rs)
- [Majik Key for Rust](https://github.com/Majikah/majik-key-rs)
- [Majik Contact for Rust](https://github.com/Majikah/majik-contact-rs)
- [Majik Signature for TypeScript](https://github.com/Majikah/majik-signature)

## License and credits

[Apache-2.0](LICENSE). Developed by **Josef Elijah Fabian (Zelijah)** for [Majikah Solutions OPC](https://majikah.solutions/about).

- Developer: [Josef Elijah Fabian](https://github.com/jedlsf)
- GitHub: [Majikah](https://github.com/Majikah)
- Project: [majik-signature-libre-office](https://github.com/Majikah/majik-signature-libre-office)
- Contact: [business@majikah.solutions](mailto:business@majikah.solutions)
- Website: [majikah.solutions](https://majikah.solutions)

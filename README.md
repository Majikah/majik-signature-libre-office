# Majik Signature for LibreOffice

[![Developed by Zelijah](https://img.shields.io/badge/Developed%20by-Zelijah-red?logo=github&logoColor=white&style=for-the-badge)](https://thezelijah.world) ![GitHub Sponsors](https://img.shields.io/github/sponsors/jedlsf?style=for-the-badge&label=Sponsors&link=https%3A%2F%2Fgithub.com%2Fsponsors%2Fjedlsf)

[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://opensource.org/licenses/Apache-2.0) ![TypeScript](https://img.shields.io/badge/TypeScript-Ready-blue)

[![IANA MJKSIG](https://img.shields.io/badge/IANA-vnd.majikah.mjksig-green?style=for-the-badge)](https://www.iana.org/assignments/media-types/application/vnd.majikah.mjksig) [![IANA MJKSMAP](https://img.shields.io/badge/IANA-vnd.majikah.mjksmap-green?style=for-the-badge)](https://www.iana.org/assignments/media-types/application/vnd.majikah.mjksmap)

**Sign. Verify. Trust the Chain. Just like Majik.**

Bring local-first Majik Signature document signing and verification into LibreOffice. Create detached signature evidence, collect signatures from expected signers, seal completed envelopes, and inspect document integrity without modifying the original source file.

---

## What it does

Majik Signature for LibreOffice integrates the Majik Key and Majik Signature Rust SDKs with the LibreOffice desktop environment.

- **Detached signing:** signs the exact bytes of a saved local document and creates a separate Signed_ copy with a .mjksig signature sidecar.
- **Hybrid cryptography:** uses the default Ed25519 + ML-DSA-87 signing profile. ML-DSA-87 is standardized in NIST FIPS 204.
- **Multi-signer envelopes:** let an issuer define expected Majik Contact signers, collect their signatures sequentially, and seal the completed envelope.
- **Verification:** checks document bytes, signature records, envelope policy, revisions, and optional seal integrity.
- **Explicit identity checks:** verify using embedded envelope keys (TOFU), one local Majik Key account, or one imported Majik Contact.
- **Local key management:** create or import supported Majik Keys, select an account, and unlock or lock it for signing. Export a selected key as MJKKEY or export all data, keys only, or contacts only as a portable ZIP.
- **Revision history:** verify historical signature commitments and, when retained earlier document files are supplied, check the actual historical file bytes.

The extension uses a Python/UNO integration layer and a local Rust bridge. Signing and verification operate on local files; the bridge is not a network service and does not upload document contents to Majikah.

## Where to find the commands

In a supported open document, use:

**File → Digital Signatures → Majik Signature →**
- Sign
- Verify
- Seal
- Open Majik Signature
- Manage Keys
- About

The separate **Majik Signature** menu also provides quick access to Open Majik Signature, Manage Keys, and About in the LibreOffice modules where that menu is registered.

## Supported documents and validation status

The document adapter recognizes saved local **Writer, Calc, Impress, and Draw** documents. It hashes exact saved file bytes; it does not parse the internal ODF or OOXML structure.

The repository's recorded installed interactive validation confirms signing and verification in **Writer and Calc**. Impress and Draw adapter paths are implemented, but those modules still require release-specific interactive validation before they should be represented as fully validated. Math and other modules are not supported.

Documents must be local files. Remote/cloud URLs are not supported. Verification requires the saved document to have no unsaved edits.

## Get started

1. Install the universal OXT package using the [Installation Guide](./docs/INSTALLATION.md).
2. Open **Manage Keys** and create a new Majik Key or import a supported account/recovery file.
3. Select the account you intend to use. Unlock it when prompted during signing.
4. Open a saved local Writer or Calc document and choose **Sign**.
5. Follow the four-stage **Choose → Configure → Review → Sign** wizard.
6. To check a signature, choose **Verify** and select the identity source you want to trust.

See the complete [How to Use Guide](./docs/USER_GUIDE.md) for key onboarding, trusted contacts, signing, sequential signing, sealing, verification, and revision history.

## Documentation

### For users

- [Installation Guide](./docs/INSTALLATION.md) — install, update, remove, and troubleshoot the OXT.
- [How to Use Guide](./docs/USER_GUIDE.md) — complete walkthrough of the extension's user-facing workflows.
- [FAQ](./docs/FAQ.md) — common questions about signing, verification, keys, contacts, and compatibility.
- [LibreOffice Extensions listing copy](./docs/EXTENSION_CATALOG_SUMMARY.md) — short summary, suggested tags, and full description prepared for catalog submission.

### For developers and maintainers

- [Masterplan](./MASTERPLAN.md) — goals, architecture decisions, phases, and release gates.
- [Implementation checklist](./CHECKLIST.md) — actionable project-wide checklist.
- [Architecture](./docs/ARCHITECTURE.md) — component boundaries, key lifecycle, signing flow, and security requirements.
- [Bridge protocol](./docs/BRIDGE_PROTOCOL.md) — versioned local JSONL request/response contract.
- [Rust bridge guide](./bridge/README.md) — build, operations, import semantics, and security boundaries.
- [UNO shell](./docs/UNO_SHELL.md) — native dialog and menu implementation.
- [Bridge integration](./docs/BRIDGE_INTEGRATION.md) — Python process lifecycle, executable layout, and account UI protocol mapping.
- [Key onboarding implementation](./docs/KEY_ONBOARDING.md) — supported key sources, formats, flows, and compatibility gaps.
- [Detached signing and sealing](./docs/WRITER_SIGNING.md) — signing workflow, sidecar behavior, and current limits.
- [Detached verification](./docs/WRITER_VERIFICATION.md) — integrity, identity trust, and history verification.
- [OXT packaging](./docs/OXT_PACKAGING.md) — package builder, target identifiers, checksums, and release gates.
- [Windows bridge build](./docs/BUILDING_ON_WINDOWS.md) — build the Windows x64 native bridge.
- [Linux bridge build](./docs/BUILDING_ON_LINUX.md) — build the Linux x64 native bridge.
- [macOS bridge build](./docs/BUILDING_ON_MACOS.md) — prepare the Apple Silicon native bridge.
- [Final universal OXT](./docs/BUILDING_FINAL_OXT.md) — combine binaries staged under bin/ into one OXT.
- [Branding and UI](./docs/BRANDING_AND_UI.md) — palette, typography, adaptive appearance, and UI constraints.
- [Official catalog publishing](./docs/OFFICIAL_PUBLISHING.md) — publication preparation and release checklist.
- [Release readiness](./docs/RELEASE_READINESS.md) — first-release scope, evidence, blockers, and final release sequence.
- [Changelog](./CHANGELOG.md) — user-facing changes for version 1.0.0.
- [Release guide](./RELEASE_GUIDE.MD) — binary builds, universal packaging, local key signing, dry-run, and publication procedure.
- [LibreOffice extension description](./LIBREOFFICE_EXTENSION_README.md) — short and long product descriptions for distribution listings.
- [Contributing](./CONTRIBUTING.md) — development and pull-request expectations.
- [Security policy](./SECURITY.md) — safe handling of keys, documents, and vulnerability reports.

## Build commands

Install the TypeScript/Node.js tooling once with npm install, then use:

~~~text
npm run build:windows     # Build Windows x64 bridge
npm run build:linux       # Build Linux x64 bridge
npm run build:macos       # Build macOS Apple Silicon bridge (future platform)
npm run build:current     # Detect and build the current supported host
npm run build:final-oxt   # Assemble one OXT from binaries in bin/
npm run typecheck         # Type-check TypeScript build tooling
npm run test:python       # Run Python packaging/unit tests
npm run release:sbom      # Generate the SPDX SBOM and report
npm run release:dry-run   # Prepare and sign locally without publishing
~~~

The final OXT packager requires Windows x64 and Linux x64 bridge binaries under bin/<target>/; it includes the macOS arm64 bridge automatically when present. See Building the final universal OXT. The final OXT and changelog are staged in release-staging/<version>/. The Python test npm command automatically selects python or python3.
## Important security and trust notes

- A passing cryptographic integrity check does **not** automatically identify the real-world person who controls a signing key.
- TOFU verifies with public keys embedded in the signature envelope. It does not independently authenticate those keys.
- Account and contact modes compare signers against exactly one identity selected by the user.
- Signature timestamps currently come from the local system clock. They are not trusted timestamp-authority (TSA) or RFC 3161 attestations.
- A Majik Signature envelope is cryptographic signature evidence; this extension is not a legal notarization service and does not make a legal-validity determination.
- Keep recovery phrases and passphrases private. Do not send them with documents or signature sidecars.

## Current implementation notes

The default hybrid signing profile requires both classic:ed25519 and pq:ml-dsa-87. Majik Contact identities are public verification identities stored in the `contacts` table, alongside account records, in the same SQLCipher-encrypted database. Account records are stored as passphrase-protected MJKKEY binary BLOBs rather than `MajikKeyJSON`.

The local database key follows the machine-identifier approach used by Majik Signature Desktop, with an application-specific domain string. A machine ID is not a secret: this is machine-bound at-rest encryption, not protection against a local attacker who can read that ID. The database may become inaccessible if the machine identifier changes; export portable data before moving to another device or reinstalling an operating system.

The Manager panel supports ZIP export of all data, keys only, or contacts only, and standalone export of one selected MJKKEY. The trusted-contact manager supports standalone JSON export for one contact. MJKKEY files retain their account passphrase protection. Bulk ZIP archives are not themselves password-encrypted and contain public contact metadata, so keep them secure.

Majik Key import currently supports 12- or 24-word recovery phrases, mnemonic recovery JSON, JSON-only backup ZIP archives, encrypted account JSON, and portable .mjkkey files. **Majik Key PNG recovery files and ZIP archives containing PNG are not supported yet.** This does not apply to Majik Contact PNG cards, which are supported as contact imports.

For packaging status, platform support, and validation evidence, see [OXT packaging](./docs/OXT_PACKAGING.md). A package builder recognizing a target does not mean that a matching OXT has been built and interactively validated for that platform.

## Upstream cryptographic projects

- [Majik Signature for Rust](https://github.com/Majikah/majik-signature-rs) — primary signing and verification implementation.
- [Majik Key for Rust](https://github.com/Majikah/majik-key-rs) — key creation, account import, unlock, and serialization.
- [Majik Contact for Rust](https://github.com/Majikah/majik-contact-rs) — versioned contact identities and contact-card validation.
- [Majik Signature for TypeScript](https://github.com/Majikah/majik-signature) — companion SDK and protocol reference.
- [Majik Key for TypeScript](https://github.com/Majikah/majik-key) — reference implementation for existing key backup formats.

This extension is an integration adapter around the existing Majik cryptographic projects, not a new cryptographic implementation.

---

## License

[Apache-2.0](LICENSE) — free for personal and commercial use.

---

## Author

Developed by **Josef Elijah Fabian (Zelijah)** | [Majikah Solutions OPC](https://majikah.solutions/about)

**Developer**: [Josef Elijah Fabian](https://github.com/jedlsf)

**GitHub**: [https://github.com/Majikah](https://github.com/Majikah)

**Project Repository**: [https://github.com/Majikah/majik-signature-libre-office](https://github.com/Majikah/majik-signature-libre-office)

---

## Contact

- **Business Email**: [business@majikah.solutions](mailto:business@majikah.solutions)
- **Official Website**: [https://www.thezelijah.world](https://www.thezelijah.world)
- **Majikah Ecosystem**: [https://majikah.solutions](https://majikah.solutions)

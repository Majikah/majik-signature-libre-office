# Majik Signature for LibreOffice

**Sign. Verify. Trust the Chain. Just like Majik**

Bring local-first Majik Signature signing and verification into LibreOffice Writer, Calc, Impress, and Draw.

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](./LICENSE)
![Version: 1.0.0](https://img.shields.io/badge/version-1.0.0-blue)

Majik Signature for LibreOffice connects the existing Majik Signature cryptographic ecosystem to LibreOffice through a native, local-first extension. The product is free to use for core signing and verification, with hybrid Ed25519 + ML-DSA-87 (NIST FIPS 204) signatures and user-controlled local keys.

The extension includes a persistent local key-service bridge, native UNO account manager, quick Home-panel account selector, and a standard-library OXT packager with a Windows x86-64 build script. Version 1.0.0 keeps the existing Majik Signature menu and adds File → Digital Signatures → Majik Signature with Sign, Verify, Seal, Open Majik Signature, Manage Keys, and About actions. New unsaved documents receive an explicit Save As confirmation before the signing wizard opens. Detached signing and verification are implemented for saved local Writer, Calc, Impress, and Draw documents by hashing their exact file bytes. The four-stage Choose → Configure → Review → Sign wizard supports expiration, Majik Contact expected signers, sequential V2 envelope append, and issuer-only sealing. Verification supports explicit TOFU/account/contact identity modes, revision commitments, archive-assisted history checks, and one-time alternate-sidecar selection. The project owner confirms that the extension installs and signs/verifies Writer and Calc in a real LibreOffice installation. Impress and Draw still need interactive confirmation; Math and other modules are unsupported. Majik Key PNG recovery, live progress/cancellation, full OXT build/install CI, and public release work remain outstanding.

## Project goals

- Add a dedicated Majik Signature menu and accessible commands to LibreOffice.
- Provide first-class Majik Key onboarding and a quick Home-panel selector. The first account is highlighted by default without unlocking it; a single click selects the active account for the current LibreOffice session, and Sign uses that selection.
- Create or import supported Majik Keys using recovery phrases and existing backup/account formats.
- Sign the exact saved bytes of a document using the existing Majik Signature Rust SDK.
- Make detached `.mjksig` signatures the initial default so source documents remain unchanged.
- Resolve existing `Signed_` outputs explicitly: users may replace only the adjacent `.mjksig` sidecar for the existing output or choose another folder for a fresh copy.
- Verify signature integrity and, when supplied, verify against signer public keys obtained from a trusted source.
- Keep cryptographic operations in Rust; use Python/UNO only as the LibreOffice integration layer.
- Produce a reproducible, installable `.oxt` package suitable for submission to the official [LibreOffice Extensions](https://extensions.libreoffice.org/) catalog.

A catalog listing would be a third-party extension listing, not a claim that the extension is built into or endorsed by The Document Foundation.

## Architecture

```text
LibreOffice Writer / Calc / Impress / Draw
              |
       Python + UNO layer
   menus, dialogs, document state
              |
       Local Rust bridge
       structured IPC contract
              |
  majik-key + majik-signature Rust crates
  account import/create, unlock, key checks,
  signing, verification, streaming and .mjksig
              |
        local encrypted key store
        detached signature evidence
```

The bridge uses the Rust SDK APIs directly for secure, in-memory key operations. The existing `majik-key` CLI remains useful for standalone management, diagnostics, and parity testing; it is not invoked for every UI operation. The bridge does not put passphrases or recovery phrases in command-line arguments, environment variables, logs, or temporary plaintext files.

## Trusted signer contacts and verification modes

Trusted signers are stored as **Majik Contact** identities, not as copies of local Majik Key accounts. The Rust bridge validates imported contact records and contact-card JSON with the `majik-contact` crate, normalizes them to versioned JSON, and stores those records locally under the extension's private data directory. There is no separate contact file format.

The contact manager accepts a Majik Contact JSON record, exported contact-card JSON, or a MajikBytes PNG contact card. It rejects a contact when its fingerprint matches any locally stored account or when any supported signing public key matches a local account's corresponding public key. A contact must also contain at least one supported signing key. Contact summaries shown in dialogs expose labels, fingerprints, and algorithm identifiers only.

Each document verification begins with an explicit identity choice:

| Mode | Verification source |
| --- | --- |
| **TOFU** | Public keys embedded in the signature envelope. No local account or trusted contact is applied. |
| **My Majik Key account** | One selected local account. The active account is preselected when available; an account must be created or imported before this mode can run. |
| **Trusted signer contact** | One deliberately selected saved contact. The user must import a contact before this mode can run. |

Only the identity chosen for the current verification is supplied to the verification engine. Saved contacts and other local accounts are not automatically combined. A passing integrity check under TOFU does not by itself establish the signer's real-world identity.

## Majik Key onboarding

Signing requires a supported Majik Key account with the private key material required by the selected signature profile. Current onboarding support and remaining format gaps:

| Source | Current support |
| --- | --- |
| Direct 12- or 24-word BIP-39 phrase | **Implemented:** create/restore a local encrypted vault with a new passphrase. |
| Majik Key PNG backup | **Unsupported:** compatible Rust MajikByte `PngCodec` and interoperability fixtures are still required. |
| Mnemonic backup JSON | **Implemented:** validate recovery payload and create a fresh encrypted vault with a new passphrase. |
| Encrypted account JSON | **Implemented:** preserve the existing encrypted account and unlock it with its existing passphrase. |
| Portable `.mjkkey` account file | **Implemented:** validate/load the binary container, preserve the encrypted account, and unlock with the existing passphrase. |
| JSON-only Majik Key ZIP backup | **Implemented:** import supported JSON-only archives. ZIPs containing PNG remain unsupported. |

Recovery backups and encrypted account files are different formats and must not be treated interchangeably. See [Key onboarding](./docs/KEY_ONBOARDING.md) for the format matrix, onboarding UX, Rust/CLI capabilities, and security boundaries.

New local LibreOffice vault files use the passphrase-encrypted `.mjkkey` binary container. Existing encrypted account JSON files remain readable and are migrated after a validated MJKKEY replacement is committed; JSON recovery backups continue to be accepted as imports.

## Upstream cryptographic projects

- [Majik Signature for Rust](https://github.com/Majikah/majik-signature-rs) — primary signing and verification implementation.
- [Majik Signature for TypeScript](https://github.com/Majikah/majik-signature) — companion SDK and protocol reference.
- [Majik Key for Rust](https://github.com/Majikah/majik-key-rs) — primary key creation, account import, unlock, and serialization library.
- [Majik Key for TypeScript](https://github.com/Majikah/majik-key) — reference implementation for PNG backup interoperability and existing onboarding behavior.
- [Majik Contact for Rust](https://github.com/Majikah/majik-contact-rs) — versioned contact identities, contact cards, and strict JSON validation.

This project is an integration adapter, not a new cryptographic implementation or a new language port.

## Initial product scope

1. Majik Key onboarding, local account selection, secure unlock/lock, and signing-profile compatibility checks.
2. LibreOffice Writer, Calc, Impress, and Draw: saved-document state handling, detached signing, detached verification, and signature details. The bridge hashes exact saved file bytes without parsing the office format.
3. Interactive validation of every declared module and representative ODF/OOXML file types; Writer and Calc are currently owner-confirmed, while Impress and Draw remain unverified in an installed build.
4. Platform-specific packaging, installation testing, accessibility, localization, and release automation.

The supported document extensions and LibreOffice versions will be declared only after compatibility tests. Saved ODF and OOXML files are treated as opaque byte streams; representative format-specific installed tests are still needed before those extensions are advertised as validated.

## Documentation

- [Masterplan](./MASTERPLAN.md) — goals, architecture decisions, phases, and release gates.
- [Implementation checklist](./CHECKLIST.md) — actionable project-wide checklist.
- [Key onboarding](./docs/KEY_ONBOARDING.md) — supported key sources, formats, flows, and compatibility gaps.
- [Bridge protocol](./docs/BRIDGE_PROTOCOL.md) — versioned local JSONL request/response contract.
- [Rust bridge guide](./bridge/README.md) — build, operations, import semantics, and security boundaries.
- [UNO shell](./docs/UNO_SHELL.md) — native dialog and menu implementation.
- [Branding and UI](./docs/BRANDING_AND_UI.md) — palette, Fira Sans behavior, and UI constraints.
- [Accessibility and adaptive theme](./docs/BRANDING_AND_UI.md#adaptive-libreoffice-appearance) — host-theme adaptation, contrast handling, font scaling, and remaining interactive validation.
- [Architecture](./docs/ARCHITECTURE.md) — component boundaries, key lifecycle, signing flow, and security requirements.
- [Bridge integration](./docs/BRIDGE_INTEGRATION.md) — Python process lifecycle, executable layout, and account UI protocol mapping.
- [OXT packaging](./docs/OXT_PACKAGING.md) — package builder, supported target identifiers, local build process, checksums, and remaining CI/install gates.
- [Local Windows build](./docs/BUILDING_ON_WINDOWS.md) — Windows requirements, PowerShell build steps, checksum verification, and LibreOffice installation.
- [LibreOffice signing](./docs/WRITER_SIGNING.md) — save-before-sign workflow, bounded streaming behavior, sidecar safety, and current limits.
- [LibreOffice verification](./docs/WRITER_VERIFICATION.md) — streaming sidecar verification, integrity vs identity trust, and current limitations.
- [Official catalog publishing](./docs/OFFICIAL_PUBLISHING.md) — `.oxt` package and submission readiness.
- [Contributing](./CONTRIBUTING.md) — development and pull-request expectations.
- [Security policy](./SECURITY.md) — safe handling of keys, documents, and vulnerability reports.

## Current validation evidence

The project owner reports that the extension has been installed successfully and that detached signing and verification work in Writer and Calc in a real LibreOffice installation. The exact OS/LibreOffice build, extension version, and OXT checksum still need to be recorded in the release validation matrix. Adapter unit tests cover Impress and Draw service paths, but those modules have not yet been confirmed in an installed interactive test.

Current GitHub Actions workflows run the Rust bridge checks and Python/UNO shell checks on Windows and Ubuntu. They do not yet build the full OXT target matrix or execute the integration scripts under `tests/integration/`.

## Project status

| Area | Status |
| --- | --- |
| Repository scaffold and project plan | Complete |
| Majik Key onboarding and account manager | Rust lifecycle and native UNO account manager implemented |
| Rust process bridge | Persistent JSONL bridge with encrypted account lifecycle, Majik Contact management, module-neutral detached signing/verification, envelope inspection, append, and issuer sealing |
| UNO extension | Native shell, account/contact managers, multi-module file adapter, signing wizard, verification panel, sealing, and structured result UI |
| Detached signing | Four-stage wizard, hybrid expected-signer allowlists, external sidecars, expiry presets, sequential V2 signer append, and issuer sealing implemented |
| Detached verification | Revision-aware verification for supported LibreOffice modules with commitment-only and archive-assisted history, TOFU/account/contact modes, and structured results |
| `.oxt` packaging | Standard-library packager, target validation for Linux x86-64/Windows x86-64/macOS arm64, committed Cargo.lock, and Windows local build script; full OXT matrix/install CI not yet wired |
| Interactive module validation | Writer and Calc confirmed by project owner; Impress and Draw pending |
| Official catalog submission | Not started |

## License

Apache-2.0. See [LICENSE](./LICENSE). Before catalog submission, confirm the current Extension Center license requirements and metadata workflow; see [Official catalog publishing](./docs/OFFICIAL_PUBLISHING.md).


### Native UI experience

The extension package declares the Majik PNG logo as its Extension Manager icon. Native dialogs are scaled and centered within LibreOffice's taskbar-aware usable desktop area, keeping the panels and their navigation controls visible on shorter screens. Cold Rust bridge initialization is shown in a branded non-blocking startup overlay. The signing wizard provides native expiration controls, bounded 12-hour time entry with five-minute dropdown steps, external sidecar loading, and searchable available/selected expected-signer panes. Signing and verification timestamps appear as localized relative times with the full local date/time available on hover. Contact search prioritizes exact and substring matches, supports fuzzy name matching, and searches public-key fragments within the Rust bridge without exporting key bytes to the UI.

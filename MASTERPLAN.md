# Majik Signature for LibreOffice — Masterplan

**Status:** Pre-alpha; detached signing and verification implemented; release hardening ongoing  
**Last reviewed:** 2026-12-17  
**Repository:** [Majikah/majik-signature-libre-office](https://github.com/Majikah/majik-signature-libre-office)  
**Distribution goal:** Installable LibreOffice `.oxt` packages, followed by a third-party listing in the official LibreOffice Extensions catalog.

This document records the current architecture, delivered scope, known limitations, and release gates. The operational task list is [CHECKLIST.md](./CHECKLIST.md).

## 1. Vision and product boundary

Bring local-first Majik Signature detached document signing and verification into LibreOffice through a native UNO extension and a local Rust bridge. Users should be able to sign saved office files, collect expected signers, seal a completed envelope, and verify document integrity and signer trust without having to use a cryptographic command line.

The integration reuses the existing Majik Key and Majik Signature Rust SDKs. It is not a new cryptographic implementation, does not replace LibreOffice's native X.509/XML signing panel, and does not upload documents or private keys to Majikah services.

### Current document-module scope

The adapter currently recognizes these LibreOffice document services:

- Writer
- Calc
- Impress
- Draw

The bridge signs and verifies the exact saved file bytes. It does not parse office documents or produce format-specific embedded signatures. Math and other unsupported modules are rejected.

The project owner has confirmed successful installation and signing/verification in a live LibreOffice installation for **Writer and Calc**. Adapter-level automated tests also cover the Calc, Impress, and Draw service paths, but installed interactive validation for Impress and Draw has not yet been confirmed. Release claims must follow the evidence matrix in [CHECKLIST.md](./CHECKLIST.md).

A LibreOffice Extensions catalog listing would be an independent third-party listing. It must not be represented as inclusion in LibreOffice core or endorsement by The Document Foundation.

## 2. Product and security principles

1. **Use the upstream SDKs.** Cryptographic operations, key derivation, signature verification, envelopes, and file hashing belong in Rust.
2. **Keep the extension local-first.** Documents, private keys, and recovery phrases are processed locally. The extension is not a remote signing service.
3. **Sign exact saved bytes.** Do not sign stale on-disk content when the active document has unsaved edits.
4. **Preserve originals.** A new signing flow creates a byte-identical `Signed_` copy and detached `.mjksig` evidence. Existing-envelope append changes only the explicitly selected sidecar.
5. **Make overwrite behavior explicit.** New sidecars use no-clobber writes; envelope updates are deliberate and atomic; sealing writes a separate `Sealed_` sidecar.
6. **Separate integrity from identity.** Embedded public keys support integrity-only verification, not real-world identity. Trust must come from the explicitly selected local account or trusted contact.
7. **Fail closed.** Unsupported document modules, malformed inputs, key-readiness failures, untrusted identity claims, and path races must produce clear errors.
8. **No silent downgrade.** The default signing profile requires Ed25519 + ML-DSA-87.

## 3. Current architecture

```text
LibreOffice Writer / Calc / Impress / Draw
                  |
            Python + UNO adapter
       menus, document state, dialogs,
        account/contact user interface
                  |
        Persistent local Rust bridge
          versioned JSONL over pipes
                  |
     Majik Key Rust + Majik Signature Rust
       account lifecycle, signing, verify,
         envelope inspection and sealing
                  |
          local encrypted account vaults
          detached .mjksig evidence
          public-only trusted contacts
```

### Responsibilities

| Component | Owns |
| --- | --- |
| LibreOffice | Active document, save lifecycle, module detection, native panels and file pickers |
| Python/UNO | UI state, path/document-state validation, request mapping, local process lifecycle |
| Rust bridge | Protocol validation, account lifecycle, streaming file access, signer policy checks, seal/verify operations |
| Majik Key / Signature SDKs | Keys, signature algorithms, envelope semantics, cryptographic verification |
| OXT package | Extension metadata, configuration, Python modules, resources, and exactly the matching native helper |

The Python layer contains no cryptographic primitives. The bridge is a local child process, not a network listener. It uses JSONL stdin/stdout, a fixed executable path, no shell, and no secret-bearing argv or environment variables.

## 4. Delivered functionality

### Majik Key account lifecycle

Implemented through native UNO panels and the Rust bridge:

- Generate/create accounts from 12- or 24-word BIP-39 phrases.
- Restore directly from a user-supplied phrase.
- Import mnemonic recovery JSON, encrypted account JSON, portable `.mjkkey`, and supported JSON-only ZIP backups.
- Create encrypted local vaults, preserve existing encrypted account identity on account imports, and unlock using the appropriate passphrase.
- List, select, rename, unlock, lock, and remove local accounts.
- Display key readiness for the default Ed25519 + ML-DSA-87 profile.

Not supported: MajikByte PNG account-recovery import/export and ZIP archives containing PNG. The Rust Majik Key crate exposes a `PngCodec` interface but the compatible MajikByte codec is not bundled. This is separate from Majik Contact PNG card import.

### Detached signing, expected signers, and sealing

Implemented through the four-step Choose → Configure → Review → Sign wizard:

- Sign exact saved local document bytes through Majik Signature V2 streaming APIs.
- Use 1 MiB streaming chunks with a 100 GiB per-document ceiling.
- Create a byte-identical `Signed_` output copy and an adjacent `.mjksig` sidecar for a new signing operation.
- Configure expiry and an expected-signer allowlist of compatible Majik Contacts.
- Continue an existing unsealed envelope from an explicitly selected sidecar, including one stored in a separate folder.
- Require the exact document bytes and an outstanding expected signer when appending. The issuer's allowlist remains immutable.
- Permit a saved, unchanged, read-only file for an authorized append without saving or modifying the source.
- Seal only when all expected signers have signed and the selected key is the original issuer; create a separate `Sealed_` sidecar.

### Detached verification and trust

Implemented:

- Verify current saved document bytes against V2 detached signature evidence.
- Inspect envelope policy, signature records, revision links, version chain, and optional seal integrity.
- Distinguish older signature commitments from verification of the actual historical file bytes.
- Optionally verify retained previous revisions selected by the user, streaming their bytes and matching hashes against the revision chain.
- Recover a moved/renamed sidecar with an explicit one-time sidecar picker.
- Use exactly one selected identity source: TOFU, one local Majik Key account, or one trusted Majik Contact.
- Keep integrity-only verification distinct from identity-pinned verification.
- Never save or modify the document or sidecar during verification; saved read-only documents are accepted.

### Current native UI

- Home dashboard with Sign, Verify, Seal, Manage Keys, Manage Contacts, and About actions.
- Native account and trusted-contact managers.
- Signing wizard with expected-signer search, expiry presets, custom local date/time, and external sidecar loading.
- Result panels with structured signer/technical tables.
- Adaptive dialog sizing against LibreOffice's taskbar-aware work area (maximum 80% of work-area width and height).
- Bounded 12-hour time entry: hour 1–12, minute 00–59, five-minute dropdown steps, typed minute values allowed.
- Relative timestamp labels with absolute local date/time in hover help. Stored timestamps remain unchanged; presentation converts UTC to the local display timezone and follows available locale clock conventions.

Generated timestamps are local system-clock timestamps. Majikah TSA/RFC 3161 attestation is **not implemented**.

## 5. File and protocol constraints

| Item | Current behavior / ceiling |
| --- | --- |
| Bridge request line | 44 MiB |
| Decoded account import | 32 MiB |
| Contact JSON import | 16 MiB |
| Per document signing/verification | 100 GiB |
| Streaming chunk size | 1 MiB |
| Detached sidecar | 16 MiB |
| Signer records per sidecar | 32 |
| Historical files | 127 files, 100 GiB aggregate |

The bridge rechecks source/sidecar file identity and metadata around operations, rejects final-component symlinks/reparse points and special files, and uses atomic replacement/no-clobber semantics where applicable.

The current serial request/response transport does not expose live progress events or in-flight cancellation. Python cannot guarantee complete zeroization of immutable strings/parser copies, even though mutable transport buffers are overwritten where possible and Rust secret wrappers use zeroization facilities.

## 6. Validation state and CI

### Owner-confirmed installed behavior

- Extension installation and launch succeeded.
- Writer detached signing and verification succeeded.
- Calc detached signing and verification succeeded.
- Platform, exact LibreOffice build, extension package version, and artifact checksum should be captured in the validation record before release.

### Automated workflows on `main`

| Workflow | Matrix | What it runs |
| --- | --- | --- |
| Rust bridge CI | Ubuntu, Windows | `cargo fmt --check`, `cargo test --all-targets`, Clippy with warnings denied, release build; Windows also parses the PowerShell build script |
| UNO shell checks | Ubuntu, Windows | Python compile, Python unit tests under `tests/python`, XML parsing for extension configuration files |

The current workflows do not build a full OXT target matrix and do not run the headless LibreOffice integration scripts. The scripts under `tests/integration/` exist and compile in CI, but their runtime scenarios remain an explicit automation task. The package builder has unit tests. A local Windows packaging script is available.

The package builder supports Linux x86-64, Windows x86-64, and macOS arm64 target identifiers, but a supported packager target must not be confused with a CI-produced or interactively validated artifact.

## 7. Roadmap and release gates

### Completed foundation: Rust bridge and account management

The persistent bridge, encrypted account lifecycle, default-hybrid readiness checks, trusted contacts, and structured protocol are implemented and tested. Remaining key-format work is the compatible MajikByte PNG codec and desktop ZIPs containing PNG.

### Completed core: detached signing and verification

Writer/Calc/Impress/Draw module-service adapters and generic byte-stream signing/verification are implemented. The project owner has manually confirmed Writer and Calc. Impress and Draw still need interactive installed-build validation. Representative actual office-file fixtures should be retained as release evidence even though the bridge does not parse file formats.

### Current hardening and UX iteration

Priorities:

- Validate responsive sizing, text readability, layout overflow, keyboard/focus behavior, and accessibility on installed builds.
- Complete visual consistency and usable file/contact/key flows across screens.
- Add live progress and cancellation for large files.
- Wire integration scripts and OXT package/install checks into CI.
- Capture a truthful compatibility matrix and representative screenshots.
- Add the next minor feature requests only after the project owner supplies the exact scope.

### Public release and catalog

Not started. Before release:

- Commit/version a release, changelog, and release notes.
- Build and test real OXT artifacts for each claimed platform/architecture.
- Test installation, update, disable/enable, and removal on clean LibreOffice profiles.
- Record tested LibreOffice versions, modules, and representative document formats.
- Review dependency licenses and redistribution requirements.
- Verify live Extension Center rules and prepare screenshots, metadata, privacy/security notes, checksums, and provenance.
- Submit as an independent third-party extension and address catalog review.

## 8. Explicit non-goals and unsupported claims

- Do not claim legal notarization or independent identity from embedded public keys.
- Do not claim trusted timestamps; current timestamps use the local system clock.
- Do not claim Majik Key recovery PNG support.
- Do not claim Math support or embedded LibreOffice-native signatures.
- Do not infer that a module is release-validated merely because LibreOffice can open its file or the adapter unit test passes.
- Do not claim that the current CI builds every OXT or runs installed-LibreOffice integration.
- Do not claim endorsement or inclusion in LibreOffice core.

## 9. Project references

- [Project checklist](./CHECKLIST.md)
- [Architecture and security boundaries](./docs/ARCHITECTURE.md)
- [Key onboarding](./docs/KEY_ONBOARDING.md)
- [Bridge protocol](./docs/BRIDGE_PROTOCOL.md)
- [OXT packaging](./docs/OXT_PACKAGING.md)
- [Windows build guide](./docs/BUILDING_ON_WINDOWS.md)
- [Detached signing and sealing](./docs/WRITER_SIGNING.md)
- [Detached verification](./docs/WRITER_VERIFICATION.md)
- [Official catalog publishing](./docs/OFFICIAL_PUBLISHING.md)

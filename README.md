# Majik Signature for LibreOffice

**Bring Majik Signature signing and verification into LibreOffice Writer, Calc, and Impress.**

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](./LICENSE)
![Status: pre-alpha](https://img.shields.io/badge/status-pre--alpha-orange)

Majik Signature for LibreOffice is a planned LibreOffice extension that will let users sign and verify office documents using the existing Majik Signature cryptographic ecosystem.

The project is in its scaffold stage. **Signing, verification, the UNO integration, the Rust bridge, and the installable extension package have not been implemented yet.**

## Project goals

- Add a dedicated Majik Signature menu and accessible commands to LibreOffice.
- Sign the exact saved bytes of a document using the existing Majik Signature Rust SDK.
- Make detached `.mjksig` signatures the initial default so source documents remain unchanged.
- Verify signature integrity and, when supplied, verify against signer public keys obtained from a trusted source.
- Keep cryptographic operations in Rust; use Python/UNO only as the LibreOffice integration layer.
- Produce a reproducible, installable `.oxt` package suitable for submission to the official [LibreOffice Extensions](https://extensions.libreoffice.org/) catalog.

A catalog listing would be a third-party extension listing, not a claim that the extension is built into or endorsed by The Document Foundation.

## Planned architecture

```text
LibreOffice Writer / Calc / Impress
              |
       Python + UNO layer
   menus, dialogs, document state
              |
       Local process bridge
       structured IPC contract
              |
    Existing Majik Signature Rust SDK
    + Majik Key Rust dependency
              |
      detached .mjksig evidence
```

The exact process-bridge design and binary packaging strategy are architectural spikes in the [masterplan](./MASTERPLAN.md). The extension must not put passphrases in command-line arguments, environment variables, UNO configuration, logs, or document metadata.

## Upstream cryptographic projects

- [Majik Signature for Rust](https://github.com/Majikah/majik-signature-rs) — primary cryptographic implementation to reuse.
- [Majik Signature for TypeScript](https://github.com/Majikah/majik-signature) — companion SDK and protocol reference.
- [Majik Key for Rust](https://github.com/Majikah/majik-key-rs) — key-management dependency used by the Rust ecosystem.

This project is an integration adapter, not a new cryptographic implementation or language port.

## Initial product scope

1. LibreOffice Writer: save-state handling, detached signing, detached verification, and signature details.
2. Calc and Impress integration using the same document and bridge contracts.
3. Platform-specific packaging, installation testing, accessibility, localization, and release automation.

The supported document extensions and LibreOffice versions will be declared only after compatibility tests. The initial format target is saved ODF and OOXML documents; detached signing operates on the document's exact file bytes.

## Documentation

- [Masterplan](./MASTERPLAN.md) — goals, architecture decisions, phases, and release gates.
- [Implementation checklist](./CHECKLIST.md) — actionable project-wide checklist.
- [Architecture](./docs/ARCHITECTURE.md) — component boundaries, signing flow, and security requirements.
- [Official catalog publishing](./docs/OFFICIAL_PUBLISHING.md) — `.oxt` package and submission readiness.
- [Contributing](./CONTRIBUTING.md) — development and pull-request expectations.
- [Security policy](./SECURITY.md) — safe handling of keys, documents, and vulnerability reports.

## Project status

<badge-placeholder/>

| Area | Status |
| --- | --- |
| Repository scaffold and project plan | In progress |
| UNO extension | Not started |
| Rust process bridge | Not started |
| Detached signing and verification | Not started |
| `.oxt` packaging and install tests | Not started |
| Official catalog submission | Not started |

## License

Apache-2.0. See [LICENSE](./LICENSE). Before catalog submission, confirm the current Extension Center license requirements and metadata workflow; see [Official catalog publishing](./docs/OFFICIAL_PUBLISHING.md).

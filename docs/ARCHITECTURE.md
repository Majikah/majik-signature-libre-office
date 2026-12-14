# Architecture and Security Boundaries

## Status

This is the intended architecture. It records design constraints and open decisions; it is not a description of implemented code.

## Component responsibilities

| Layer | Technology | Owns | Must not own |
| --- | --- | --- | --- |
| Office host | LibreOffice + UNO | Active document, save lifecycle, menu/toolbar, dialogs, progress UI | Cryptographic primitives or key serialization |
| Extension adapter | Python | UNO controllers, request validation, user interaction, process lifecycle | Signature algorithms, trust policy shortcuts, secret persistence |
| Local bridge | Rust executable | IPC validation, file streaming, key unlock boundary, SDK invocation, structured result | Office UI and document rendering |
| Cryptographic SDK | `majik-signature` + `majik-key` | Protocol, algorithms, envelopes, key handling, file signing and verification | LibreOffice-specific UX |
| Package | `.oxt` | Extension metadata, configuration, Python components, resources, and selected helper files | Untracked downloads or undeclared runtime installs |


## Key onboarding and account lifecycle

A first-run gate and reusable account manager are required. A user must have a supported Majik Key before signing can be enabled.

The planned interaction is based on the reusable onboarding patterns in [Majik Signature Desktop](https://github.com/Majikah/majik-signature-desktop) and [Majikah Solutions](https://github.com/jedlsf/majikah-solutions):
- Create: setup → phrase reveal → random-word confirmation → create encrypted account.
- Import: choose a backup/account file or enter a phrase manually → validate → name/select account.
- Reuse one flow for first-run onboarding and later account management.

### Supported key sources and passphrase semantics

| Source | Meaning | Restore behavior |
| --- | --- | --- |
| Direct 12/24-word phrase | BIP-39 root secret | Validate and derive a new encrypted vault with a new passphrase. |
| MajikByte PNG backup | Mnemonic recovery backup | Decode using a compatible Rust codec, then derive a new encrypted vault with a new passphrase. |
| Mnemonic backup JSON | Plaintext recovery words + metadata | Validate backup schema, then derive a new encrypted vault with a new passphrase. |
| Encrypted account JSON | Existing encrypted account | Load account and unlock with its existing passphrase. |
| .mjkkey account file | Existing encrypted account in binary container | Validate header/CBOR, load locked, and unlock with its existing passphrase. |
| ZIP recovery backup | JSON/PNG mnemonic backup and instructions | Bound archive processing; validate payloads and reject mismatched JSON/PNG identities. |

Do not classify by filename extension alone. A .json file may be a plaintext mnemonic backup or an encrypted account export. Validate the schema and route it to the correct import flow. Recovery backups create a fresh encrypted vault; account containers preserve the existing identity and encrypted key blobs.

### PNG codec compatibility gate

TypeScript Majik Key supports MajikByte PNG through the optional MajikByte package. The Rust Majik Key crate currently provides a PngCodec trait, but does not bundle the MajikByte codec; the Rust CLI documents PNG backup import as unsupported. The Rust bridge must provide or adopt a compatible codec and test it against TypeScript-generated fixtures before PNG support is advertised. A generic PNG decoder is not sufficient.

The desktop backup ZIP contains backup.json, backup.png, and a README. Rust ZIP restore can use the JSON entry, but full parity, PNG preference, and conflicting-payload detection require the codec.

### Account readiness

The default hybrid Majik Signature profile requires Ed25519 and ML-DSA-87 private material. Check the selected account is unlocked and has the exact required key IDs before signing. Older/incomplete accounts may require the original mnemonic and current passphrase to add missing seed-derived keys; an encrypted account file alone cannot recreate those keys.

### CLI strategy

Use Rust Majik Key library APIs directly from the Rust bridge for UI-driven create/import/unlock operations. Keep the existing majik-key CLI for standalone management, diagnostics, and parity tests. Do not automate its mnemonic commands with temporary plaintext files or secret-bearing environment variables. The passphrase-stdin option is preferable to argv for supported CLI commands, but it does not remove the risks of making a CLI the extension's primary in-process key API.

### Secret and storage boundary

Persist only encrypted account JSON or .mjkkey data and non-secret metadata. Never persist mnemonics, passphrases, decrypted private keys, or plaintext standalone keypair exports. Lock/zeroize secrets on user request, cancellation, operation failure, configured timeout, and application shutdown. Optional OS credential-store integration is a later opt-in feature after platform-specific security review.

## Process bridge

The preferred starting point is a local Rust helper that depends on the existing Rust SDKs. Use the Majik Key and Majik Signature Rust library APIs directly for UI-driven account creation, import, unlock, signing, and verification. The existing `majik-key` CLI remains useful for standalone management, diagnostics, and parity tests; the `mjksig` CLI should also be evaluated for supported file operations. Neither CLI's terminal-oriented interface should be assumed to be a safe app IPC protocol.

The bridge contract should be:

- Versioned, documented, and strictly validated.
- Structured (JSON request/response is a candidate); no shell command strings.
- Designed for paths/streams rather than base64-encoding entire office documents through Python.
- Deterministic about exit status, cancellation, and error codes.
- Machine-readable on stdout, with non-sensitive diagnostics on stderr.
- Free of secrets in argv, environment variables, logs, persistent config, or temporary files.

For each operation, the bridge should receive an explicit action, protocol/profile selection, input document path, output artifact path, and the necessary trusted-key or signing-key reference. Secret-bearing values need a protected input channel and must remain in memory only as long as required. The exact key-unlock mechanism is an open design decision and must be security-reviewed before implementation.

## Signing sequence

Before signing begins, confirm that the selected account is unlocked and contains the private keys required by the selected signature profile. For the default hybrid profile, require Ed25519 and ML-DSA-87. Never silently downgrade to a weaker profile when a required key is missing.

1. UNO identifies the active document and checks that it has a filesystem-backed URL.
2. The extension prompts the user to save pending changes.
3. The extension confirms the save succeeded and resolves the local path safely.
4. The Rust bridge opens the document and uses the SDK's detached-file signing flow.
5. The bridge writes the detached `.mjksig` artifact atomically, protecting any existing destination.
6. The extension presents the result and artifact location.

A signing operation must not silently sign an older on-disk version when the active document still has unsaved changes. It must also detect or safely handle a document being replaced or changed during processing.

## Verification sequence

1. Resolve the original document and detached signature artifact.
2. Obtain expected signer public keys from the user's configured trusted source.
3. Pass file paths and trust inputs to the Rust bridge.
4. Verify the exact file bytes using the Rust SDK.
5. Display cryptographic validity separately from signer identity trust.

The interface must clearly distinguish at least:

- **Invalid:** verification failed, data was changed, or the artifact is malformed/unsupported.
- **Valid — trusted signer matched:** signature verifies and matches an independently trusted signer key.
- **Valid — identity not independently verified:** integrity checks pass, but there is no trusted signer key pin.

A display name, claimed timestamp, embedded key, or self-reported metadata is not a trust anchor by itself.

## Package layout target

The exact layout is to be finalized during the OXT prototype. A likely source layout is:

```text
extension/
  description.xml
  META-INF/
    manifest.xml
  Addons.xcu
  python/
    majik_signature/
      __init__.py
      commands.py
      document.py
      dialogs.py
      bridge.py
  resources/
    icons/
  registration/
bridge/
  Cargo.toml
  src/
tests/
  python/
  bridge/
  fixtures/
scripts/
  build-oxt.*
  validate-oxt.*
```

Do not add empty UNO components or pretend this structure is already functional. The first extension PR should introduce real entry points and a validated manifest together.

## Packaging choices

The Extension Manager installs `.oxt` packages, which are ZIP-based archives. The package normally includes `description.xml` and `META-INF/manifest.xml`; the manifest declares files that require registration. Python UNO components are registered with the Python component media type. Native UNO components may need platform-specific manifest entries.

The Rust bridge may be packaged as a normal helper file rather than a UNO native component. Decide whether to ship one multi-platform archive or separate platform-specific OXT assets after proving extraction paths, executable permissions, architecture selection, and catalog platform metadata.

## Compatibility strategy

- Test against actual LibreOffice releases and operating systems before claiming support.
- Use the Python runtime and UNO bridge provided by the tested LibreOffice distribution; do not assume an arbitrary system Python or pip environment is available.
- Prefer Python standard-library dependencies or bundle and audit any additional dependency.
- Keep the bridge protocol independent from LibreOffice version details.
- Maintain a tested document-format list rather than inferring support from LibreOffice's ability to open a file.

## References

- [LibreOffice SDK API documentation](https://api.libreoffice.org/)
- [Extension Manager help](https://help.libreoffice.org/latest/en-US/text/shared/01/packagemanager.html)
- [Extension package file format](https://wiki.openoffice.org/wiki/Documentation/DevGuide/Extensions/File_Format)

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

## Process bridge

The preferred starting point is a local Rust helper that depends on the existing Rust SDK. The existing `mjksig` CLI should be evaluated before creating a new executable, but its terminal-oriented behavior and current passphrase handling must not be assumed to fit the extension.

The bridge contract should be:

- Versioned, documented, and strictly validated.
- Structured (JSON request/response is a candidate); no shell command strings.
- Designed for paths/streams rather than base64-encoding entire office documents through Python.
- Deterministic about exit status, cancellation, and error codes.
- Machine-readable on stdout, with non-sensitive diagnostics on stderr.
- Free of secrets in argv, environment variables, logs, persistent config, or temporary files.

For each operation, the bridge should receive an explicit action, protocol/profile selection, input document path, output artifact path, and the necessary trusted-key or signing-key reference. Secret-bearing values need a protected input channel and must remain in memory only as long as required. The exact key-unlock mechanism is an open design decision and must be security-reviewed before implementation.

## Signing sequence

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

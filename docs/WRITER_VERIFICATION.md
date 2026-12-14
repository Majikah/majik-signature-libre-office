# Writer Detached Verification MVP

## Scope

This milestone verifies the adjacent detached .mjksig sidecar for a saved, unchanged local Writer document. It does not write to the document or sidecar.

The first implementation supports a current document revision. It rejects envelopes containing more than one historical document revision rather than claiming to verify unavailable historical bytes. Calc, Impress, embedded-envelope verification, and user-selected sidecar browsing are not included.

## User workflow

1. Open the Writer document and save it. The document must not have unsaved changes.
2. Open the Majik Signature dashboard and choose Verify Document.
3. The extension resolves the local file path and asks the Rust bridge to inspect the adjacent sidecar. For report.odt, the sidecar name is report.odt.mjksig.
4. Rust validates the source and sidecar paths, parses the MJKSIG container, checks envelope integrity, and streams the exact saved document bytes through each signer record's verifier.
5. The UI reports whether cryptographic integrity passed and separately whether signer identities were pinned to the selected local account or the persistent trusted-signer store.

The verification workflow never calls store() or saves the active document. Unsaved changes are rejected so that the displayed document state cannot be confused with the bytes being verified. Read-only documents may be verified.

## Integrity and identity trust are separate

The result includes these fields:

- integrity_valid: the signer records verified against the supplied document bytes, and the applicable envelope policy, revision, and seal integrity checks passed.
- identity_trusted: every signer record matched an independent local trust source: the selected Majik Key account or a persistent trusted-signer entry.
- trust_status: identity_pinned, partially_trusted, integrity_only, or invalid.
- signatures: per-signer validity, algorithm list, and key source (caller, trusted_store, or embedded).

A selected local account is used as a caller trust source only when the signer fingerprint and algorithm-indexed public-key set match. The persistent trusted-signer store can independently pin multiple signer identities, so verification no longer depends on which account is selected. Users add an account through **Manage Trusted Signers** and confirm the pin explicitly. The Rust bridge extracts all supported signature public keys from the account while it is locked and persists only the signer ID, non-secret label, algorithm IDs, and public-key descriptors. Private keys, phrases, and passphrases are never copied. Imported encrypted account JSON or MJKKEY files can therefore be used as external signer sources without unlocking them.

Trust entries are independent of the local account list: removing an account does not remove its explicit trust entry. Users must separately remove a pin through the trust manager. Embedded keys remain integrity-only unless they exactly match an independently pinned signer descriptor; an envelope can never add its own signer to the trust store.

## Resource and file-safety behavior

- The document is opened and hashed incrementally in 1 MiB chunks, with a 100 GiB ceiling.
- The sidecar is limited to 16 MiB and the envelope to 32 signer records.
- The document must be a regular local file. Final-component symlinks/reparse-point files are rejected.
- The adjacent sidecar must also be a regular local file; symlinks and special files are rejected.
- The source identity, size, and modification state are checked around verification.
- The bridge does not modify the source document or sidecar.
- No more than one historical document revision is currently accepted.

## Result interpretation

| trust_status | Meaning |
| --- | --- |
| identity_pinned | All signer records verified and every signer matched an independent local trust source. |
| partially_trusted | Cryptographic integrity passed, but only some signer identities matched the selected account or persistent trusted-signer store. |
| integrity_only | Cryptographic integrity passed using envelope public keys, but no signer identity was independently pinned. |
| invalid | A document digest, signature, policy, revision, or seal check failed. |

A successful integrity-only result does not establish a person's identity, authority, affiliation, or legal status. The selected local account and persistent trusted-signer store are user-controlled trust inputs, not a certificate authority or external identity provider.

## Current limitations and follow-up

- One adjacent sidecar is discovered automatically; no sidecar picker or swapped-artifact recovery flow is provided.
- Historical multi-revision envelopes are rejected until archived-revision verification is integrated.
- The local trust store is user-controlled and stored on the same machine. It is not a certificate authority, enterprise directory, or externally authenticated identity provider. Protect the operating-system user account; same-user malware or a user with write access can alter local trust data.
- Live progress and in-flight cancellation are not shown by the current serial JSONL request/response transport.
- Headless LibreOffice end-to-end verification with a fixture account and interactive desktop testing remain separate release gates.
- Calc/Impress and embedded-envelope verification are not included.

## Tests

Rust tests cover selected-account and trusted-store identity pinning, trust-store persistence and validation, integrity-only verification with embedded keys, document tampering, missing/malformed sidecars, and sidecar symlink rejection. Python tests cover saved/unchanged Writer state, refusal of unsaved edits, remote/non-Writer inputs, confirmation that verification never saves or mutates the document, and metadata-only trust dialog rendering.

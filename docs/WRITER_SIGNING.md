# LibreOffice Detached Signing and Sealing

## Scope

The adapter recognizes local LibreOffice Writer, Calc, Impress, and Draw documents. Remote/cloud URLs and unsupported modules are excluded. Signing is format-agnostic: the bridge hashes exact file bytes and does not parse the internal ODF/OOXML structure.

The project owner has confirmed installed interactive signing and verification in Writer and Calc. Impress and Draw adapter paths have automated coverage but still need installed interactive validation before they should be described as release-validated. Math and other modules are unsupported. Detached verification is documented separately in [LibreOffice Detached Verification](./WRITER_VERIFICATION.md).

## Save-before-wizard preflight

Before opening the signing wizard, the extension checks whether the active supported document has a local file location. An existing local document proceeds without a redundant save prompt. A new unsaved document displays **Save and continue** / **Cancel**. Only after explicit consent does the extension invoke LibreOffice's native Save As command.

The wizard opens only when LibreOffice reports a resulting local file URL. Cancelling the confirmation or Save As stops signing before the wizard. Remote/cloud destinations are not accepted. Once the wizard opens, pending document edits are stored before the bridge copies and hashes the document bytes.

## Four-stage signing wizard

The native UNO wizard follows **Choose → Configure → Review → Sign**.

1. **Choose** — review the active saved local document, inspect the adjacent envelope when present, choose whether to create a new envelope or continue an existing unsealed envelope with pending expected signers, explicitly load another `.mjksig` sidecar, or seal an eligible completed envelope.
2. **Configure** — choose a signing profile for a new envelope, optionally set expiration, and select zero or more expected Majik Contacts. The profile and signer policy cannot be changed while continuing an existing envelope.
3. **Review** — confirm the issuer account, selected profile and algorithm names, expiration, output location, and signer policy.
4. **Sign** — confirm the operation and review a compact result panel. Technical metadata is collapsed by default and can be expanded.

## Signing profiles

The four built-in profiles are supplied by the Rust bridge's capabilities response and resolve through the installed Majik Signature registry.

| Profile | Selected algorithms |
| --- | --- |
| **Hybrid Standard** (recommended default) | `classic:ed25519` + `pq:ml-dsa-87` |
| **Hybrid Light** | `classic:ed25519` + `pq:ml-dsa-44` |
| **PQ Hybrid Compact** | `pq:ml-dsa-87` + `pq:slh-dsa-sha2-128s` |
| **Maximum Post-Quantum** | `pq:ml-dsa-87` + `pq:slh-dsa-shake-256s` |
| **Custom** | A user-selected set of supported signing algorithms; at least one post-quantum algorithm is required. |

ML-DSA is standardized in NIST FIPS 204. This describes the algorithm standard; it does not mean the LibreOffice extension or its implementation is NIST-certified.

The account-creation wizard always includes core Ed25519 and ML-DSA-87 signing keys. Selecting a preset can provision additional keys required by that profile. Custom account provisioning can add supported post-quantum signing keys. During signing, only the algorithm IDs selected in the signing wizard are forwarded to the bridge for a new envelope. The bridge validates each ID against the Majik Key supported-key catalog and the Majik Signature handler registry. ML-KEM, other key-agreement/encryption algorithms, and Web3 wallet options are not selectable as document-signature algorithms.

The Review and success panels identify the selected/recorded algorithms. The success summary is based on the resulting envelope's algorithms, not the entire key inventory of the account.

See [Signing Profiles](./SIGNATURE_PROFILES.md) for key provisioning, algorithm validation, and profile compatibility details.

## Expected signers

Expected signers are imported Majik Contacts. The picker displays only contacts that contain every public signing key required by the selected profile.

For example:
- Hybrid Standard requires Ed25519 and ML-DSA-87.
- Hybrid Light requires Ed25519 and ML-DSA-44.
- PQ Hybrid Compact requires ML-DSA-87 and SLH-DSA-SHA2-128S.
- Maximum Post-Quantum requires ML-DSA-87 and SLH-DSA-SHAKE-256S.

The contact list supports search by name, fingerprint, and public-key fragment. Name matching uses deterministic standard-library matching; public-key fragment lookup runs inside Rust and returns matching contact IDs only, not key bytes. Available and selected signer lists are kept distinct and are refreshed from the current contact selection.

The issuer is the first signer. Selecting no expected signers creates an **open signing policy**: any compatible Majik Key may append while the envelope remains unsealed. Selecting one or more expected signers creates a restricted allowlist. The issuer's selected algorithms and signer allowlist are committed by the first signature and cannot be modified by later participants.

## First signature and subsequent signers

For a new signature, the extension stores pending edits, validates the local file, creates a non-overwriting byte-for-byte `Signed_` copy, and streams that exact copy into the Majik Signature V2 detached signing API. The matching sidecar is named `<signed-output-filename>.mjksig` and is created beside the copy. The original source document is not overwritten.

For a subsequent signer, open the exact document bytes originally signed and choose **Load Existing .mjksig…** to select the issuer's sidecar, then enable **Continue existing .mjksig envelope**. The sidecar may be stored in a different folder from the document. The selected local Majik Key must match one outstanding expected signer in the envelope.

The bridge hashes the current document and checks it against the issuer's signed content, checks the signer authorization and file identity/state, and atomically replaces only the selected `.mjksig` sidecar. It does not create a nested `Signed_Signed_` document copy. It preserves the original algorithm set and expected-signer allowlist.

A signer who is not on the allowlist, has already signed, or has a public-key set that differs from the expected contact is rejected. Appending to a sealed envelope is rejected.

## Expiration

Expiration is optional. The wizard offers 24 hours; 3, 7, 14, 30, or 90 days; 6 months; 1, 3, or 5 years; and a custom local date/time.

The custom date uses the native date control and an editable 12-hour time input. Hours are clamped to 1–12 and minutes to 00–59. The minute dropdown offers five-minute intervals, while manual entry accepts other valid minute values. The selected local date/time is normalized and converted to UTC ISO 8601 before being sent to the bridge. The expiry must be in the future.

The expiry is associated with the individual signer record. A subsequent signer may set their own expiration as they append.

## Sealing

Sealing is a separate post-signing action. An envelope can be sealed only when:

- It is not already sealed.
- Every expected signer has signed.
- The active local account is the envelope's original issuer.

The original issuer can seal immediately from the signing result when no expected signers remain, or return later and choose **Seal Completed Envelope** after the expected signers have completed. The bridge verifies issuer identity and pending-signer state before invoking the V2 envelope seal operation.

Sealing creates a separate `Sealed_<original-sidecar-name>` sidecar using no-clobber semantics. The completed but unsealed original `.mjksig` is preserved; an existing sealed output is never overwritten.

## Result presentation and timestamps

Signing and sealing use compact result panels. The default view emphasizes the outcome, signer identity, algorithms, signature count, expiration, seal state, and relevant document information. **Show technical details** expands the envelope/verification metadata; **Hide technical details** collapses it.

The review and result panels display relative timestamps with an absolute localized date/time in hover help. The timestamp source remains `local_system_clock`. No Majikah TSA or RFC 3161 attestation is implemented.

## Rust and file-safety behavior

- Signing, sidecar append, envelope inspection, and sealing are performed in Rust. Python/UNO handles document state, local file URL checks, and UI.
- The bridge requires the selected account to be unlocked and to contain all private signing keys selected for the new signature.
- New signing and sequential append use bounded-memory V2 reader operations with 1 MiB hashing chunks and a 100 GiB per-document ceiling.
- Sidecars are bounded to 16 MiB. Paths must be absolute local regular files; symlinks/reparse points and files that change identity, size, or modification state during processing are rejected.
- New sidecars use atomic no-clobber writes. Existing envelope updates occur only through the explicit continue-signing action and are committed atomically after source and sidecar rechecks.
- Sealing is non-destructive and never replaces the original unsealed sidecar.
- Live in-operation progress and in-flight cancellation are not currently provided.

## Validation

Rust tests cover detached signing, expected-signer allowlists, bounded-memory append, unauthorized-signer rejection, pending-signer seal rejection, and issuer-only sealing. Python tests cover document state, signing request fields, expiry handling, profile forwarding, expected-signer filtering, and sidecar validation.

Automated source tests do not replace installed GUI validation. Writer and Calc have owner-confirmed interactive sign/verify evidence; Impress and Draw remain installed validation gates.

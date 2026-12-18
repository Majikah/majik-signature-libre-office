# LibreOffice Detached Signing and Sealing

## Scope

The adapter recognizes local LibreOffice Writer, Calc, Impress, and Draw documents. Remote/cloud URLs and unsupported LibreOffice modules are not included. A new unsaved document may be signed after the user explicitly confirms and completes LibreOffice's native Save As flow. The bridge signs exact saved file bytes and does not parse the document's internal office format. The project owner has confirmed installed signing/verification for Writer and Calc; Impress and Draw still need interactive validation. Detached verification is documented separately in [LibreOffice Detached Verification](./WRITER_VERIFICATION.md).

## Save-before-wizard preflight

Before Step 1 appears, the extension checks whether the active supported document already has a local file location. An existing local document proceeds without an extra prompt. A new unsaved document first displays **Save and continue** / **Cancel**. Only after explicit consent does the extension invoke LibreOffice's native Save As command. The signing wizard opens only after LibreOffice reports that the document has a local file URL. Cancelling the confirmation or Save As stops the signing action before Step 1; remote/cloud destinations are not accepted.

Once the wizard has opened, the existing signing adapter stores pending edits before copying and hashing the document bytes for a new detached signature. The source document remains unchanged by the detached signature output.
## Four-stage signing wizard

The native UNO wizard follows the desktop sequence:

1. **Choose** — review the active saved local document and choose either a new detached envelope or to continue an existing .mjksig envelope, either adjacent to the document or explicitly loaded from another folder. Continuing is offered only while an unsealed envelope has pending expected signers.
2. **Configure** — optionally set expiration using desktop-style quick presets (24 hours, 3, 7, 14, 30, or 90 days; 6 months; 1, 3, or 5 years), or enter a custom local date/time. The selected local date/time is converted to UTC ISO 8601 before signing. Select zero or more saved Majik Contacts as additional expected signers when creating a new envelope.
3. **Review** — confirm the selected Majik Key issuer, Ed25519 + ML-DSA-87 profile, expiration, output path, and expected signer policy.
4. **Sign** — create the detached signature, then review a compact signing result. Technical envelope metadata is hidden by default and can be expanded.

The expected-signer picker only offers contacts that contain both public keys required by the default hybrid profile: classic:ed25519 and pq:ml-dsa-87. The issuer remains the first signer and expected contacts are added as the envelope allowlist. The allowlist is immutable after the issuer signs.

## First signature and subsequent signers

For a new signature, the extension stores pending document edits, validates the local file, creates a non-overwriting byte-for-byte Signed_ copy, and streams that exact copy into the Majik Signature V2 detached signing API. A sidecar named <signed-output-filename>.mjksig is created next to the copy. The original document is not modified.

For a subsequent signer, open the exact document file originally signed in LibreOffice and choose **Load Existing .mjksig…** to select the issuer's sidecar, then enable **Continue existing .mjksig envelope** in the wizard. The sidecar may be stored in a separate folder. The current local Majik Key must match one outstanding expected signer in the envelope. The bridge uses bounded-memory reader hashing to append that signature to the existing V2 envelope, verifies that the document bytes still match the issuer's signed content, checks file identity/state, and atomically replaces only the selected .mjksig sidecar, wherever it is stored. The document is not copied to a nested Signed_Signed_ output, and the issuer's allowlist cannot be changed.

A signer who is not on the allowlist, has already signed, or has a public-key set that differs from the expected contact is rejected. Appending to a sealed envelope is rejected.

## Custom time input and timestamp display

The custom local date uses the native date field and a 12-hour time input. Hours are bounded to 1–12 and clamp to those limits; minutes are bounded to 00–59 and clamp to those limits. The minute dropdown lists five-minute steps (00, 05, 10, …, 55), while manual typing allows other valid minute values such as 17. The local date/time is normalized and converted to UTC before it is sent to the bridge.

The review page and signing/sealing result panels show relative timestamps with the full local date/time in hover help. The source remains `local_system_clock`; there is no Majikah TSA or RFC 3161 attestation in this integration.

## Expiration presets

Preset IDs map to the following local-time choices:

| Preset | Duration |
| --- | --- |
| 24h | 24 elapsed hours |
| 3d / 7d / 14d / 30d / 90d | Calendar days |
| 6mo | Six calendar months |
| 1y / 3y / 5y | Calendar years |
| Custom | User-entered local date and time |

The expiry is checked to be in the future, converted to UTC ISO 8601, and bound to the individual signer record. Each subsequent signer may set their own expiration.

## Sealing

Sealing is a separate post-signing action. An envelope can be sealed only when:

- The envelope is not already sealed.
- Every expected signer has signed.
- The active local account is the envelope's original issuer.

The issuer can seal immediately from the successful signing result when no expected contacts remain, or return later and choose **Seal Completed Envelope** from the wizard after the expected signers have completed. The bridge verifies the issuer identity and pending-signer state before calling the V2 envelope seal API.

Sealing writes a new Sealed_<original-sidecar-name> sidecar using no-clobber semantics. The completed but unsealed original .mjksig is preserved; an existing sealed output is never overwritten.

## Result presentation

Signing and verification use compact result cards. The default view emphasizes the outcome, signer identity, signature count, expiration, seal status, and relevant document information. A **Show technical details** control expands the underlying V2 envelope or verification summary; **Hide technical details** collapses it again.

## Rust and file-safety behavior

- Signing, signature append, envelope inspection, and sealing happen in Rust. Python/UNO handles LibreOffice document state, local URL validation, and UI.
- Signing requires an explicitly selected, unlocked account with both Ed25519 and ML-DSA-87 private keys.
- New signing and subsequent signer append use bounded-memory V2 reader operations with 1 MiB hashing chunks and a 100 GiB per-document ceiling.
- Sidecars are bounded to 16 MiB. The bridge rejects non-absolute paths, missing/non-regular files, final-component symlinks/reparse points, and files that change identity, size, or modification state during processing.
- New sidecars use atomic no-clobber writes. Existing envelope updates are only performed through the explicit continue-signing action and are committed atomically after the document and sidecar have been rechecked.
- Sealing is non-destructive and never replaces the original unsealed sidecar.

## Tests

The bridge tests cover initial detached signing, expected-signer allowlist creation, bounded-memory append of an expected signer, refusal to seal while signers are pending, and issuer-only sealing into a separate sealed sidecar. Python tests cover saved local document state, local file validation, expected-signer/expiry request parameters, append-sidecar validation, expiration presets, and contact eligibility. Automated Python/Rust tests are not a substitute for installed GUI validation. Writer and Calc have owner-confirmed installed sign/verify evidence; Impress and Draw remain interactive release gates.


## Signing wizard controls

The native LibreOffice signing wizard offers every quick expiration preset in one native dropdown, plus a custom local date/time picker. The selected preset is visibly retained when navigating the wizard. The local value is validated as a future timestamp and converted to UTC RFC 3339 milliseconds before it is forwarded to the bridge.

Expected signers are selected using separate Available Contacts and Expected Signers lists. Search accepts contact names, fingerprints, and public-key fragments. Name search uses deterministic standard-library fuzzy matching after exact, prefix, and substring matches. Fingerprints are matched as identifiers rather than fuzzy text. Public-key fragments are searched inside the Rust contact store; the bridge returns matching contact IDs only and never returns the key bytes to Python. Repeated public-key queries during a list refresh reuse the cached contact-ID result.

The contact set is normalized before display: duplicate stable contact IDs and duplicate signer fingerprints are collapsed. Every list refresh replaces the native list-box contents using the UNO list model's clear-items operation before inserting the current rows; it never appends search results onto stale rows. Selected contacts are excluded from Available Contacts. The user can add or remove individual signers, double-click a row for the same action, or use **Clear Expected Signers** to reset the selected allowlist. An existing .mjksig can be explicitly loaded from another folder; the bridge then checks signer authorization and the exact current document bytes.

With no expected signers selected, the V2 envelope uses open signing: any compatible Majik Key may append a signature while the envelope remains unsealed. When expected signers are selected, the issuer's allowlist restricts who may append signatures. The signer policy is committed by the first signature and cannot be changed by later participants.

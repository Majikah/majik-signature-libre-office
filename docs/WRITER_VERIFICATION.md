# LibreOffice Detached Verification

## Scope

The verifier supports detached .mjksig sidecars for saved local Writer, Calc, Impress, and Draw documents with one or more V2 revisions. It separates verification of the latest saved file, verification of historical signature commitments, and verification of the actual historical file bytes.

There is no built-in revision archive in the sidecar. The envelope carries hash-linked revision metadata and signature commitments, not copies of previous LibreOffice documents. Historical files must be retained by the document owner and selected when archive-assisted verification is requested. No custom ZIP archive format is introduced by this integration.

Math and other unsupported modules and embedded-envelope verification are not included.

## User workflow

1. Open the Writer, Calc, Impress, or Draw document and save it. It must have no unsaved changes.
2. Open the Majik Signature dashboard and choose Verify.
3. The extension opens a dedicated verification panel. Choose one source: **TOFU** (embedded envelope keys only), **My Majik Key account** (one selected local account), or **Trusted signer contact** (one selected Majik Contact).
4. TOFU is immediately ready. Account mode defaults to the currently selected account; when no account is available, use **Manage Keys** to create or import one. Contact mode requires an explicit contact selection; an empty list provides **Add / Import Contact** to import a Majik Contact JSON record or card.
5. The extension checks the adjacent sidecar. For report.odt, this is report.odt.mjksig. If it is missing or malformed, LibreOffice asks whether to locate another sidecar. If the adjacent sidecar has a structurally sound envelope but its signature does not match this document, the user may also explicitly request an alternate-sidecar check.
6. Rust validates the file paths and envelope, verifies the latest saved document bytes using bounded streaming reads, and checks the policy, revision, version-chain, and optional seal integrity.
7. For an envelope with historical revisions, the bridge also verifies each older signature as a signed commitment. The UI reports that these earlier files are not yet content-verified.
8. The extension offers a multi-select file picker for retained historical document versions. Selecting files starts a separate archive-assisted streaming verification. Cancelling or selecting no files preserves the commitment-only result.
9. The default verification result card shows the verdict, signer validity, identity trust, expiration, byte count, and seal state. Use **Show technical details** to inspect the full envelope and verification structures; the details are collapsed by default.

An alternate sidecar is used only for the current verification request; it is not copied, moved, renamed, or set as a persistent default. The bridge validates the selected absolute path as a regular local file separate from the document, rejects symbolic links/reparse points and special files, and rechecks file identity and modification state after reading. A selected file is not accepted simply because the user chose it: its signatures still have to verify against the exact saved document bytes.

Filenames and selection order are not trusted as proof that a file is a revision. Rust hashes each supplied regular file and matches its algorithm-tagged digest to the signed revision chain. Only a matching digest can upgrade a historical revision to content-verified.

The verification workflow never calls store() or saves the active document. Unsaved changes are rejected so the bytes LibreOffice displays cannot be confused with the bytes being verified. Read-only documents may be verified.

## Supported modules and timestamp provenance

The Python adapter recognizes Writer, Calc, Impress, and Draw services. The bridge hashes exact saved file bytes; it does not parse the office format. Writer and Calc have project-owner-confirmed interactive sign/verify evidence. Impress and Draw have adapter-level tests but still need interactive validation in LibreOffice.

The bridge reports signature timestamps with `timestamp_source=local_system_clock`. These are not TSA/RFC 3161 attestations. The UI can display a relative label and an absolute local date/time tooltip, but that presentation does not establish timestamp trust.

## Verification levels

**Latest document verification** checks the exact saved current document bytes against the signatures associated with the latest revision.

**Historical commitment verification** verifies the cryptographic signature over each prior revision's signed digest and checks the record's position against the envelope's hash-linked version chain. This proves the signer committed to that digest; it does not prove that a particular historical file has those bytes.

**Archive-assisted historical verification** streams user-selected retained files through the SDK's registered hash algorithms, matches the resulting digest to the revision chain, and verifies the associated signature records against that digest. Files that do not match are reported as unmatched. Missing historical files remain commitment-only.

The archive-assisted path does not load entire historical documents into memory and does not use SDK helpers that require an in-memory byte slice copy.

## Integrity and identity trust are separate

The result includes:

- integrity_valid: latest-document signature checks and applicable envelope policy, revision, version-chain, and seal integrity checks passed. Historical coverage is reported separately.
- identity_trusted: every signer record matched the single selected account/contact identity. It is false in TOFU mode.
- trust_status: identity_pinned, partially_trusted, integrity_only, or invalid.
- signatures: per-signer validity, algorithms, key source, revision version, and whether verification was commitment-only, current-content, or archive-assisted.
- history_verification_status: not_applicable, commitment_only, partially_archive_verified, or archive_verified.
- history_verification_complete: true only when every prior revision has matching supplied bytes and its associated signature records verify.
- historical_revisions: per-revision metadata, verification status, signature coverage, and content-verification state.
- archive_files: whether each selected file matched one or more revision content hashes.

The three modes are intentionally distinct. TOFU checks signatures using only public keys embedded in the envelope and does not authenticate who controls those keys. Account mode checks signer records against exactly one selected local Majik Key account. Contact mode checks signer records against exactly one selected Majik Contact. No other stored identity is applied implicitly. A contact must be imported from a Majik Contact JSON record or contact card; the bridge does not clone a local account into a contact. It rejects an imported contact if its fingerprint or any supported signing public key matches a local account. Contact cards are validated and normalized by the majik-contact Rust crate and persisted as local JSON. Private keys, phrases, and passphrases are never copied into contact storage.

An integrity_only result does not establish a person's identity, authority, affiliation, or legal status. Account and contact choices are user-controlled trust inputs, not a certificate authority or external identity provider.

## Resource and file-safety behavior

- The active document is streamed in 1 MiB chunks with a 100 GiB ceiling.
- Each historical file is streamed in 1 MiB chunks with a 100 GiB per-file ceiling.
- Historical archive inputs are limited to 127 files and 100 GiB aggregate.
- The adjacent sidecar is limited to 16 MiB and signer processing to 32 records.
- Source, sidecar, and selected historical files must be regular local files. Final-component symlinks/reparse points are rejected.
- Archive file paths must be unique and cannot refer to the current document or its adjacent sidecar.
- The identity, size, and modification state of each file are checked around verification.
- The bridge does not modify the source document, historical files, or sidecar.
- Historical files are hashed using only the algorithms declared by the revision chain; filenames and user-supplied ordering are not used as integrity evidence.

## Result interpretation

| History status | Meaning |
| --- | --- |
| not_applicable | The envelope has no historical revisions. |
| commitment_only | Historical signature commitments passed, but prior file bytes were not supplied or did not match. |
| partially_archive_verified | Some, but not all, prior revisions were matched and verified from retained files. |
| archive_verified | Every prior revision was matched to supplied bytes and its signature records verified. |

A failed current-document, signature, policy, revision-chain, or seal check produces an invalid integrity result. An unmatched historical file is reported separately and does not become accepted revision content.

## Current limitations and follow-up

- An alternate sidecar can be selected for an individual recovery attempt. The extension does not repair, copy, move, or persist a replacement sidecar path.
- The user must retain historical file copies outside the sidecar and select them for archive-assisted verification. No previous file data is reconstructed from the envelope.
- Live progress and in-flight cancellation are not shown by the current serial JSONL request/response transport.
- The project owner confirms installed Writer and Calc signing/verification. Headless LibreOffice end-to-end verification is not currently part of CI; Impress and Draw still need interactive installed-build verification.
- Math and other unsupported modules and embedded-envelope verification are not included.
- Local Majik Contact JSON is user-controlled and stored on the same machine. It is not a certificate authority, enterprise directory, or externally authenticated identity provider.

## Tests

Rust tests cover single-revision detached verification, explicit moved/renamed sidecar verification, document/sidecar alias rejection, selected-sidecar symlink rejection, historical commitment-only verification, archive matching, unmatched/tampered historical files, latest-document tampering, explicit account/contact identity sources, Majik Contact JSON persistence and card round-tripping, duplicate and self-contact rejection by fingerprint and public-key equality, malformed/missing sidecars, and symlink rejection. Python tests cover saved/unchanged local document state, missing/mismatched-sidecar recovery prompts, alternate-sidecar path selection, cancellation, multi-select historical file selection, duplicate/current-file rejection, remote/unsupported-module inputs, and confirmation that verification never saves or mutates the document.
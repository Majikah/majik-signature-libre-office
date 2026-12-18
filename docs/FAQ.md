# Frequently Asked Questions

## What is Majik Signature for LibreOffice?

It is a third-party LibreOffice extension that integrates the Majik Key and Majik Signature Rust SDKs into LibreOffice. It creates detached signature evidence for saved local documents, supports multi-signer envelopes, and provides verification and sealing workflows.

It is not a built-in LibreOffice feature and is not endorsed by The Document Foundation.

## Where do I find the commands?

Open:

**File → Digital Signatures → Majik Signature**

The submenu contains Sign, Verify, Seal, Open Majik Signature, Manage Keys, and About. A separate Majik Signature menu also provides Home, key management, and About shortcuts in the modules where that menu is registered.

## Does it change my original document?

The initial detached-signing workflow creates a separate Signed_ copy and a .mjksig sidecar beside that copy. The original source document is not modified by detached signing.

Verification is read-only and does not save the active document. Sequential signing updates the selected .mjksig sidecar and does not create another nested Signed_ document copy.

## What is a .mjksig file?

It is a detached Majik Signature envelope containing signature records and related policy, signer, revision, and optional seal evidence. It is separate from the document file.

Keep the sidecar associated with the exact document bytes it verifies. For example, the sidecar for Signed_report.odt is Signed_report.odt.mjksig.

## Which LibreOffice modules are supported?

The document adapter recognizes Writer, Calc, Impress, and Draw. The repository's recorded installed interactive sign/verify validation confirms Writer and Calc. Impress and Draw adapter paths are implemented but require release-specific interactive testing before being described as fully validated.

Math and other unsupported modules are not included.

## Which operating systems are supported?

The package tooling recognizes Linux x86-64, Windows x86-64, and macOS arm64 targets. A working installable package must contain the native bridge for the same operating system and architecture.

The repository currently maintains a Windows x86-64 local build script. A package-builder target being recognized does not mean a matching release installer has been built and interactively tested. Use only an OXT specifically supplied for your platform.

## Can I sign an unsaved document?

Yes, after explicitly confirming the save-before-sign prompt and completing LibreOffice's native Save As flow to a local file. The signing wizard opens only after a local file location is available.

Remote/cloud URLs are not accepted.

## Why does verification ask me to save the document?

Verification checks exact saved file bytes. It rejects unsaved changes because the in-memory document shown by LibreOffice may not match the bytes stored on disk.

Save the document, then run Verify again.

## Does the extension upload my documents?

No. The local Rust bridge processes the selected local document and sidecar on the computer. The bridge is not a network service, and document contents are not uploaded to Majikah by this signing/verification integration.

## What cryptographic algorithms are used?

Hybrid Standard is the recommended default and combines Ed25519 with ML-DSA-87. The signing wizard also offers Hybrid Light (Ed25519 + ML-DSA-44), PQ Hybrid Compact (ML-DSA-87 + SLH-DSA-SHA2-128S), Maximum Post-Quantum (ML-DSA-87 + SLH-DSA-SHAKE-256S), and a Custom set of supported algorithms that must include at least one post-quantum algorithm. ML-DSA is standardized in NIST FIPS 204; this does not mean the extension is NIST-certified. See [Signing Profiles](./SIGNATURE_PROFILES.md).

The integration uses the existing Majik Signature cryptographic SDK; it is not a new cryptographic implementation.

## Does a successful verification prove who signed the document?

Not automatically. Signature integrity and real-world identity are separate questions.

- TOFU checks using public keys embedded in the envelope. It does not independently prove who controls those keys.
- Account mode checks against one local Majik Key account selected by the user.
- Contact mode checks against one trusted Majik Contact selected by the user.

A passing integrity result in TOFU mode is not an identity credential.

## What is the difference between a Majik Key and a Majik Contact?

A Majik Key is a local account with private signing material and is used to sign.

A Majik Contact is a public verification identity imported from a contact record/card. It is used to recognize or select an expected/trusted signer. Contacts contain no private signing keys and, like local account records, are stored inside the SQLCipher-encrypted application database.

## Which Majik Key import formats are supported?

Current support:

- 12- or 24-word BIP-39 recovery phrase.
- Mnemonic recovery JSON.
- JSON-only backup ZIP archives.
- Encrypted account JSON.
- Portable .mjkkey account containers.

Majik Key PNG recovery files are not supported yet. ZIP archives containing PNG are rejected. Do not confuse Majik Key recovery PNG files with Majik Contact PNG cards.

## Can I import a Majik Contact PNG card?

Yes. The trusted-contact manager accepts Majik Contact JSON records and MajikBytes PNG contact cards. These contact cards are validated and stored as public-only records in the SQLCipher database.

## How do I export my keys and contacts?

Open **Manage Keys** and choose **Export Data**. You can export all data (keys and contacts), keys only, or contacts only as a ZIP archive. You can also export the selected key as a standalone locked `.mjkkey` file. The trusted-contact manager can export one selected contact as JSON.

Each exported MJKKEY retains its existing account passphrase protection. Bulk ZIP archives are not password-encrypted; they also contain contact names, fingerprints, and public-key records, so protect the archive accordingly. Exporting keys locks those accounts in the current LibreOffice session. Contacts-only export does not change account lock state.

## Why does the account manager ask for a passphrase?

A newly created or restored local vault uses the new passphrase you set during onboarding. An imported encrypted account JSON or .mjkkey file preserves the existing encrypted account and must be unlocked using its existing passphrase.

The recovery phrase and vault passphrase serve different purposes. A new vault passphrase does not change the identity derived from a recovery phrase.

## What if my Majik Key is unlocked but cannot sign?

The selected profile determines which private signing keys the account must contain. Hybrid Standard needs Ed25519 and ML-DSA-87; other presets and Custom may require additional post-quantum keys. An older or incomplete account may lack one or more required keys. Review account readiness or import/recover a compatible account. The extension does not silently downgrade the selected profile.

## How does multi-signer signing work?

The issuer creates a new envelope and optionally selects expected signers from saved Majik Contacts. The issuer signs first. Each expected signer then opens the exact same document and appends their signature to the same .mjksig sidecar.

When the issuer selects expected contacts, a signer must be listed, must not have already signed, and must use the expected hybrid signing keys. The expected-signer policy cannot be changed after the issuer signs. If no expected contacts are selected, the envelope uses open signing: any compatible Majik Key may sign while it remains unsealed.

## Who can seal an envelope?

Only the original issuer can seal it, and every expected signer must have signed. Sealing creates a separate Sealed_ sidecar rather than overwriting the original unsealed sidecar.

## What happens if a signer changes the document?

The bridge checks that the document bytes still match the issuer's original signed content before appending a signature. A changed document will not be accepted as the same envelope content. Start a new signing workflow for the changed document.

## Does the sidecar contain previous versions of the document?

No. It contains revision metadata and signed commitments, not copies of historical documents. Retain prior versions separately if you may need archive-assisted history verification.

## What does “commitment only” mean in a history result?

It means the older signature commitments were verified, but the actual historical file bytes were not supplied or could not be matched. To verify the historical content itself, select the retained prior document file(s) when the archive-assisted verification prompt appears.

## Can I choose a sidecar stored in another folder?

Yes. The signing continuation and verification workflows can explicitly load another .mjksig file. The alternate sidecar is used only for that operation; it is not automatically moved, copied, or made the permanent default.

## Are signature timestamps independently trusted?

No. Current signature and sealing timestamps are generated from the local system clock. They are not TSA or RFC 3161 timestamp attestations.

## Is this a legal notarization service?

No. The extension provides cryptographic signing, sealing, and verification evidence. It does not provide legal advice, determine legal validity, establish identity through a certificate authority, or perform notarization.

## Does removing the extension delete my keys?

Removing the OXT removes the LibreOffice integration, but it does not automatically delete the SQLCipher database in the operating-system-specific user-local application-data directory. This is not forensic erasure. Before moving to another computer or making major changes, export a backup from **Manage Keys → Export Data** and keep it somewhere safe. The local database key is derived from the machine identifier, so the database may not open on another machine or after that identifier changes.

## Where can I report a problem?

Use the project's issue tracker or the support channel published with the release. Include the extension version, LibreOffice version, operating system, and a description of the steps that led to the problem.

Never include recovery phrases, passphrases, private keys, confidential document contents, or unredacted signature material in a public issue.

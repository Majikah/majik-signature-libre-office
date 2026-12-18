# How to Use Majik Signature for LibreOffice

This guide covers the complete user workflow: managing Majik Keys, importing trusted signer contacts, signing a document, collecting additional signatures, sealing an envelope, and verifying the result.

## 1. Open Majik Signature

Open a supported document and choose:

**File → Digital Signatures → Majik Signature**

The main actions are:

- **Sign** — start a new detached signature or continue an eligible multi-signer envelope.
- **Verify** — verify a document and its signature evidence.
- **Seal** — seal a completed envelope as its original issuer.
- **Open Majik Signature** — open the Home panel.
- **Manage Keys** — create, import, select, unlock, lock, export an individual key or a data backup, rename, or remove a local Majik Key account.
- **About** — view extension information.

The separate Majik Signature menu can also provide Home, key management, and About shortcuts in the LibreOffice modules where that menu is registered.

## 2. Set up a Majik Key

A Majik Key account supplies the private signing keys used by the extension. You need an unlocked account containing every signing key required by the profile selected for the new envelope. Hybrid Standard is the default; other presets and Custom may require additional keys.

### Create a new account

1. Open **Manage Keys** and choose **Create new Majik Key**.
2. In **Account Setup**, enter an account label, set and confirm a new vault passphrase, and choose 12 or 24 recovery words and the mnemonic language.
3. In **Signing Keys**, choose Hybrid Standard, Hybrid Light, PQ Hybrid Compact, Maximum Post-Quantum, or Custom. Ed25519 and ML-DSA-87 are always included; the selected setup can add profile-specific signing keys.
4. In **Recovery Phrase**, reveal the generated phrase privately and save it somewhere secure and offline.
5. Confirm that the recovery phrase has been saved, then continue.
6. In **Confirm**, enter the requested recovery words.
7. Complete account creation. The new account is saved locally and selected for the current LibreOffice session.

Never send the recovery phrase or passphrase to another person. Do not store them in the document or in the signature sidecar.

### Import an existing account or recovery material

Open **Manage Keys** and choose the import action. Select the appropriate local file or enter the recovery phrase when the dialog offers manual entry.

The current supported Majik Key inputs are:

| Input | What it does | Passphrase |
| --- | --- | --- |
| 12- or 24-word recovery phrase | Creates a new encrypted local account for the recovered identity. | Choose a new local vault passphrase. |
| Mnemonic recovery JSON | Uses the recovery phrase in the backup to create a fresh encrypted local account. | Choose a new local vault passphrase. |
| JSON-only backup ZIP | Imports supported JSON recovery data from the archive. ZIP archives containing PNG are rejected. | Choose a new local vault passphrase. |
| Encrypted account JSON | Preserves the existing encrypted account. | Use the existing account passphrase to unlock. |
| Portable .mjkkey account file | Preserves the existing encrypted account. | Use the existing account passphrase to unlock. |
| Majik Key PNG backup | Not supported by the current Rust bridge. | Not applicable. |

A mnemonic recovery JSON file and an encrypted account JSON file are different formats even though both use a .json suffix. The extension validates the file contents rather than relying only on the filename.

**Important:** Majik Key PNG recovery is not implemented yet. This is different from Majik Contact PNG cards, which are supported in the trusted-contact workflow below.

### Select, unlock, and lock an account

- Select the account you intend to use from the account list. The active selection is for the current LibreOffice session.
- Selecting an account does not automatically unlock it.
- When signing requires a locked account, enter that account's existing passphrase in the unlock prompt.
- Lock the account when you have finished using its private signing keys.
- If an account is unlocked but cannot sign with the selected profile, it may be missing one or more required private keys. Review the account readiness information or import/recover an account that contains the required keys.
- The extension does not silently downgrade or substitute another profile when a required key is missing.

The account wizard always includes the core `classic:ed25519` and `pq:ml-dsa-87` keys. Other profiles can require additional signing keys; see [Signing Profiles](./SIGNATURE_PROFILES.md) for the complete algorithm sets.

### Account backup and recovery

Keep your recovery phrase and encrypted account export separate from the computer and from the documents you sign. The SQLCipher database is machine-bound; use the portable export options when you need a copy for another device. The encrypted .mjkkey or encrypted account JSON preserves an encrypted account; it is not a replacement for the original recovery phrase in every recovery scenario.

Use the account manager's export actions:

1. Choose **Export Key** to save the selected account as a standalone `.mjkkey` binary file.
2. Choose **Export Data** to create a ZIP containing **All data**, **Keys only**, or **Contacts only**.
3. The ZIP contains individual MJKKEY files, normalized contact JSON files, and a `manifest.json`. Extract the ZIP to access and import the individual records.

Every exported MJKKEY keeps its existing account passphrase protection. Exporting keys locks those accounts in the current LibreOffice session; unlock them again with their existing passphrases when needed. Contacts-only export does not change key lock state.

The ZIP itself is not password-encrypted. It contains public contact information such as contact labels, fingerprints, and public verification keys, so store it securely. The export does not include a plaintext recovery phrase or the full desktop recovery ZIP/PNG format. Keep the original recovery phrase separately.

## 3. Add trusted signer contacts

A **Majik Contact** is a public verification identity. It is not another local Majik Key account and does not contain the contact's private signing keys.

You can import a contact when Verify requests one, using **Add / import contact**. From the expected-signer section of the signing wizard, choose **Manage contacts** when no contact is selected to open the trusted-contact manager.

The contact manager supports:

- Importing a Majik Contact JSON record.
- Importing a Majik Contact PNG card in the MajikBytes contact-card format.
- Searching saved contacts by label, fingerprint, or public-key identifier.
- Exporting one selected contact as JSON.
- Including all contacts in the Manager panel's **Export Data** ZIP.
- Removing a saved contact.

Contacts are validated and stored as public-only records in the same SQLCipher-encrypted database as local accounts. You can export one selected contact as JSON from the trusted-contact manager, or include all contacts in **Manage Keys → Export Data**. The extension rejects a contact that matches one of your local Majik Key accounts. This prevents a local account from being copied into the trusted-contact list as if it were an independent signer.

An expected-signer contact must contain a public key for every algorithm in the selected signing profile. A contact that supports Hybrid Standard may not support Hybrid Light, PQ Hybrid Compact, or Maximum Post-Quantum. The wizard filters the available contacts against the current profile.

## 4. Sign a document

### Before you begin

1. Open the document in LibreOffice.
2. Save it to a local file.
3. Review the document content and ensure that the saved version is the one you intend to sign.
4. Make sure a suitable Majik Key account is selected.

The extension signs the exact saved file bytes. It does not interpret the document's paragraphs, cells, slides, or drawing objects.

If the document has never been saved, the extension asks you to confirm **Save and continue** and then opens LibreOffice's native Save As flow. The signing wizard opens only after the document has a local file location. Cancelling either prompt stops signing.

Remote/cloud URLs are not supported as signing sources.

### The four-stage signing wizard

The wizard follows **Choose → Configure → Review → Sign**.

#### Stage 1 — Choose

Review the active local document and select the signing path.

For a new signature, create a new detached signature envelope.

To continue a multi-signer envelope, load the existing .mjksig sidecar and select **Continue existing .mjksig envelope** when that option is available. Continuation is available only for an unsealed envelope with expected signers still pending.

The sidecar may be located in a different folder from the document. Use the explicit load/browse action to select the exact sidecar you were given.

#### Stage 2 — Configure

For a new envelope, configure any optional expiry and expected signers.

**Expiration**

You can turn expiration off, choose a preset, or enter a custom local date and time. Presets include:

- 24 hours
- 3, 7, 14, 30, or 90 days
- 6 months
- 1, 3, or 5 years
- Custom date and time

The custom time control uses a 12-hour clock with AM/PM. Minutes can be selected in five-minute steps or entered manually. The selected local date and time is converted to UTC for the signature record.

**Expected signers**

Choose one or more saved Majik Contacts to define who is expected to sign after the issuer. Only contacts that contain every public key required by the selected profile are eligible. Use Custom only when the intended signers have compatible public keys for the selected algorithm set.

The issuer signs first. The expected-signer list becomes part of the signed envelope policy and cannot be changed after the issuer's signature has been created. Check the list carefully before continuing. If you select no expected signers, the envelope uses an **open signing policy**: any compatible Majik Key may sign while the envelope remains unsealed.

When continuing an existing envelope, the original expected-signer policy is retained. You cannot add or remove expected signers during sequential signing.

#### Stage 3 — Review

Review the signing details before committing:

- The selected Majik Key issuer.
- The selected signing profile and its human-readable algorithm names.
- The optional expiry.
- The output location.
- The expected-signer policy.

Return to Configure if any setting needs to be changed.

#### Stage 4 — Sign

Confirm the signing action. The bridge checks the account's signing readiness, validates the local file, and creates the detached signature evidence.

For a new envelope, the extension creates a non-overwriting byte-for-byte copy with a Signed_ filename prefix. It writes the .mjksig sidecar beside that copy. The original source document is not modified by detached signing.

For example:

    report.odt
    Signed_report.odt
    Signed_report.odt.mjksig

The result panel summarizes the signature, signer state, expiry, output, and timestamp. Choose **Show technical details** to expand the detailed envelope/verification data. Choose **Open Signature Folder** to open the output location when that action is available.

If a Signed_ output already exists, follow the explicit choice shown by the extension. Do not assume an existing document or sidecar will be silently overwritten.

## 5. Collect signatures from expected signers

The issuer must provide the expected signer with:

- The exact document copy that was signed.
- The corresponding .mjksig sidecar.

The expected signer should:

1. Open the exact signed document in LibreOffice.
2. Select the same Majik Key account that corresponds to their expected Majik Contact.
3. Choose **Sign**.
4. In the Choose stage, use **Load Existing .mjksig…** to select the issuer's sidecar.
5. Enable **Continue existing .mjksig envelope**.
6. Review the envelope and proceed through the wizard.
7. Unlock the expected signer's Majik Key when prompted.
8. Sign and return the updated sidecar to the document owner.

The signer must be listed as an outstanding expected signer. The public keys must match the expected contact, and that signer must not already have signed. An unlisted account, a signer that has already signed, or a key set that does not match the expected contact is rejected.

The bridge checks that the document still has the exact bytes committed by the issuer before appending a signature. It updates only the selected .mjksig sidecar; it does not create a nested Signed_Signed_ document copy.

Keep the document and the latest sidecar together when passing the envelope to the next signer. If the sidecar is stored elsewhere, communicate its location clearly.

## 6. Seal a completed envelope

Sealing is performed by the **original issuer**, using the same Majik Key account that created the envelope.

1. Ensure every expected signer has signed.
2. Open the document associated with the envelope.
3. Choose **Seal**.
4. Select or confirm the target envelope when prompted.
5. Unlock the original issuer account if required.
6. Review the sealing result.

The bridge refuses to seal while any expected signer remains pending, when the selected account is not the original issuer, or when the envelope is already sealed.

Sealing creates a separate Sealed_ sidecar and does not overwrite the unsealed original sidecar. Keep both files when you need to preserve the full workflow evidence.

## 7. Verify a document

### Prepare the document

1. Open the saved local document.
2. Save any changes before starting verification.
3. Ensure there are no unsaved edits.

Verification does not save the active document. Unsaved changes are rejected so the bytes being displayed cannot be confused with the bytes being checked.

Choose **Verify** to open the identity-selection panel.

### Choose one verification identity source

Select exactly one of the following modes for the current verification:

| Mode | What is used | What it establishes |
| --- | --- | --- |
| **Embedded signature keys (TOFU)** | Public keys embedded in the signature envelope. | Checks cryptographic signatures, but does not independently authenticate the key owner. |
| **My Majik Key account** | One selected local Majik Key account. | Checks signer records against the one account you selected. |
| **Trusted signer contact** | One selected, imported Majik Contact. | Checks signer records against the one contact you selected. |

TOFU is available without a local account or contact. Account mode requires an account to be created/imported first. Contact mode requires an imported contact.

The selected identity is not silently combined with every other account or contact saved on your computer. Signers that do not match the selected identity may still have their embedded-key signatures checked, but they are not identity-trusted under that selection.

### Sidecar selection

By default, the extension looks for the adjacent .mjksig sidecar.

For a file named report.odt, the default sidecar is:

    report.odt.mjksig

If the sidecar is missing or malformed, the extension can ask you to locate another sidecar. It also supports an explicit alternate-sidecar check when the adjacent envelope is structurally valid but does not verify against the current document.

An alternate sidecar is used only for that verification request. It is not copied, moved, renamed, or saved as a new default. The selected file must still pass cryptographic checks against the exact document bytes.

### Understand the verification result

The result panel presents the verdict, signature validity, identity trust, expiry, byte count, signer status, and seal state. Expand **Show technical details** for the complete technical structures.

Integrity and identity trust are separate:

- **Integrity valid** means the latest document bytes and applicable signature, policy, revision-chain, and seal checks passed.
- **Identity trusted** means every signer matched the single account or contact selected for verification.
- **TOFU** can produce an integrity-only result because the embedded public keys are not independently linked to a person.

A green/pass integrity result must not be interpreted as proof of a signer's legal identity, authority, or affiliation.

## 8. Verify historical revisions

A .mjksig envelope stores revision metadata and cryptographic commitments. It does not contain copies of the previous document files.

When an envelope includes historical revisions, the extension first verifies the older signatures as signed commitments. This confirms that the relevant signer signed the recorded digest, but it does not prove that a particular historical document file has those bytes.

For archive-assisted history verification:

1. Retain the earlier versions of the document separately.
2. Start Verify with the latest document and its sidecar.
3. When prompted, select the retained historical document files.
4. Allow the bridge to stream and hash each selected file.
5. Review which historical revisions were matched and content-verified.

A selected filename or its position in the file picker is not proof that it is an authentic revision. The bridge matches each file's digest to the signed revision chain.

Possible history states include:

- **Not applicable** — no historical revisions exist.
- **Commitment only** — earlier signature commitments passed, but matching historical file bytes were not supplied.
- **Partially archive verified** — some earlier revisions matched and verified.
- **Archive verified** — every prior revision was matched to supplied bytes and the associated signatures verified.

Keep historical originals when complete revision-content verification may be needed later.

## 9. Understand timestamps

Signature and sealing timestamps currently use the local system clock. The interface displays relative times and can show the full local date and time in hover help.

These are not TSA/RFC 3161 timestamp attestations. The display format does not strengthen the timestamp's trust level.

## 10. File handling and practical tips

- Keep the source file, Signed_ document copy, and matching .mjksig sidecar clearly associated.
- For a multi-signer envelope, circulate the exact same document bytes and the latest sidecar to each signer.
- Do not edit the signed copy and expect the original signature to remain valid. Any byte change requires a new signing operation.
- Keep a secure backup of the recovery phrase and encrypted account export.
- Do not share recovery phrases, passphrases, private keys, or account unlock information.
- Keep prior document versions outside the .mjksig sidecar if you need archive-assisted historical verification.
- Use a verification identity source that matches the trust question you are trying to answer.

## Current limits

- Local saved documents only; remote/cloud URLs are not supported.
- Verification requires no unsaved changes.
- Math and other unsupported LibreOffice modules are not supported.
- Writer and Calc have recorded installed interactive sign/verify validation. Impress and Draw adapter paths are implemented but still need release-specific interactive confirmation.
- Majik Key PNG recovery and ZIP archives containing PNG are not supported.
- Live in-operation progress and cancellation are not currently provided by the bridge.
- Local system timestamps are not trusted timestamp-authority attestations.
- The extension is not a legal notarization service.

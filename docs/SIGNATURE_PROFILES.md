# Signing Profiles and Key Compatibility

## Overview

Majik Signature for LibreOffice supports four recommended signing presets and a Custom profile. The profiles are supplied by the Rust Majik Signature SDK and exposed through the bridge's `capabilities` operation. **Hybrid Standard** is the recommended default.

A profile is the exact set of signing algorithms selected for a new signature envelope. It is not a key-generation algorithm, a key-agreement mode, or a statement that every algorithm available in a key account is used by every signature.

## Built-in presets

| Profile | Algorithm IDs | Description |
| --- | --- | --- |
| **Hybrid Standard** | `classic:ed25519` + `pq:ml-dsa-87` | Recommended hybrid profile combining Ed25519 with ML-DSA-87. |
| **Hybrid Light** | `classic:ed25519` + `pq:ml-dsa-44` | Smaller hybrid signature profile using Ed25519 and ML-DSA-44. |
| **PQ Hybrid Compact** | `pq:ml-dsa-87` + `pq:slh-dsa-sha2-128s` | Two post-quantum signature algorithms, including a compact hash-based signature. |
| **Maximum Post-Quantum** | `pq:ml-dsa-87` + `pq:slh-dsa-shake-256s` | ML-DSA-87 combined with a higher-category hash-based signature. |
| **Custom** | User-selected supported signing algorithms | Requires at least one post-quantum algorithm; a pure-classical signing mix is not accepted. |

ML-DSA is standardized in NIST FIPS 204. This describes the algorithm standard; it does not mean the LibreOffice extension or its implementation is NIST-certified.

## Account provisioning

The **Create a new Majik Key** wizard has four stages:

1. **Account Setup** — choose the account label, new vault passphrase, recovery phrase length (12 or 24 words), and mnemonic language.
2. **Signing Keys** — choose a recommended profile or Custom signing mix.
3. **Recovery Phrase** — reveal and save the generated phrase privately; confirm that it was saved offline.
4. **Confirm** — enter the requested recovery words to confirm control of the phrase before the account is created.

The core Ed25519 and ML-DSA-87 signing keys are always included in a newly provisioned account. Preset choices provision any additional keys required by the selected profile. Custom adds user-selected supported post-quantum signing keys to the core pair.

This means a key account may contain more signing keys than a particular envelope uses. The signing request uses only the algorithms selected for that new envelope.

The import wizard distinguishes recovery material from an existing encrypted account. Recovery phrase/JSON/JSON-only ZIP sources create a fresh local vault with a new passphrase. Existing encrypted account JSON and MJKKEY preserve their encrypted vault and are imported locked; the existing account passphrase is used when unlocking.

## Custom algorithm rules

The available algorithm list is provided by the installed bridge. The Rust bridge checks an identifier against both the Majik Key supported-key catalog and the Majik Signature handler registry, and accepts only supported `classic:` or `pq:` signing identifiers.

The selection UI does not expose:
- ML-KEM or other key-agreement/encryption algorithms as document-signature algorithms.
- Web3 wallet options.
- Unknown identifiers or algorithms without an installed signature handler.

Custom signing must include at least one `pq:` algorithm. The bridge validates the final request independently; UI filtering is not treated as a security boundary.

## Selecting a profile for a new envelope

In **Sign → Configure**, select one built-in preset or Custom. Custom mode exposes the supported classical and post-quantum signature algorithm controls. Before review, the wizard validates that at least one algorithm is selected and at least one selected algorithm is post-quantum.

The **Review** step shows the selected profile and human-readable algorithm names. The success result reports the algorithms recorded in the resulting envelope. When a signature result is displayed, its algorithm summary should reflect the actual envelope—not merely the account's full key inventory.

## Expected signer compatibility

Expected signers are Majik Contacts. The wizard displays only contacts whose public signing-key set contains every algorithm selected for the new envelope.

For example:
- A Hybrid Standard envelope requires a contact with Ed25519 and ML-DSA-87 public keys.
- A Hybrid Light envelope requires Ed25519 and ML-DSA-44.
- PQ Hybrid Compact requires ML-DSA-87 and SLH-DSA-SHA2-128S.
- Maximum Post-Quantum requires ML-DSA-87 and SLH-DSA-SHAKE-256S.

A contact that lacks one required algorithm is not eligible for that profile. The user can choose a compatible profile or provision/import an identity that contains the needed signing keys; the extension does not silently change the chosen profile.

With no expected signers selected, the envelope is open to compatible Majik Keys until sealed. When expected signers are selected, the issuer's allowlist is fixed by the first signature.

## Continuing an existing envelope

The original envelope's selected algorithms and expected-signer policy are immutable during sequential signing. A later signer must use a local Majik Key whose signing public keys match an outstanding expected signer. The UI does not offer a profile change while continuing an existing envelope, and the bridge independently enforces the envelope's existing profile and signer policy.

## Compatibility and trust notes

- An account being unlocked does not guarantee it has every key needed by the selected profile; the bridge performs readiness checks again when signing.
- A selected profile identifies the algorithms used. It does not independently authenticate the signer.
- Verification remains separate from profile selection: users choose TOFU, one local Majik Key account, or one trusted contact as the verification identity source.
- A valid signature is not proof of legal authority or real-world identity.
- Current timestamps are local system-clock values, not TSA/RFC 3161 attestations.

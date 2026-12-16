//! Public-only trusted contact storage backed by the Majik Contact data model.
//!
//! Contact JSON is validated and normalized by majik-contact. The store adds the
//! application trust policy: contacts must contain at least one supported signing key,
//! may not identify or reuse any signing key belonging to a local account, and are
//! persisted as bounded, atomic JSON records.

use std::{
    collections::BTreeMap,
    fs::{self, File},
    io::{Read, Write},
    path::{Path, PathBuf},
};

use base64::{
    engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD},
    Engine as _,
};
use majik_contact::{
    normalize_majik_contact_card_slice, ContactPublicKeyEntry, MajikContact, MajikContactDataV2,
    MajikContactMeta,
};
use majik_key::MajikKey;
use majik_signature::{
    protocol::v2::{ExpectedSignerV2, SignerKeyEntry},
    MajikSignature, SignatureHandlerRegistry,
};
use serde_json::{json, Value};
use tempfile::NamedTempFile;

use crate::BridgeError;

const MAX_CONTACTS: usize = 256;
const MAX_CONTACT_JSON_BYTES: usize = 16 * 1024 * 1024;

/// Owns independently added public contact identities. It never stores private keys.
pub(crate) struct ContactStore {
    root: PathBuf,
    contacts: BTreeMap<String, MajikContact>,
}

impl ContactStore {
    /// Open the contact directory and strictly validate every persisted JSON record.
    pub(crate) fn open(root: PathBuf) -> Result<Self, BridgeError> {
        create_private_directory(&root)?;
        let mut contacts = BTreeMap::new();

        for item in fs::read_dir(&root).map_err(|_| storage_error())? {
            let item = item.map_err(|_| storage_error())?;
            let path = item.path();
            if path.extension().and_then(|value| value.to_str()) != Some("json") {
                continue;
            }

            let file_type = item.file_type().map_err(|_| storage_error())?;
            if !file_type.is_file() {
                return Err(BridgeError::new(
                    "contact_storage_invalid",
                    "A stored contact entry is not a regular file.",
                ));
            }

            let mut file = File::open(&path).map_err(|_| storage_error())?;
            let before = file.metadata().map_err(|_| storage_error())?;
            if !before.is_file()
                || before.len() == 0
                || before.len() > MAX_CONTACT_JSON_BYTES as u64
            {
                return Err(BridgeError::new(
                    "contact_storage_invalid",
                    "A stored contact entry is empty or exceeds the 16 MiB JSON limit.",
                ));
            }

            let mut bytes = Vec::with_capacity(before.len() as usize);
            (&mut file)
                .take((MAX_CONTACT_JSON_BYTES + 1) as u64)
                .read_to_end(&mut bytes)
                .map_err(|_| storage_error())?;
            let after = file.metadata().map_err(|_| storage_error())?;
            let path_after = fs::symlink_metadata(&path).map_err(|_| storage_error())?;
            if bytes.len() > MAX_CONTACT_JSON_BYTES
                || !same_file_state(&before, &after)
                || !same_file_state(&before, &path_after)
                || !path_after.is_file()
            {
                return Err(BridgeError::new(
                    "contact_storage_changed",
                    "A contact JSON file changed while it was being loaded.",
                ));
            }

            let contact = parse_contact_json(&bytes)?;
            validate_contact_signing_keys(&contact)?;
            let expected_path = contact_path(&root, contact.fingerprint());
            if expected_path.file_name() != path.file_name() {
                return Err(BridgeError::new(
                    "contact_storage_invalid",
                    "A contact JSON entry does not match its stored fingerprint.",
                ));
            }

            let id = contact.id().to_owned();
            if contacts
                .values()
                .any(|existing: &MajikContact| existing.fingerprint() == contact.fingerprint())
                || contacts.insert(id, contact).is_some()
            {
                return Err(BridgeError::new(
                    "contact_storage_invalid",
                    "The contact directory contains duplicate contact identities.",
                ));
            }
            if contacts.len() > MAX_CONTACTS {
                return Err(BridgeError::new(
                    "contact_limit",
                    "The contact directory exceeds the 256-contact limit.",
                ));
            }
        }

        Ok(Self { root, contacts })
    }

    /// Validate and persist an imported contact or contact-card JSON document.
    pub(crate) fn import(
        &mut self,
        bytes: &[u8],
        accounts: &BTreeMap<String, MajikKey>,
    ) -> Result<Value, BridgeError> {
        if bytes.is_empty() || bytes.len() > MAX_CONTACT_JSON_BYTES {
            return Err(BridgeError::new(
                "contact_input_size_invalid",
                "The contact JSON is empty or exceeds the 16 MiB import limit.",
            ));
        }

        let contact = parse_contact_json(bytes)?;
        validate_contact_signing_keys(&contact)?;
        reject_own_identity(&contact, accounts)?;

        if self.contacts.contains_key(contact.id())
            || self
                .contacts
                .values()
                .any(|existing| existing.fingerprint() == contact.fingerprint())
        {
            return Err(BridgeError::new(
                "contact_already_exists",
                "This contact is already saved. Remove the existing contact before importing it again.",
            ));
        }
        if self.contacts.len() >= MAX_CONTACTS {
            return Err(BridgeError::new(
                "contact_limit",
                "The contact list is full. Remove a contact before adding another.",
            ));
        }

        let serialized = contact.to_json().map_err(|_| {
            BridgeError::new(
                "contact_invalid",
                "The contact metadata or public keys could not be serialized safely.",
            )
        })?;
        let encoded = serde_json::to_vec_pretty(&serialized).map_err(|_| storage_error())?;
        if encoded.len() > MAX_CONTACT_JSON_BYTES {
            return Err(BridgeError::new(
                "contact_input_size_invalid",
                "The normalized contact JSON exceeds the 16 MiB storage limit.",
            ));
        }

        let destination = contact_path(&self.root, contact.fingerprint());
        let mut temporary = NamedTempFile::new_in(&self.root).map_err(|_| storage_error())?;
        set_owner_only_file_permissions(temporary.path())?;
        temporary
            .write_all(&encoded)
            .and_then(|_| temporary.as_file().sync_all())
            .map_err(|_| storage_error())?;
        temporary.persist_noclobber(&destination).map_err(|_| {
            BridgeError::new(
                "contact_storage_write_failed",
                "The contact JSON could not be committed without replacing an existing file.",
            )
        })?;

        let summary = contact_summary(&contact);
        self.contacts.insert(contact.id().to_owned(), contact);
        Ok(summary)
    }

    /// Return safe contact metadata only; public-key bytes remain inside the Rust store.
    pub(crate) fn list(&self) -> Vec<Value> {
        self.contacts.values().map(contact_summary).collect()
    }

    /// Export a normalized, versioned Majik Contact record as JSON.
    pub(crate) fn export(&self, id: &str) -> Result<String, BridgeError> {
        let contact = self.contacts.get(id).ok_or_else(|| {
            BridgeError::new(
                "contact_not_found",
                "The requested trusted contact was not found.",
            )
        })?;
        let serialized = contact.to_json().map_err(|_| {
            BridgeError::new(
                "contact_invalid",
                "The contact could not be serialized safely.",
            )
        })?;
        serde_json::to_string_pretty(&serialized).map_err(|_| storage_error())
    }

    /// Remove a contact without changing any local Majik Key account.
    pub(crate) fn remove(&mut self, id: &str) -> Result<(), BridgeError> {
        let contact = self.contacts.get(id).ok_or_else(|| {
            BridgeError::new(
                "contact_not_found",
                "The requested trusted contact was not found.",
            )
        })?;
        let path = contact_path(&self.root, contact.fingerprint());
        let metadata = fs::symlink_metadata(&path).map_err(|_| storage_error())?;
        if metadata.file_type().is_symlink() || !metadata.is_file() {
            return Err(BridgeError::new(
                "contact_storage_invalid",
                "The contact entry is not a regular file and cannot be removed safely.",
            ));
        }
        fs::remove_file(&path).map_err(|_| storage_error())?;
        self.contacts.remove(id);
        Ok(())
    }

    /// Ensure a previously imported contact does not now collide with a local account.
    pub(crate) fn validate_not_self(
        &self,
        id: &str,
        accounts: &BTreeMap<String, MajikKey>,
    ) -> Result<(), BridgeError> {
        let contact = self.contacts.get(id).ok_or_else(|| {
            BridgeError::new(
                "contact_not_found",
                "The requested trusted contact was not found.",
            )
        })?;
        reject_own_identity(contact, accounts)
    }

    /// Resolve one saved contact into the exact signing-key descriptor required by the SDK.
    pub(crate) fn expected_signer(&self, id: &str) -> Result<ExpectedSignerV2, BridgeError> {
        let contact = self.contacts.get(id).ok_or_else(|| {
            BridgeError::new(
                "contact_not_found",
                "Select a saved trusted contact before verifying.",
            )
        })?;
        expected_signer_from_contact(contact)
    }
}

/// Accept a normalized contact JSON record, or a portable Majik Contact card JSON document.
fn parse_contact_json(bytes: &[u8]) -> Result<MajikContact, BridgeError> {
    if let Ok(card) = normalize_majik_contact_card_slice(bytes) {
        let keys = card
            .keys
            .into_iter()
            .map(|entry| {
                let public_key = STANDARD.decode(entry.public_key.as_bytes()).map_err(|_| {
                    BridgeError::new(
                        "contact_invalid",
                        "A contact-card public key is not valid Base64.",
                    )
                })?;
                Ok(ContactPublicKeyEntry {
                    id: entry.id,
                    public_key,
                })
            })
            .collect::<Result<Vec<_>, BridgeError>>()?;

        return MajikContact::new_v2(MajikContactDataV2 {
            id: card.id,
            fingerprint: card.fingerprint,
            keys,
            meta: Some(MajikContactMeta {
                label: Some(card.label),
                ..Default::default()
            }),
            majikah_registered: None,
        })
        .map_err(|_| {
            BridgeError::new(
                "contact_invalid",
                "The contact card failed Majik Contact validation.",
            )
        });
    }

    MajikContact::from_json_slice(bytes).map_err(|_| {
        BridgeError::new(
            "contact_invalid",
            "The selected JSON is not a supported Majik Contact record or contact card.",
        )
    })
}

/// A contact must carry at least one correctly sized key supported by this Signature SDK.
fn validate_contact_signing_keys(contact: &MajikContact) -> Result<(), BridgeError> {
    let keys = contact.get_public_keys();
    let mut signing_key_count = 0usize;
    for algorithm in SignatureHandlerRegistry::list() {
        if let Some(key) = keys.iter().find(|item| item.id == algorithm.id) {
            if key.public_key.len() != algorithm.public_key_bytes {
                return Err(BridgeError::new(
                    "contact_signing_key_invalid",
                    "A contact signing public key does not match its registered algorithm length.",
                ));
            }
            signing_key_count += 1;
        }
    }
    if signing_key_count == 0 {
        return Err(BridgeError::new(
            "contact_signing_keys_missing",
            "This contact does not contain any signing public keys supported by the current Signature SDK.",
        ));
    }
    Ok(())
}

/// Reject a user's own identity by fingerprint and by exact public signing-key equality.
fn reject_own_identity(
    contact: &MajikContact,
    accounts: &BTreeMap<String, MajikKey>,
) -> Result<(), BridgeError> {
    let contact_keys = contact.get_public_keys();
    for account in accounts.values() {
        if account.fingerprint() == contact.fingerprint() {
            return Err(own_contact_error());
        }

        let available = account.available_keys(None);
        let algorithms = SignatureHandlerRegistry::list()
            .iter()
            .filter(|algorithm| available.iter().any(|key| key.as_str() == algorithm.id))
            .map(|algorithm| algorithm.id.to_owned())
            .collect::<Vec<_>>();
        if algorithms.is_empty() {
            continue;
        }

        let expected_signer = |key: &MajikKey| {
            MajikSignature::expected_signer_from_key_with_algorithms(key, &algorithms)
        };
        let own_signer = expected_signer(account).map_err(|_| {
            BridgeError::new(
                "contact_own_key_check_failed",
                "The extension could not safely compare this contact with the local account keys.",
            )
        })?;

        for own_key in own_signer.keys {
            if contact_keys.iter().any(|candidate| {
                candidate.id == own_key.id
                    && STANDARD.encode(&candidate.public_key) == own_key.public_key
            }) {
                return Err(own_contact_error());
            }
        }
    }
    Ok(())
}

fn own_contact_error() -> BridgeError {
    BridgeError::new(
        "contact_is_self",
        "You cannot add yourself or your own Majik Key account/contact card as a trusted signer.",
    )
}

fn expected_signer_from_contact(contact: &MajikContact) -> Result<ExpectedSignerV2, BridgeError> {
    let keys = contact.get_public_keys();
    let mut signer_keys = Vec::new();
    for algorithm in SignatureHandlerRegistry::list() {
        if let Some(key) = keys.iter().find(|item| item.id == algorithm.id) {
            if key.public_key.len() != algorithm.public_key_bytes {
                return Err(BridgeError::new(
                    "contact_signing_key_invalid",
                    "A contact signing public key does not match its registered algorithm length.",
                ));
            }
            signer_keys.push(SignerKeyEntry {
                id: algorithm.id.to_owned(),
                public_key: STANDARD.encode(&key.public_key),
            });
        }
    }
    if signer_keys.is_empty() {
        return Err(BridgeError::new(
            "contact_signing_keys_missing",
            "The selected contact has no supported signature verification keys.",
        ));
    }
    Ok(ExpectedSignerV2 {
        signer_id: contact.fingerprint().to_owned(),
        keys: signer_keys,
    })
}

fn contact_summary(contact: &MajikContact) -> Value {
    let algorithms = contact
        .get_public_keys()
        .into_iter()
        .filter(|key| SignatureHandlerRegistry::get(&key.id).is_some())
        .map(|key| key.id)
        .collect::<Vec<_>>();
    let label = contact
        .meta
        .label
        .as_deref()
        .filter(|value| !value.trim().is_empty())
        .unwrap_or("Trusted signer");
    json!({
        "id": contact.id(),
        "fingerprint": contact.fingerprint(),
        "signer_id": contact.fingerprint(),
        "label": label,
        "algorithms": algorithms
    })
}

fn contact_path(root: &Path, fingerprint: &str) -> PathBuf {
    root.join(format!(
        "{}.json",
        URL_SAFE_NO_PAD.encode(fingerprint.as_bytes())
    ))
}

fn create_private_directory(path: &Path) -> Result<(), BridgeError> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.file_type().is_symlink() || !metadata.is_dir() => {
            return Err(BridgeError::new(
                "contact_storage_invalid",
                "The contact storage path must be a real directory, not a symbolic link or file.",
            ));
        }
        Ok(_) => {}
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            fs::create_dir_all(path).map_err(|_| storage_error())?;
        }
        Err(_) => return Err(storage_error()),
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o700))
            .map_err(|_| storage_error())?;
    }
    Ok(())
}

fn set_owner_only_file_permissions(path: &Path) -> Result<(), BridgeError> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o600))
            .map_err(|_| storage_error())?;
    }
    #[cfg(not(unix))]
    let _ = path;
    Ok(())
}

fn same_file_state(left: &fs::Metadata, right: &fs::Metadata) -> bool {
    left.is_file()
        && right.is_file()
        && left.len() == right.len()
        && left.modified().ok() == right.modified().ok()
}

fn storage_error() -> BridgeError {
    BridgeError::new(
        "contact_storage_failed",
        "The local trusted-contact store could not be read or updated safely.",
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use majik_key::MajikKeyCreateOptions;

    fn sample_contact(id: &str, fingerprint: &str) -> MajikContact {
        MajikContact::new_v2(MajikContactDataV2 {
            id: id.to_owned(),
            fingerprint: fingerprint.to_owned(),
            keys: vec![
                ContactPublicKeyEntry {
                    id: "classic:ed25519".to_owned(),
                    public_key: vec![7; 32],
                },
                ContactPublicKeyEntry {
                    id: "pq:ml-dsa-87".to_owned(),
                    public_key: vec![8; 2592],
                },
            ],
            meta: Some(MajikContactMeta {
                label: Some("External signer".to_owned()),
                ..Default::default()
            }),
            majikah_registered: None,
        })
        .expect("sample contact")
    }

    #[test]
    fn contacts_are_persisted_as_majik_contact_json_and_listed_without_key_bytes() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let root = directory.path().join("contacts");
        let mut store = ContactStore::open(root.clone()).expect("open contact store");
        let contact = sample_contact("alice", "alice-fingerprint");
        let json = serde_json::to_vec(&contact.to_json().expect("serialize contact"))
            .expect("encode contact JSON");

        let summary = store
            .import(&json, &BTreeMap::new())
            .expect("import contact");
        assert_eq!(summary["id"], "alice");
        assert_eq!(summary["fingerprint"], "alice-fingerprint");
        assert_eq!(summary["label"], "External signer");
        assert!(summary.get("keys").is_none());

        let path = contact_path(&root, "alice-fingerprint");
        let persisted = fs::read_to_string(path).expect("read persisted JSON");
        assert!(persisted.contains("\"schemaVersion\": 2"));
        assert!(!serde_json::to_string(&store.list())
            .unwrap()
            .contains("public_key"));

        let reopened = ContactStore::open(root).expect("reopen contact store");
        assert_eq!(reopened.list().len(), 1);
        assert_eq!(reopened.list()[0]["id"], "alice");
    }

    #[test]
    fn exported_majik_contact_card_json_can_be_imported_and_normalized() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let mut store =
            ContactStore::open(directory.path().join("contacts")).expect("open contact store");
        let source = sample_contact("alice", "alice-fingerprint");
        let card = source.to_contact_card().expect("create contact card");
        let card_json = serde_json::to_vec(&card).expect("serialize contact card");

        let summary = store
            .import(&card_json, &BTreeMap::new())
            .expect("import contact card");
        assert_eq!(summary["id"], "alice");
        assert_eq!(summary["label"], "External signer");

        let normalized_json = store.export("alice").expect("export normalized JSON");
        let normalized = MajikContact::from_json_slice(normalized_json.as_bytes())
            .expect("parse normalized JSON");
        assert_eq!(normalized.id(), "alice");
        assert_eq!(normalized.fingerprint(), "alice-fingerprint");
        assert_eq!(normalized.meta.label.as_deref(), Some("External signer"));
    }

    #[test]
    fn contacts_reject_duplicate_identity_and_non_contact_json() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let mut store =
            ContactStore::open(directory.path().join("contacts")).expect("open contact store");
        let contact = sample_contact("alice", "alice-fingerprint");
        let json = serde_json::to_vec(&contact.to_json().expect("serialize contact"))
            .expect("encode contact JSON");
        store
            .import(&json, &BTreeMap::new())
            .expect("initial import");

        let error = store
            .import(&json, &BTreeMap::new())
            .expect_err("duplicate contact must be rejected");
        assert_eq!(error.code, "contact_already_exists");

        let error = store
            .import(br#"{"not":"a contact"}"#, &BTreeMap::new())
            .expect_err("invalid JSON must be rejected");
        assert_eq!(error.code, "contact_invalid");
    }

    #[test]
    fn own_account_fingerprint_cannot_be_added_as_a_trusted_contact() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let phrase = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about";
        let account = MajikKey::create(
            phrase,
            "contact self check passphrase",
            Some("My account"),
            &MajikKeyCreateOptions::default(),
        )
        .expect("create test account");
        let fingerprint = account.fingerprint().to_owned();
        let accounts = BTreeMap::from([(fingerprint.clone(), account)]);
        let mut store =
            ContactStore::open(directory.path().join("contacts")).expect("open contact store");
        let contact = sample_contact("my-account-card", &fingerprint);
        let json = serde_json::to_vec(&contact.to_json().expect("serialize contact"))
            .expect("encode contact JSON");

        let error = store
            .import(&json, &accounts)
            .expect_err("own account card must be rejected");
        assert_eq!(error.code, "contact_is_self");
        assert!(error.message.contains("You cannot add yourself"));
        assert!(store.list().is_empty());
    }

    #[test]
    fn own_signing_public_key_cannot_be_reimported_under_a_different_contact_fingerprint() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let phrase = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about";
        let account = MajikKey::create(
            phrase,
            "contact public key check passphrase",
            Some("My account"),
            &MajikKeyCreateOptions::default(),
        )
        .expect("create test account");

        let available = account.available_keys(None);
        let algorithms = SignatureHandlerRegistry::list()
            .iter()
            .filter(|algorithm| available.iter().any(|key| key.as_str() == algorithm.id))
            .map(|algorithm| algorithm.id.to_owned())
            .collect::<Vec<_>>();
        let own_signer =
            MajikSignature::expected_signer_from_key_with_algorithms(&account, &algorithms)
                .expect("derive account public signer");
        let contact_keys = own_signer
            .keys
            .iter()
            .map(|key| ContactPublicKeyEntry {
                id: key.id.clone(),
                public_key: STANDARD
                    .decode(key.public_key.as_bytes())
                    .expect("decode account public key"),
            })
            .collect::<Vec<_>>();
        let contact = MajikContact::new_v2(MajikContactDataV2 {
            id: "relabelled-self-card".to_owned(),
            fingerprint: "not-the-account-fingerprint".to_owned(),
            keys: contact_keys,
            meta: Some(MajikContactMeta {
                label: Some("My own keys under another label".to_owned()),
                ..Default::default()
            }),
            majikah_registered: None,
        })
        .expect("build contact card");

        let account_fingerprint = account.fingerprint().to_owned();
        let accounts = BTreeMap::from([(account_fingerprint, account)]);
        let mut store =
            ContactStore::open(directory.path().join("contacts")).expect("open contact store");
        let json = serde_json::to_vec(&contact.to_json().expect("serialize contact"))
            .expect("encode contact JSON");

        let error = store
            .import(&json, &accounts)
            .expect_err("matching public signing keys must be rejected");
        assert_eq!(error.code, "contact_is_self");
        assert!(store.list().is_empty());
    }

    #[test]
    fn removed_contacts_are_not_returned_for_verification() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let root = directory.path().join("contacts");
        let mut store = ContactStore::open(root).expect("open contact store");
        let contact = sample_contact("alice", "alice-fingerprint");
        let json = serde_json::to_vec(&contact.to_json().expect("serialize contact"))
            .expect("encode contact JSON");
        store
            .import(&json, &BTreeMap::new())
            .expect("import contact");
        store.remove("alice").expect("remove contact");
        assert!(store.expected_signer("alice").is_err());
        assert!(store.list().is_empty());
    }
}

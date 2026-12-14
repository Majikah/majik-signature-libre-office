//! Persistent, explicitly approved public-key trust for detached signature verification.
//!
//! This store contains public verification material only. It never persists Majik Key
//! account files, private keys, recovery phrases, or passphrases. Trust entries are created
//! from a separately imported/local Majik Key account after explicit user confirmation.

use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, File},
    io::{Read, Write},
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};

use base64::{
    engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD},
    Engine as _,
};
use majik_signature::{protocol::v2::ExpectedSignerV2, SignatureHandlerRegistry};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use tempfile::NamedTempFile;

use crate::BridgeError;

const SCHEMA_VERSION: u8 = 1;
const MAX_TRUSTED_SIGNERS: usize = 256;
const MAX_TRUSTED_SIGNER_FILE_BYTES: usize = 512 * 1024;
const MAX_SIGNER_ID_CHARS: usize = 256;
const MAX_LABEL_CHARS: usize = 256;

/// One independently approved signer and its public verification material.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct PersistedTrustedSigner {
    schema_version: u8,
    signer: ExpectedSignerV2,
    label: String,
    added_at_unix: u64,
}

/// Owns the user's persistent, public-only trusted-signer allowlist.
pub(crate) struct TrustedSignerStore {
    root: PathBuf,
    entries: BTreeMap<String, PersistedTrustedSigner>,
}

impl TrustedSignerStore {
    /// Open and strictly validate the persistent trusted-signer directory.
    pub(crate) fn open(root: PathBuf) -> Result<Self, BridgeError> {
        create_private_directory(&root)?;
        let mut entries = BTreeMap::new();
        let directory = fs::read_dir(&root).map_err(|_| storage_error())?;

        for item in directory {
            let item = item.map_err(|_| storage_error())?;
            let path = item.path();
            if path.extension().and_then(|value| value.to_str()) != Some("json") {
                continue;
            }
            let file_type = item.file_type().map_err(|_| storage_error())?;
            if !file_type.is_file() {
                return Err(BridgeError::new(
                    "trusted_signer_storage_invalid",
                    "A trusted-signer entry is not a regular file.",
                ));
            }

            let mut file = File::open(&path).map_err(|_| storage_error())?;
            let before = file.metadata().map_err(|_| storage_error())?;
            if !before.is_file()
                || before.len() == 0
                || before.len() > MAX_TRUSTED_SIGNER_FILE_BYTES as u64
            {
                return Err(BridgeError::new(
                    "trusted_signer_storage_invalid",
                    "A trusted-signer entry is empty, non-regular, or exceeds the size limit.",
                ));
            }
            let mut bytes = Vec::with_capacity(before.len() as usize);
            (&mut file)
                .take((MAX_TRUSTED_SIGNER_FILE_BYTES + 1) as u64)
                .read_to_end(&mut bytes)
                .map_err(|_| storage_error())?;
            if bytes.len() > MAX_TRUSTED_SIGNER_FILE_BYTES {
                return Err(BridgeError::new(
                    "trusted_signer_storage_invalid",
                    "A trusted-signer entry exceeds the size limit.",
                ));
            }

            let after = file.metadata().map_err(|_| storage_error())?;
            let path_after = fs::symlink_metadata(&path).map_err(|_| storage_error())?;
            if !same_file_state(&before, &after)
                || !same_file_state(&before, &path_after)
                || !path_after.is_file()
            {
                return Err(BridgeError::new(
                    "trusted_signer_storage_changed",
                    "A trusted-signer entry changed while it was being loaded.",
                ));
            }

            let entry: PersistedTrustedSigner = serde_json::from_slice(&bytes).map_err(|_| {
                BridgeError::new(
                    "trusted_signer_storage_invalid",
                    "A trusted-signer entry is malformed or uses an unsupported schema.",
                )
            })?;
            if entry.schema_version != SCHEMA_VERSION {
                return Err(BridgeError::new(
                    "trusted_signer_storage_invalid",
                    "A trusted-signer entry uses an unsupported schema version.",
                ));
            }
            validate_signer(&entry.signer)?;
            validate_label(&entry.label)?;

            let expected_path = signer_path(&root, &entry.signer.signer_id);
            if expected_path.file_name() != path.file_name() {
                return Err(BridgeError::new(
                    "trusted_signer_storage_invalid",
                    "A trusted-signer entry does not match its stored signer identity.",
                ));
            }
            let signer_id = entry.signer.signer_id.clone();
            if entries.insert(signer_id, entry).is_some() {
                return Err(BridgeError::new(
                    "trusted_signer_storage_invalid",
                    "The trusted-signer store contains duplicate signer identities.",
                ));
            }
            if entries.len() > MAX_TRUSTED_SIGNERS {
                return Err(BridgeError::new(
                    "trusted_signer_limit",
                    "The trusted-signer store exceeds the 256-entry limit.",
                ));
            }
        }

        Ok(Self { root, entries })
    }

    /// Add public signing keys after the caller has explicitly approved the signer.
    pub(crate) fn add(
        &mut self,
        mut signer: ExpectedSignerV2,
        label: String,
    ) -> Result<Value, BridgeError> {
        validate_label(&label)?;
        signer.keys.sort_by(|left, right| left.id.cmp(&right.id));
        validate_signer(&signer)?;
        if self.entries.contains_key(&signer.signer_id) {
            return Err(BridgeError::new(
                "trusted_signer_already_exists",
                "This signer is already present in the trusted-signer store. Remove it before replacing its pinned keys.",
            ));
        }
        if self.entries.len() >= MAX_TRUSTED_SIGNERS {
            return Err(BridgeError::new(
                "trusted_signer_limit",
                "The trusted-signer store is full. Remove an entry before adding another signer.",
            ));
        }

        let entry = PersistedTrustedSigner {
            schema_version: SCHEMA_VERSION,
            signer,
            label,
            added_at_unix: SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|duration| duration.as_secs())
                .unwrap_or(0),
        };
        let encoded = serde_json::to_vec(&entry).map_err(|_| storage_error())?;
        if encoded.len() > MAX_TRUSTED_SIGNER_FILE_BYTES {
            return Err(BridgeError::new(
                "trusted_signer_too_large",
                "The signer's public-key set exceeds the trusted-signer storage limit.",
            ));
        }

        let destination = signer_path(&self.root, &entry.signer.signer_id);
        let mut temporary = NamedTempFile::new_in(&self.root).map_err(|_| storage_error())?;
        set_owner_only_file_permissions(temporary.path())?;
        temporary
            .write_all(&encoded)
            .and_then(|_| temporary.as_file().sync_all())
            .map_err(|_| storage_error())?;
        temporary.persist_noclobber(&destination).map_err(|_| {
            BridgeError::new(
                "trusted_signer_storage_write_failed",
                "The trusted-signer entry could not be committed without replacing an existing file.",
            )
        })?;

        let signer_id = entry.signer.signer_id.clone();
        self.entries.insert(signer_id.clone(), entry);
        self.summary(&signer_id)
    }

    /// Remove a previously trusted signer without changing any local Majik Key accounts.
    pub(crate) fn remove(&mut self, signer_id: &str) -> Result<(), BridgeError> {
        if !self.entries.contains_key(signer_id) {
            return Err(BridgeError::new(
                "trusted_signer_not_found",
                "The requested signer is not present in the trusted-signer store.",
            ));
        }
        let path = signer_path(&self.root, signer_id);
        let metadata = fs::symlink_metadata(&path).map_err(|_| storage_error())?;
        if !metadata.is_file() {
            return Err(BridgeError::new(
                "trusted_signer_storage_invalid",
                "The trusted-signer entry is not a regular file.",
            ));
        }
        fs::remove_file(&path).map_err(|_| storage_error())?;
        self.entries.remove(signer_id);
        Ok(())
    }

    /// Copy the pinned descriptors for the verifier. These are public keys, never private material.
    pub(crate) fn descriptors(&self) -> Vec<ExpectedSignerV2> {
        self.entries
            .values()
            .filter_map(|entry| {
                let algorithms = entry
                    .signer
                    .keys
                    .iter()
                    .map(|key| key.id.clone())
                    .collect::<Vec<_>>();
                self.expected_signer(&entry.signer.signer_id, &algorithms)
            })
            .collect()
    }

    /// Return safe metadata only; raw public-key bytes are not exposed to the UNO UI.
    pub(crate) fn list(&self) -> Vec<Value> {
        self.entries.values().map(summary_value).collect()
    }

    /// Return an independently pinned signer subset only when every requested algorithm exists.
    pub(crate) fn expected_signer(
        &self,
        signer_id: &str,
        algorithms: &[String],
    ) -> Option<ExpectedSignerV2> {
        let entry = self.entries.get(signer_id)?;
        let requested: BTreeSet<&str> = algorithms.iter().map(String::as_str).collect();
        if requested.len() != algorithms.len() {
            return None;
        }
        let mut keys = Vec::with_capacity(algorithms.len());
        for algorithm in algorithms {
            let key = entry
                .signer
                .keys
                .iter()
                .find(|item| item.id == algorithm.as_str())?;
            keys.push(key.clone());
        }
        keys.sort_by(|left, right| left.id.cmp(&right.id));
        Some(ExpectedSignerV2 {
            signer_id: entry.signer.signer_id.clone(),
            keys,
        })
    }

    fn summary(&self, signer_id: &str) -> Result<Value, BridgeError> {
        self.entries
            .get(signer_id)
            .map(summary_value)
            .ok_or_else(storage_error)
    }
}

fn summary_value(entry: &PersistedTrustedSigner) -> Value {
    json!({
        "signer_id": entry.signer.signer_id,
        "label": entry.label,
        "algorithms": entry.signer.keys.iter().map(|key| key.id.as_str()).collect::<Vec<_>>(),
        "added_at_unix": entry.added_at_unix
    })
}

fn validate_signer(signer: &ExpectedSignerV2) -> Result<(), BridgeError> {
    if signer.signer_id.trim().is_empty()
        || signer.signer_id.chars().count() > MAX_SIGNER_ID_CHARS
        || signer.signer_id.chars().any(char::is_control)
        || signer.keys.is_empty()
        || signer.keys.len() > SignatureHandlerRegistry::list().len()
    {
        return Err(BridgeError::new(
            "trusted_signer_invalid",
            "The signer identity or public-key set is empty, oversized, or invalid.",
        ));
    }

    let mut seen = BTreeSet::new();
    for key in &signer.keys {
        if !seen.insert(key.id.as_str()) {
            return Err(BridgeError::new(
                "trusted_signer_invalid",
                "The signer's public-key set contains duplicate algorithm identifiers.",
            ));
        }
        let algorithm = SignatureHandlerRegistry::get(&key.id).ok_or_else(|| {
            BridgeError::new(
                "trusted_signer_invalid",
                "The signer includes an algorithm that is not supported by this Signature SDK build.",
            )
        })?;
        let public_key = STANDARD.decode(&key.public_key).map_err(|_| {
            BridgeError::new(
                "trusted_signer_invalid",
                "A signer's public key is not valid Base64.",
            )
        })?;
        if public_key.len() != algorithm.public_key_bytes {
            return Err(BridgeError::new(
                "trusted_signer_invalid",
                "A signer's public key does not match the registered algorithm length.",
            ));
        }
    }
    Ok(())
}

fn validate_label(label: &str) -> Result<(), BridgeError> {
    if label.chars().count() > MAX_LABEL_CHARS || label.chars().any(char::is_control) {
        return Err(BridgeError::new(
            "trusted_signer_invalid",
            "A trusted-signer label exceeds the 256-character limit or contains control characters.",
        ));
    }
    Ok(())
}

fn signer_path(root: &Path, signer_id: &str) -> PathBuf {
    let encoded = URL_SAFE_NO_PAD.encode(signer_id.as_bytes());
    root.join(format!("{encoded}.json"))
}

fn create_private_directory(path: &Path) -> Result<(), BridgeError> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.file_type().is_symlink() || !metadata.is_dir() => {
            return Err(BridgeError::new(
                "trusted_signer_storage_invalid",
                "The trusted-signer storage path must be a real directory, not a symlink or file.",
            ));
        }
        Ok(_) => {}
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            fs::create_dir_all(path).map_err(|_| storage_error())?;
        }
        Err(_) => return Err(storage_error()),
    }
    let metadata = fs::symlink_metadata(path).map_err(|_| storage_error())?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(BridgeError::new(
            "trusted_signer_storage_invalid",
            "The trusted-signer storage path must be a real directory, not a symlink or file.",
        ));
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
        "trusted_signer_storage_failed",
        "The local trusted-signer store could not be read or updated safely.",
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use majik_signature::protocol::v2::SignerKeyEntry;

    fn test_signer(signer_id: &str, public_key: &[u8]) -> ExpectedSignerV2 {
        ExpectedSignerV2 {
            signer_id: signer_id.to_owned(),
            keys: vec![SignerKeyEntry {
                id: "classic:ed25519".to_owned(),
                public_key: STANDARD.encode(public_key),
            }],
        }
    }

    #[test]
    fn trusted_signers_persist_public_keys_and_list_only_safe_metadata() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let root = directory.path().join("trusted-signers");
        let mut store = TrustedSignerStore::open(root.clone()).expect("open trust store");
        let public_key = vec![7u8; 32];

        let added = store
            .add(
                test_signer("trusted-person-1", &public_key),
                "Trusted contact".to_owned(),
            )
            .expect("add signer");
        assert_eq!(added["signer_id"], "trusted-person-1");
        assert_eq!(added["algorithms"][0], "classic:ed25519");
        assert!(added.get("keys").is_none());
        assert!(added.get("public_key").is_none());

        let reopened = TrustedSignerStore::open(root).expect("reopen trust store");
        assert_eq!(reopened.list().len(), 1);
        let expected = reopened
            .expected_signer("trusted-person-1", &["classic:ed25519".to_owned()])
            .expect("resolve trusted key");
        assert_eq!(expected.keys[0].public_key, STANDARD.encode(public_key));
        let listed = serde_json::to_string(&reopened.list()).expect("serialize safe list");
        assert!(!listed.contains(&STANDARD.encode(vec![7u8; 32])));
    }

    #[test]
    fn trusted_signer_rejects_duplicate_and_malformed_key_material() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let mut store =
            TrustedSignerStore::open(directory.path().join("trusted")).expect("open trust store");
        store
            .add(
                test_signer("trusted-person-2", &[1u8; 32]),
                "Contact".to_owned(),
            )
            .expect("add signer");
        let duplicate = store
            .add(
                test_signer("trusted-person-2", &[2u8; 32]),
                "Replacement".to_owned(),
            )
            .expect_err("duplicate identity must not silently replace pinned keys");
        assert_eq!(duplicate.code, "trusted_signer_already_exists");

        let invalid = store
            .add(
                test_signer("trusted-person-3", &[3u8; 31]),
                "Invalid key".to_owned(),
            )
            .expect_err("wrong public-key length must be rejected");
        assert_eq!(invalid.code, "trusted_signer_invalid");

        let unsupported = ExpectedSignerV2 {
            signer_id: "trusted-person-4".to_owned(),
            keys: vec![SignerKeyEntry {
                id: "pq:ml-kem-768".to_owned(),
                public_key: STANDARD.encode([0u8; 1184]),
            }],
        };
        assert_eq!(
            store
                .add(unsupported, "KEM is not a signing key".to_owned())
                .unwrap_err()
                .code,
            "trusted_signer_invalid"
        );
    }

    #[test]
    fn trusted_signer_requires_full_algorithm_coverage_for_verification() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let mut store = TrustedSignerStore::open(directory.path().join("trusted"))
            .expect("open trust store");
        store
            .add(
                test_signer("trusted-person-5", &[4u8; 32]),
                "Contact".to_owned(),
            )
            .expect("add signer");
        assert!(store
            .expected_signer(
                "trusted-person-5",
                &["classic:ed25519".to_owned(), "pq:ml-dsa-87".to_owned()]
            )
            .is_none());
        assert!(store
            .expected_signer("trusted-person-5", &["classic:ed25519".to_owned()])
            .is_some());
    }

    #[test]
    fn removing_trust_does_not_require_or_remove_an_account() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let root = directory.path().join("trusted");
        let mut store = TrustedSignerStore::open(root.clone()).expect("open trust store");
        store
            .add(
                test_signer("trusted-person-6", &[5u8; 32]),
                "Contact".to_owned(),
            )
            .expect("add signer");
        store.remove("trusted-person-6").expect("remove trust");
        assert!(store.list().is_empty());
        assert!(TrustedSignerStore::open(root)
            .expect("reopen trust store")
            .list()
            .is_empty());
    }
}

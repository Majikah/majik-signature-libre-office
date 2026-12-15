use std::{
    collections::BTreeMap,
    fs::{self, File},
    io::{Read, Write},
    path::{Path, PathBuf},
};

use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine as _};
use directories::ProjectDirs;
use majik_key::{KeyId, MajikKey};
use serde_json::{json, Value};
use tempfile::NamedTempFile;
use zeroize::Zeroizing;

use crate::{trust::TrustedSignerStore, BridgeError};
use majik_signature::{MajikSignature, SignatureHandlerRegistry};

const MAX_ACCOUNT_JSON_BYTES: usize = 5 * 1024 * 1024;
const REQUIRED_SIGNING_KEYS: [KeyId; 2] = [KeyId::Ed25519, KeyId::MlDsa87];

/// Owns locked-at-rest account snapshots and in-memory Majik Key objects for one bridge process.
pub(crate) struct AccountStore {
    root: PathBuf,
    accounts: BTreeMap<String, MajikKey>,
    selected: Option<String>,
    trusted_signers: TrustedSignerStore,
}

impl AccountStore {
    /// Opens the default per-user data directory and loads all valid encrypted account files.
    pub(crate) fn load_default() -> Result<Self, BridgeError> {
        let project_dirs = ProjectDirs::from("com", "Majikah", "MajikSignatureLibreOffice")
            .ok_or_else(|| {
                BridgeError::new(
                    "storage_unavailable",
                    "The operating system did not provide a user-local data directory.",
                )
            })?;
        Self::open(project_dirs.data_local_dir().join("accounts"))
    }

    /// Opens a specific account directory. Exposed internally for isolated tests.
    fn open(root: PathBuf) -> Result<Self, BridgeError> {
        create_private_directory(&root)?;
        let entries = fs::read_dir(&root).map_err(|_| {
            BridgeError::new(
                "storage_unavailable",
                "The local encrypted account directory could not be read.",
            )
        })?;

        let mut accounts = BTreeMap::new();
        for entry in entries {
            let entry = entry.map_err(|_| {
                BridgeError::new(
                    "storage_unavailable",
                    "A local account directory entry could not be inspected.",
                )
            })?;
            let file_type = entry.file_type().map_err(|_| {
                BridgeError::new(
                    "storage_unavailable",
                    "A local account file type could not be inspected.",
                )
            })?;

            // Never follow symlinks or load directories as account files.
            if !file_type.is_file()
                || entry
                    .path()
                    .extension()
                    .and_then(|extension| extension.to_str())
                    != Some("json")
            {
                continue;
            }

            let file = File::open(entry.path()).map_err(|_| {
                BridgeError::new(
                    "account_storage_read_failed",
                    "A local encrypted account file could not be opened.",
                )
            })?;
            let mut bytes = Zeroizing::new(Vec::new());
            file.take((MAX_ACCOUNT_JSON_BYTES + 1) as u64)
                .read_to_end(&mut bytes)
                .map_err(|_| {
                    BridgeError::new(
                        "account_storage_read_failed",
                        "A local encrypted account file could not be read.",
                    )
                })?;

            if bytes.len() > MAX_ACCOUNT_JSON_BYTES {
                return Err(BridgeError::new(
                    "account_storage_invalid",
                    "A local account file exceeds the 5 MiB safety limit.",
                ));
            }

            let text = std::str::from_utf8(&bytes).map_err(|_| {
                BridgeError::new(
                    "account_storage_invalid",
                    "A local encrypted account file is not valid UTF-8.",
                )
            })?;
            let mut account = MajikKey::from_json_str(text).map_err(|_| {
                BridgeError::new(
                    "account_storage_invalid",
                    "A local account file failed Majik Key validation and was not loaded.",
                )
            })?;
            account.lock();

            let fingerprint = account.fingerprint().to_string();
            if accounts.insert(fingerprint, account).is_some() {
                return Err(BridgeError::new(
                    "account_storage_invalid",
                    "The local account directory contains duplicate account identities.",
                ));
            }
        }

        let trusted_signers = TrustedSignerStore::open(root.join("trusted-signers"))?;
        Ok(Self {
            root,
            accounts,
            selected: None,
            trusted_signers,
        })
    }

    /// Persists a passphrase-encrypted account snapshot and adds its in-memory account.
    pub(crate) fn insert(&mut self, account: MajikKey) -> Result<Value, BridgeError> {
        let fingerprint = account.fingerprint().to_string();
        if self.accounts.contains_key(&fingerprint) {
            return Err(BridgeError::new(
                "account_already_exists",
                "An account with this fingerprint is already present locally. It was not overwritten.",
            ));
        }

        self.persist(&account)?;
        let summary = account_summary(&account);
        self.accounts.insert(fingerprint.clone(), account);
        if self.selected.is_none() {
            self.selected = Some(fingerprint);
        }
        Ok(summary)
    }

    fn persist(&self, account: &MajikKey) -> Result<(), BridgeError> {
        // This is the safe serializer: secret key slots remain passphrase-encrypted.
        let contents = Zeroizing::new(account.to_json_string(true).map_err(|_| {
            BridgeError::new(
                "account_storage_write_failed",
                "The encrypted account snapshot could not be serialized.",
            )
        })?);
        let destination = self.account_path(account.fingerprint());
        if destination.exists() {
            return Err(BridgeError::new(
                "account_already_exists",
                "An encrypted account file already exists for this fingerprint.",
            ));
        }

        let mut temporary = NamedTempFile::new_in(&self.root).map_err(|_| {
            BridgeError::new(
                "account_storage_write_failed",
                "A temporary encrypted account file could not be created.",
            )
        })?;
        set_owner_only_file_permissions(temporary.path())?;
        temporary
            .write_all(contents.as_bytes())
            .and_then(|_| temporary.as_file().sync_all())
            .map_err(|_| {
                BridgeError::new(
                    "account_storage_write_failed",
                    "The encrypted account snapshot could not be written safely.",
                )
            })?;
        temporary.persist_noclobber(&destination).map_err(|_| {
            BridgeError::new(
                "account_storage_write_failed",
                "The encrypted account snapshot could not be committed without replacing an existing file.",
            )
        })?;
        Ok(())
    }

    /// Returns non-secret summaries of every locally stored account.
    pub(crate) fn list(&self) -> Vec<Value> {
        self.accounts
            .iter()
            .map(|(fingerprint, account)| {
                let mut summary = account_summary(account);
                if let Value::Object(ref mut fields) = summary {
                    fields.insert(
                        "selected".to_string(),
                        Value::Bool(self.selected.as_deref() == Some(fingerprint.as_str())),
                    );
                }
                summary
            })
            .collect()
    }

    /// Returns the directory containing passphrase-encrypted account JSON snapshots.
    pub(crate) fn storage_directory(&self) -> &Path {
        &self.root
    }

    pub(crate) fn selected_fingerprint(&self) -> Option<&str> {
        self.selected.as_deref()
    }

    /// Selects a known local account without unlocking it.
    pub(crate) fn select(&mut self, fingerprint: &str) -> Result<Value, BridgeError> {
        let account = self.accounts.get(fingerprint).ok_or_else(|| {
            BridgeError::new(
                "account_not_found",
                "The requested local account was not found.",
            )
        })?;
        self.selected = Some(fingerprint.to_string());
        Ok(account_summary(account))
    }

    /// Reports non-secret key availability and default-hybrid signing readiness.
    pub(crate) fn readiness(&self, fingerprint: Option<&str>) -> Result<Value, BridgeError> {
        let fingerprint = fingerprint.or(self.selected.as_deref()).ok_or_else(|| {
            BridgeError::new(
                "no_account_selected",
                "Select a local Majik Key account before checking signing readiness.",
            )
        })?;
        let account = self.accounts.get(fingerprint).ok_or_else(|| {
            BridgeError::new(
                "account_not_found",
                "The requested local account was not found.",
            )
        })?;
        Ok(account_summary(account))
    }

    /// Unlocks an account in memory using the passphrase already protecting that account.
    pub(crate) fn unlock(
        &mut self,
        fingerprint: &str,
        passphrase: &str,
    ) -> Result<Value, BridgeError> {
        let account = self.accounts.get_mut(fingerprint).ok_or_else(|| {
            BridgeError::new(
                "account_not_found",
                "The requested local account was not found.",
            )
        })?;
        if account.is_locked() {
            account.unlock(passphrase).map_err(|_| {
                BridgeError::new(
                    "unlock_failed",
                    "The account could not be unlocked. Check the existing account passphrase.",
                )
            })?;
        }
        Ok(account_summary(account))
    }

    /// Locks an account and purges its store-owned decrypted secret material.
    pub(crate) fn lock(&mut self, fingerprint: &str) -> Result<Value, BridgeError> {
        let account = self.accounts.get_mut(fingerprint).ok_or_else(|| {
            BridgeError::new(
                "account_not_found",
                "The requested local account was not found.",
            )
        })?;
        account.lock();
        Ok(account_summary(account))
    }

    /// Signs a saved local document using the currently selected, unlocked hybrid-ready account.
    pub(crate) fn sign_document_detached(&self, source_path: &str) -> Result<Value, BridgeError> {
        let fingerprint = self.selected.as_deref().ok_or_else(|| {
            BridgeError::new(
                "no_account_selected",
                "Select a local Majik Key account before signing a document.",
            )
        })?;
        let account = self.accounts.get(fingerprint).ok_or_else(|| {
            BridgeError::new(
                "account_not_found",
                "The selected local Majik Key account could not be found.",
            )
        })?;
        if account.is_locked() {
            return Err(BridgeError::new(
                "account_locked",
                "Unlock the selected Majik Key account before signing a document.",
            ));
        }
        if !account
            .missing_keys(Some(&REQUIRED_SIGNING_KEYS))
            .is_empty()
        {
            return Err(BridgeError::new(
                "signing_keys_missing",
                "The selected account does not contain both Ed25519 and ML-DSA-87 private keys.",
            ));
        }

        crate::document::sign_document_detached(source_path, account)
    }

    /// Explicitly pins all supported signature public keys from a local account, including when locked.
    pub(crate) fn trust_signer_from_account(
        &mut self,
        fingerprint: &str,
    ) -> Result<Value, BridgeError> {
        let account = self.accounts.get(fingerprint).ok_or_else(|| {
            BridgeError::new(
                "account_not_found",
                "The requested local Majik Key account was not found.",
            )
        })?;
        let available = account.available_keys(None);
        let algorithms = SignatureHandlerRegistry::list()
            .iter()
            .filter(|algorithm| available.iter().any(|key| key.as_str() == algorithm.id))
            .map(|algorithm| algorithm.id.to_owned())
            .collect::<Vec<_>>();
        if algorithms.is_empty() {
            return Err(BridgeError::new(
                "trusted_signer_keys_missing",
                "This account does not contain any signing public keys supported by the current Signature SDK.",
            ));
        }
        let signer = MajikSignature::expected_signer_from_key_with_algorithms(account, &algorithms)
            .map_err(|_| {
                BridgeError::new(
                    "trusted_signer_keys_unavailable",
                    "The account's supported signing public keys could not be read safely.",
                )
            })?;
        self.trusted_signers.add(signer, account.label().to_owned())
    }

    /// List independently approved trusted signers without exposing their public-key bytes.
    pub(crate) fn trusted_signers_list(&self) -> Vec<Value> {
        self.trusted_signers.list()
    }

    /// Remove a pinned signer. This operation does not modify the corresponding local account.
    pub(crate) fn untrust_signer(&mut self, signer_id: &str) -> Result<(), BridgeError> {
        self.trusted_signers.remove(signer_id)
    }

    /// Verify using the selected account and every explicitly pinned public signer descriptor.
    pub(crate) fn verify_document_detached(
        &self,
        source_path: &str,
        sidecar_path: Option<&str>,
    ) -> Result<Value, BridgeError> {
        let trusted_key = self
            .selected
            .as_deref()
            .and_then(|fingerprint| self.accounts.get(fingerprint));
        let trusted_signers = self.trusted_signers.descriptors();
        match sidecar_path {
            Some(selected_path) => crate::document::verify_document_detached_with_sidecar(
                source_path,
                selected_path,
                trusted_key,
                &trusted_signers,
            ),
            None => crate::document::verify_document_detached(
                source_path,
                trusted_key,
                &trusted_signers,
            ),
        }
    }

    /// Verify historical document files against the adjacent or explicitly selected sidecar.
    pub(crate) fn verify_document_revision_history(
        &self,
        source_path: &str,
        revision_paths: &[String],
        sidecar_path: Option<&str>,
    ) -> Result<Value, BridgeError> {
        let trusted_key = self
            .selected
            .as_deref()
            .and_then(|fingerprint| self.accounts.get(fingerprint));
        let trusted_signers = self.trusted_signers.descriptors();
        match sidecar_path {
            Some(selected_path) => crate::document::verify_document_revision_history_with_sidecar(
                source_path,
                selected_path,
                revision_paths,
                trusted_key,
                &trusted_signers,
            ),
            None => crate::document::verify_document_revision_history(
                source_path,
                revision_paths,
                trusted_key,
                &trusted_signers,
            ),
        }
    }

    /// Exports only passphrase-encrypted account JSON or a portable encrypted MJKKEY container.
    pub(crate) fn export(&mut self, fingerprint: &str, format: &str) -> Result<Value, BridgeError> {
        let account = self.accounts.get_mut(fingerprint).ok_or_else(|| {
            BridgeError::new(
                "account_not_found",
                "The requested local account was not found.",
            )
        })?;

        match format {
            "json" => {
                let contents = Zeroizing::new(account.to_json_string(true).map_err(|_| {
                    BridgeError::new(
                        "account_export_failed",
                        "The encrypted account JSON could not be serialized.",
                    )
                })?);
                Ok(json!({
                    "format": "application/json",
                    "data": contents.as_str(),
                    "locked_after_export": account.is_locked()
                }))
            }
            "mjkkey" => {
                // The upstream MJKKEY serializer locks the source account before export.
                let bytes = Zeroizing::new(account.to_mjkkey().map_err(|_| {
                    BridgeError::new(
                        "account_export_failed",
                        "The encrypted MJKKEY container could not be created.",
                    )
                })?);
                Ok(json!({
                    "format": "application/vnd.majikah.mjkkey",
                    "data_base64": base64::engine::general_purpose::STANDARD.encode(&*bytes),
                    "locked_after_export": account.is_locked()
                }))
            }
            _ => Err(BridgeError::new(
                "unsupported_export_format",
                "Only encrypted account JSON and MJKKEY export are supported.",
            )),
        }
    }

    /// Removes a local encrypted account file. This does not claim forensic erasure.
    pub(crate) fn remove(&mut self, fingerprint: &str) -> Result<(), BridgeError> {
        self.accounts
            .get_mut(fingerprint)
            .ok_or_else(|| {
                BridgeError::new(
                    "account_not_found",
                    "The requested local account was not found.",
                )
            })?
            .lock();

        fs::remove_file(self.account_path(fingerprint)).map_err(|_| {
            BridgeError::new(
                "account_storage_remove_failed",
                "The encrypted account file could not be removed from local storage.",
            )
        })?;
        self.accounts.remove(fingerprint);
        if self.selected.as_deref() == Some(fingerprint) {
            self.selected = None;
        }
        Ok(())
    }

    /// Locks every account before a normal bridge shutdown.
    pub(crate) fn lock_all(&mut self) {
        for account in self.accounts.values_mut() {
            account.lock();
        }
    }

    fn account_path(&self, fingerprint: &str) -> PathBuf {
        // Avoid using user-controlled labels or raw account identifiers as file paths.
        let encoded = URL_SAFE_NO_PAD.encode(fingerprint.as_bytes());
        self.root.join(format!("{encoded}.json"))
    }
}

impl Drop for AccountStore {
    /// Ensure in-memory private key material is locked even on an unexpected early return.
    fn drop(&mut self) {
        self.lock_all();
    }
}

fn account_summary(account: &MajikKey) -> Value {
    let available = account
        .available_keys(None)
        .iter()
        .map(KeyId::as_str)
        .collect::<Vec<_>>();
    let missing = account
        .missing_keys(Some(&REQUIRED_SIGNING_KEYS))
        .iter()
        .map(KeyId::as_str)
        .collect::<Vec<_>>();

    json!({
        "id": account.id(),
        "fingerprint": account.fingerprint(),
        "label": account.label(),
        "locked": account.is_locked(),
        "argon2id": account.is_argon2id(),
        "core_complete": account.is_core_complete(),
        "available_keys": available,
        "required_hybrid_signing_keys": REQUIRED_SIGNING_KEYS.iter().map(KeyId::as_str).collect::<Vec<_>>(),
        "missing_hybrid_signing_keys": missing,
        "can_sign_with_default_hybrid_profile": account.is_unlocked() && missing.is_empty()
    })
}

fn create_private_directory(path: &Path) -> Result<(), BridgeError> {
    fs::create_dir_all(path).map_err(|_| {
        BridgeError::new(
            "storage_unavailable",
            "The local encrypted account directory could not be created.",
        )
    })?;

    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o700)).map_err(|_| {
            BridgeError::new(
                "storage_unavailable",
                "The local account directory permissions could not be restricted.",
            )
        })?;
    }

    Ok(())
}

fn set_owner_only_file_permissions(path: &Path) -> Result<(), BridgeError> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o600)).map_err(|_| {
            BridgeError::new(
                "account_storage_write_failed",
                "Owner-only permissions could not be applied to the encrypted account file.",
            )
        })?;
    }
    #[cfg(not(unix))]
    let _ = path;

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn account_store_starts_empty_and_does_not_select_an_account() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        assert!(store.list().is_empty());
        assert!(store.selected_fingerprint().is_none());
    }

    #[test]
    fn account_file_name_does_not_use_raw_fingerprint_as_a_path() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        let path = store.account_path("../unexpected/../fingerprint");
        assert_eq!(path.parent(), Some(directory.path()));
        assert!(path
            .file_name()
            .unwrap()
            .to_string_lossy()
            .ends_with(".json"));
    }
}

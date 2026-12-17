use std::{
    collections::{BTreeMap, BTreeSet},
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

use crate::{contacts::ContactStore, BridgeError};
use majik_signature::{protocol::v2::ExpectedSignerV2, MajikSignature};

const MAX_ACCOUNT_JSON_BYTES: usize = 5 * 1024 * 1024;
const MAX_ACCOUNT_FILE_BYTES: usize = 32 * 1024 * 1024;
const REQUIRED_SIGNING_KEYS: [KeyId; 2] = [KeyId::Ed25519, KeyId::MlDsa87];
const MAX_UNLOCK_ATTEMPTS: u8 = 25;

/// Owns locked-at-rest account snapshots and in-memory Majik Key objects for one bridge process.
pub(crate) struct AccountStore {
    root: PathBuf,
    accounts: BTreeMap<String, MajikKey>,
    selected: Option<String>,
    /// Failed passphrase attempts are kept only for this bridge/LibreOffice session.
    failed_unlock_attempts: BTreeMap<String, u8>,
    contacts: ContactStore,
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

        let mut paths = Vec::new();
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
            if !file_type.is_file() {
                continue;
            }
            let path = entry.path();
            let extension = path
                .extension()
                .and_then(|extension| extension.to_str())
                .unwrap_or_default();
            if extension.eq_ignore_ascii_case("mjkkey") || extension.eq_ignore_ascii_case("json") {
                paths.push(path);
            }
        }

        // Prefer the new binary vault when a previous interrupted migration left
        // both formats for the same identity. The legacy JSON is then ignored.
        paths.sort_by(|left, right| {
            let rank = |path: &Path| {
                if path
                    .extension()
                    .and_then(|value| value.to_str())
                    .is_some_and(|value| value.eq_ignore_ascii_case("mjkkey"))
                {
                    0
                } else {
                    1
                }
            };
            rank(left).cmp(&rank(right)).then_with(|| left.cmp(right))
        });

        let mut accounts = BTreeMap::new();
        let mut legacy_files = Vec::new();
        let mut redundant_legacy_files = Vec::new();
        for path in paths {
            let is_mjkkey = path
                .extension()
                .and_then(|extension| extension.to_str())
                .is_some_and(|extension| extension.eq_ignore_ascii_case("mjkkey"));
            let maximum_bytes = if is_mjkkey {
                MAX_ACCOUNT_FILE_BYTES
            } else {
                MAX_ACCOUNT_JSON_BYTES
            };
            let file = File::open(&path).map_err(|_| {
                BridgeError::new(
                    "account_storage_read_failed",
                    "A local encrypted account file could not be opened.",
                )
            })?;
            let mut bytes = Zeroizing::new(Vec::new());
            file.take((maximum_bytes + 1) as u64)
                .read_to_end(&mut bytes)
                .map_err(|_| {
                    BridgeError::new(
                        "account_storage_read_failed",
                        "A local encrypted account file could not be read.",
                    )
                })?;

            if bytes.len() > maximum_bytes {
                return Err(BridgeError::new(
                    "account_storage_invalid",
                    "A local encrypted account file exceeds its format safety limit.",
                ));
            }

            let mut account = if is_mjkkey {
                MajikKey::from_mjkkey(&bytes).map_err(|_| {
                    BridgeError::new(
                        "account_storage_invalid",
                        "A local MJKKEY account file failed validation and was not loaded.",
                    )
                })?
            } else {
                let text = std::str::from_utf8(&bytes).map_err(|_| {
                    BridgeError::new(
                        "account_storage_invalid",
                        "A legacy encrypted account JSON file is not valid UTF-8.",
                    )
                })?;
                MajikKey::from_json_str(text).map_err(|_| {
                    BridgeError::new(
                        "account_storage_invalid",
                        "A legacy local account JSON file failed Majik Key validation.",
                    )
                })?
            };
            account.lock();

            let fingerprint = account.fingerprint().to_string();
            if accounts.contains_key(&fingerprint) {
                if is_mjkkey {
                    return Err(BridgeError::new(
                        "account_storage_invalid",
                        "The local account directory contains duplicate MJKKEY identities.",
                    ));
                }
                redundant_legacy_files.push(path);
                continue;
            }
            if !is_mjkkey {
                legacy_files.push((fingerprint.clone(), path));
            }
            accounts.insert(fingerprint, account);
        }

        let contacts = ContactStore::open(root.join("contacts"))?;
        let store = Self {
            root,
            accounts,
            selected: None,
            failed_unlock_attempts: BTreeMap::new(),
            contacts,
        };

        // Migrate supported legacy encrypted JSON records to the binary vault
        // format. Write and fsync the new file first; delete JSON only after the
        // MJKKEY file has been committed successfully.
        for (fingerprint, legacy_path) in legacy_files {
            if let Some(account) = store.accounts.get(&fingerprint) {
                store.persist(account)?;
                fs::remove_file(&legacy_path).map_err(|_| {
                    BridgeError::new(
                        "account_storage_migration_failed",
                        "The account was saved as MJKKEY, but its old JSON file could not be removed.",
                    )
                })?;
            }
        }
        for legacy_path in redundant_legacy_files {
            fs::remove_file(&legacy_path).map_err(|_| {
                BridgeError::new(
                    "account_storage_migration_failed",
                    "A redundant legacy JSON account file could not be removed after its MJKKEY replacement was validated.",
                )
            })?;
        }

        Ok(store)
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
        Self::persist_to(&self.root, account, false)
    }

    fn persist_replace(&self, account: &MajikKey) -> Result<(), BridgeError> {
        Self::persist_to(&self.root, account, true)
    }

    fn persist_to(
        root: &Path,
        account: &MajikKey,
        replace_existing: bool,
    ) -> Result<(), BridgeError> {
        // Convert an encrypted JSON snapshot through the canonical MJKKEY codec.
        // Parse into a temporary locked object so serializing the at-rest file
        // cannot change the caller's live lock/unlock state.
        let json = Zeroizing::new(account.to_json_string(true).map_err(|_| {
            BridgeError::new(
                "account_storage_write_failed",
                "The encrypted account snapshot could not be serialized.",
            )
        })?);
        let mut snapshot = MajikKey::from_json_str(json.as_str()).map_err(|_| {
            BridgeError::new(
                "account_storage_write_failed",
                "The encrypted account snapshot could not be validated for MJKKEY storage.",
            )
        })?;
        let contents = Zeroizing::new(snapshot.to_mjkkey().map_err(|_| {
            BridgeError::new(
                "account_storage_write_failed",
                "The encrypted MJKKEY account container could not be serialized.",
            )
        })?);
        if contents.len() > MAX_ACCOUNT_FILE_BYTES {
            return Err(BridgeError::new(
                "account_storage_write_failed",
                "The encrypted MJKKEY account exceeds the local storage size limit.",
            ));
        }

        let destination = root.join(account_file_name(account.fingerprint(), "mjkkey"));
        if destination.exists() && !replace_existing {
            return Err(BridgeError::new(
                "account_already_exists",
                "An encrypted account file already exists for this fingerprint.",
            ));
        }

        let mut temporary = NamedTempFile::new_in(root).map_err(|_| {
            BridgeError::new(
                "account_storage_write_failed",
                "A temporary encrypted account file could not be created.",
            )
        })?;
        set_owner_only_file_permissions(temporary.path())?;
        temporary
            .write_all(&contents)
            .and_then(|_| temporary.as_file().sync_all())
            .map_err(|_| {
                BridgeError::new(
                    "account_storage_write_failed",
                    "The encrypted MJKKEY account file could not be written safely.",
                )
            })?;
        if replace_existing {
            // tempfile::persist performs an atomic target replacement where the
            // platform supports it and preserves the old destination on failure.
            temporary.persist(&destination).map_err(|_| {
                BridgeError::new(
                    "account_storage_write_failed",
                    "The updated encrypted MJKKEY account could not atomically replace its previous version.",
                )
            })?;
        } else {
            temporary.persist_noclobber(&destination).map_err(|_| {
                BridgeError::new(
                    "account_storage_write_failed",
                    "The encrypted MJKKEY account file could not be committed without replacing an existing file.",
                )
            })?;
        }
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
        if !self.accounts.contains_key(fingerprint) {
            return Err(BridgeError::new(
                "account_not_found",
                "The requested local account was not found.",
            ));
        }

        let failed_attempts = self
            .failed_unlock_attempts
            .get(fingerprint)
            .copied()
            .unwrap_or(0);
        if failed_attempts >= MAX_UNLOCK_ATTEMPTS {
            return Err(BridgeError::new(
                "unlock_attempts_exhausted",
                "This key has reached 25 incorrect passphrase attempts and is locked for the remainder of this LibreOffice session. Restart LibreOffice to begin a new session.",
            ));
        }

        let unlock_failed = {
            let account = self
                .accounts
                .get_mut(fingerprint)
                .expect("account existence checked above");
            account.is_locked() && account.unlock(passphrase).is_err()
        };

        if unlock_failed {
            let attempts = self
                .failed_unlock_attempts
                .entry(fingerprint.to_owned())
                .or_default();
            *attempts = attempts.saturating_add(1);
            let remaining = MAX_UNLOCK_ATTEMPTS.saturating_sub(*attempts);
            let message = if remaining == 0 {
                format!(
                    "Wrong passphrase. Attempt {} of {}. This key is now locked for the remainder of this LibreOffice session.",
                    attempts, MAX_UNLOCK_ATTEMPTS
                )
            } else {
                format!(
                    "Wrong passphrase. Attempt {} of {}; {} attempt(s) remaining in this LibreOffice session.",
                    attempts, MAX_UNLOCK_ATTEMPTS, remaining
                )
            };
            return Err(BridgeError::new("unlock_failed", message));
        }

        // A successful unlock clears this account's session-only failure counter.
        self.failed_unlock_attempts.remove(fingerprint);
        let account = self
            .accounts
            .get(fingerprint)
            .expect("account remains present after unlock");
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

    /// Sign a saved local file using the selected unlocked account and explicit contact allowlist.
    pub(crate) fn sign_document_detached(
        &self,
        source_path: &str,
        overwrite_sidecar: bool,
        expected_contact_ids: &[String],
        valid_until: Option<&str>,
        existing_sidecar_path: Option<&str>,
    ) -> Result<Value, BridgeError> {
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

        if existing_sidecar_path.is_some() && !expected_contact_ids.is_empty() {
            return Err(BridgeError::new(
                "expected_signers_already_set",
                "Expected signers are fixed by the issuer's existing envelope and cannot be changed when appending a signature.",
            ));
        }
        if expected_contact_ids.len() > 31 {
            return Err(BridgeError::new(
                "expected_signer_limit",
                "Choose no more than 31 additional contacts. The issuer occupies one of the 32 signer slots.",
            ));
        }

        let mut seen = BTreeSet::new();
        let mut expected_signers = Vec::with_capacity(expected_contact_ids.len() + 1);
        if !expected_contact_ids.is_empty() {
            // V2 issuer-authenticated allowlists must include the issuer descriptor
            // as well as the additional expected contacts.
            let issuer_signer = MajikSignature::expected_signer_from_key_with_algorithms(
                account,
                &["classic:ed25519".to_owned(), "pq:ml-dsa-87".to_owned()],
            )
            .map_err(|_| {
                BridgeError::new(
                    "signing_keys_missing",
                    "The selected account could not produce the default hybrid issuer descriptor.",
                )
            })?;
            expected_signers.push(issuer_signer);
        }
        for contact_id in expected_contact_ids {
            let contact_id = contact_id.trim();
            if contact_id.is_empty() || !seen.insert(contact_id.to_owned()) {
                return Err(BridgeError::new(
                    "expected_signer_selection_invalid",
                    "Expected signer contacts must be selected once each.",
                ));
            }
            self.contacts
                .validate_not_self(contact_id, &self.accounts)?;
            let mut signer = self.contacts.expected_signer(contact_id)?;
            // The envelope policy uses the issuer's default hybrid signing profile.
            // Limit each expected-signer descriptor to precisely those algorithms so
            // imported contacts with additional supported keys still match correctly.
            signer
                .keys
                .retain(|key| key.id == "classic:ed25519" || key.id == "pq:ml-dsa-87");
            let has_ed25519 = signer.keys.iter().any(|key| key.id == "classic:ed25519");
            let has_ml_dsa_87 = signer.keys.iter().any(|key| key.id == "pq:ml-dsa-87");
            if !has_ed25519 || !has_ml_dsa_87 {
                return Err(BridgeError::new(
                    "expected_signer_profile_missing",
                    "Every expected signer must have both Ed25519 and ML-DSA-87 public keys for the default hybrid signing profile.",
                ));
            }
            expected_signers.push(signer);
        }

        crate::document::sign_document_detached_with_options(
            source_path,
            account,
            overwrite_sidecar,
            &expected_signers,
            valid_until,
            existing_sidecar_path,
        )
    }

    /// Inspect a detached signature envelope's issuer, signers, and seal readiness.
    pub(crate) fn inspect_document_detached(
        &self,
        sidecar_path: &str,
    ) -> Result<Value, BridgeError> {
        crate::document::inspect_detached_sidecar(sidecar_path)
    }

    /// Seal a detached signature using the selected account's issuer identity.
    pub(crate) fn seal_document_detached(
        &self,
        sidecar_path: &str,
        output_directory: Option<&str>,
        overwrite_output: bool,
    ) -> Result<Value, BridgeError> {
        let fingerprint = self.selected.as_deref().ok_or_else(|| {
            BridgeError::new(
                "no_account_selected",
                "Select the Majik Key account that issued this signature before sealing.",
            )
        })?;
        let account = self.accounts.get(fingerprint).ok_or_else(|| {
            BridgeError::new(
                "account_not_found",
                "The selected Majik Key account could not be found.",
            )
        })?;
        crate::document::seal_document_detached(
            sidecar_path,
            account.fingerprint(),
            output_directory,
            overwrite_output,
        )
    }

    /// Import a Majik Contact or contact-card JSON record as an independent trusted signer.
    pub(crate) fn import_contact(&mut self, bytes: &[u8]) -> Result<Value, BridgeError> {
        self.contacts.import(bytes, &self.accounts)
    }

    /// List saved trusted contacts without exposing their public-key bytes.
    pub(crate) fn contacts_list(&self) -> Vec<Value> {
        self.contacts
            .list()
            .into_iter()
            .filter_map(|summary| {
                let id = summary.get("id")?.as_str()?;
                self.contacts
                    .validate_not_self(id, &self.accounts)
                    .ok()
                    .map(|_| summary)
            })
            .collect()
    }

    /// Search public-key material without returning the keys to the Python UI.
    pub(crate) fn contacts_search_public_keys(&self, query: &str) -> Vec<String> {
        self.contacts
            .search_public_keys(query)
            .into_iter()
            .filter(|id| self.contacts.validate_not_self(id, &self.accounts).is_ok())
            .collect()
    }

    /// Export one normalized Majik Contact record as JSON.
    pub(crate) fn export_contact(&self, id: &str) -> Result<String, BridgeError> {
        self.contacts.export(id)
    }

    /// Remove one trusted contact without modifying its corresponding local account.
    pub(crate) fn remove_contact(&mut self, id: &str) -> Result<(), BridgeError> {
        self.contacts.remove(id)
    }

    /// Resolve exactly one verification identity. No other local or saved identity
    /// participates in the selected verification mode.
    fn verification_sources(
        &self,
        verification_mode: &str,
        account_fingerprint: Option<&str>,
        contact_id: Option<&str>,
    ) -> Result<(Option<&MajikKey>, Vec<ExpectedSignerV2>), BridgeError> {
        match verification_mode {
            "tofu" => Ok((None, Vec::new())),
            "account" => {
                let fingerprint = account_fingerprint.or(self.selected.as_deref()).ok_or_else(|| {
                    BridgeError::new(
                        "verify_account_required",
                        "Select a local Majik Key account before verifying in self-account mode.",
                    )
                })?;
                let account = self.accounts.get(fingerprint).ok_or_else(|| {
                    BridgeError::new(
                        "account_not_found",
                        "The selected Majik Key account is not available locally. Open Manage Keys to import or create an account.",
                    )
                })?;
                Ok((Some(account), Vec::new()))
            }
            "contact" => {
                let id = contact_id.ok_or_else(|| {
                    BridgeError::new(
                        "verify_contact_required",
                        "Select a trusted signer contact before verifying in contact mode.",
                    )
                })?;
                self.contacts.validate_not_self(id, &self.accounts)?;
                let signer = self.contacts.expected_signer(id)?;
                Ok((None, vec![signer]))
            }
            _ => Err(BridgeError::new(
                "verify_mode_invalid",
                "Choose TOFU, a local Majik Key account, or a trusted signer contact as the verification mode.",
            )),
        }
    }

    /// Verify using only the identity selected in the verification panel.
    pub(crate) fn verify_document_detached(
        &self,
        source_path: &str,
        sidecar_path: Option<&str>,
        verification_mode: &str,
        account_fingerprint: Option<&str>,
        contact_id: Option<&str>,
    ) -> Result<Value, BridgeError> {
        let (trusted_key, trusted_signers) =
            self.verification_sources(verification_mode, account_fingerprint, contact_id)?;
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

    /// Verify historical document files using the same explicitly selected identity.
    pub(crate) fn verify_document_revision_history(
        &self,
        source_path: &str,
        revision_paths: &[String],
        sidecar_path: Option<&str>,
        verification_mode: &str,
        account_fingerprint: Option<&str>,
        contact_id: Option<&str>,
    ) -> Result<Value, BridgeError> {
        let (trusted_key, trusted_signers) =
            self.verification_sources(verification_mode, account_fingerprint, contact_id)?;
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

    /// Rename an account without unlocking it and persist the updated binary vault.
    pub(crate) fn rename(&mut self, fingerprint: &str, label: &str) -> Result<Value, BridgeError> {
        if label.trim().is_empty() || label.chars().count() > 256 {
            return Err(BridgeError::new(
                "invalid_account_label",
                "Key names must contain at least one non-whitespace character and no more than 256 characters.",
            ));
        }
        let previous_label = {
            let account = self.accounts.get_mut(fingerprint).ok_or_else(|| {
                BridgeError::new(
                    "account_not_found",
                    "The requested local account was not found.",
                )
            })?;
            let previous = account.label().to_owned();
            account.update_label(label).map_err(|_| {
                BridgeError::new(
                    "invalid_account_label",
                    "The key name is invalid or exceeds the 256-character limit.",
                )
            })?;
            previous
        };

        let persistence = {
            let account = self
                .accounts
                .get(fingerprint)
                .expect("account checked above");
            self.persist_replace(account)
        };
        if let Err(error) = persistence {
            if let Some(account) = self.accounts.get_mut(fingerprint) {
                let _ = account.update_label(&previous_label);
            }
            return Err(error);
        }

        Ok(account_summary(
            self.accounts
                .get(fingerprint)
                .expect("account remains present"),
        ))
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

        let binary_path = self.account_path(fingerprint);
        let legacy_path = self.legacy_account_path(fingerprint);
        let mut removed = false;
        for path in [binary_path, legacy_path] {
            if path.exists() {
                fs::remove_file(path).map_err(|_| {
                    BridgeError::new(
                        "account_storage_remove_failed",
                        "The encrypted account file could not be removed from local storage.",
                    )
                })?;
                removed = true;
            }
        }
        if !removed {
            return Err(BridgeError::new(
                "account_storage_remove_failed",
                "The encrypted account file could not be found in local storage.",
            ));
        }
        self.accounts.remove(fingerprint);
        // Preserve the failure counter even if the account is removed and later
        // re-imported in this process. Only a fresh bridge session resets it.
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
        self.root.join(account_file_name(fingerprint, "mjkkey"))
    }

    fn legacy_account_path(&self, fingerprint: &str) -> PathBuf {
        self.root.join(account_file_name(fingerprint, "json"))
    }
}

fn account_file_name(fingerprint: &str, extension: &str) -> String {
    // Avoid using user-controlled labels or raw account identifiers as file paths.
    let encoded = URL_SAFE_NO_PAD.encode(fingerprint.as_bytes());
    format!("{encoded}.{extension}")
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
    use majik_key::MajikKeyCreateOptions;

    #[test]
    fn account_store_starts_empty_and_does_not_select_an_account() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        assert!(store.list().is_empty());
        assert!(store.selected_fingerprint().is_none());
    }

    #[test]
    fn encrypted_json_migrates_to_mjkkey_without_changing_live_unlock_state() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let phrase = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about";
        let account = MajikKey::create(
            phrase,
            "test passphrase",
            Some("Original label"),
            &MajikKeyCreateOptions::default(),
        )
        .expect("create test account");
        let fingerprint = account.fingerprint().to_string();
        let legacy_json = account
            .to_json_string(true)
            .expect("serialize encrypted legacy account");

        let mut store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        let summary = store.insert(account).expect("insert account");
        assert_eq!(
            summary["locked"], false,
            "persisting must not lock the live account"
        );
        assert!(
            store
                .accounts
                .get(&fingerprint)
                .expect("live account")
                .is_unlocked(),
            "the live account remains unlocked after binary persistence"
        );

        let binary_path = store.account_path(&fingerprint);
        assert!(binary_path.exists());
        let binary = fs::read(&binary_path).expect("read MJKKEY file");
        assert!(binary.starts_with(b"MJKKEY"));

        // Simulate a pre-migration installation with only the encrypted JSON snapshot.
        fs::remove_file(&binary_path).expect("remove simulated MJKKEY file");
        let legacy_path = store.legacy_account_path(&fingerprint);
        fs::write(&legacy_path, legacy_json).expect("write legacy JSON account");
        drop(store);

        let mut migrated = AccountStore::open(directory.path().to_path_buf())
            .expect("load and migrate legacy JSON");
        assert!(
            !legacy_path.exists(),
            "legacy JSON is removed after the binary write"
        );
        assert!(migrated.account_path(&fingerprint).exists());
        assert!(migrated
            .accounts
            .get(&fingerprint)
            .expect("migrated account")
            .is_locked());

        let renamed = migrated
            .rename(&fingerprint, "Renamed signing key")
            .expect("rename while locked");
        assert_eq!(renamed["label"], "Renamed signing key");
        drop(migrated);

        let reloaded = AccountStore::open(directory.path().to_path_buf())
            .expect("reload renamed MJKKEY account");
        assert_eq!(reloaded.list()[0]["label"], "Renamed signing key");
        assert!(reloaded
            .accounts
            .get(&fingerprint)
            .expect("reloaded account")
            .is_locked());
    }

    #[test]
    fn unlock_failures_are_counted_and_the_account_is_session_locked_at_25() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let phrase = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about";
        let account = MajikKey::create(
            phrase,
            "correct passphrase",
            Some("Protected key"),
            &MajikKeyCreateOptions::default(),
        )
        .expect("create test account");
        let fingerprint = account.fingerprint().to_string();
        let mut store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        store.insert(account).expect("insert account");
        store.lock(&fingerprint).expect("lock test account");

        // Seed 24 prior failures to exercise the final attempt without running
        // Argon2id 25 times in the unit-test suite.
        store
            .failed_unlock_attempts
            .insert(fingerprint.clone(), MAX_UNLOCK_ATTEMPTS - 1);

        let error = store
            .unlock(&fingerprint, "incorrect passphrase")
            .expect_err("incorrect passphrase must fail");
        assert_eq!(error.code, "unlock_failed");
        assert!(error.message.contains("Attempt 25 of 25"));
        assert!(error.message.contains("locked for the remainder"));

        let error = store
            .unlock(&fingerprint, "correct passphrase")
            .expect_err("session lockout blocks even a correct passphrase");
        assert_eq!(error.code, "unlock_attempts_exhausted");
        assert!(error.message.contains("25 incorrect passphrase attempts"));

        assert!(
            store
                .accounts
                .get(&fingerprint)
                .expect("account")
                .is_locked(),
            "the account remains locked after the attempt limit"
        );
    }

    #[test]
    fn successful_unlock_clears_the_session_failure_counter() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let phrase = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about";
        let account = MajikKey::create(
            phrase,
            "correct passphrase",
            Some("Protected key"),
            &MajikKeyCreateOptions::default(),
        )
        .expect("create test account");
        let fingerprint = account.fingerprint().to_string();
        let mut store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        store.insert(account).expect("insert account");
        store.lock(&fingerprint).expect("lock test account");
        store.failed_unlock_attempts.insert(fingerprint.clone(), 3);

        let unlocked = store
            .unlock(&fingerprint, "correct passphrase")
            .expect("correct passphrase unlocks account");
        assert_eq!(unlocked["locked"], false);
        assert!(!store.failed_unlock_attempts.contains_key(&fingerprint));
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
            .ends_with(".mjkkey"));
        let legacy = store.legacy_account_path("../unexpected/../fingerprint");
        assert!(legacy
            .file_name()
            .unwrap()
            .to_string_lossy()
            .ends_with(".json"));
    }
}

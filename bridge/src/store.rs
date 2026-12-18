use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, File},
    io::{Read, Write},
    path::Path,
    sync::Arc,
};

use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine as _};
use directories::ProjectDirs;
use majik_key::{KeyId, MajikKey};
use rusqlite::params;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
#[cfg(test)]
use std::path::PathBuf;
use tempfile::NamedTempFile;
use zeroize::Zeroizing;
#[cfg(test)]
use zip::ZipArchive;
use zip::{write::SimpleFileOptions, CompressionMethod, ZipWriter};

use crate::{
    contacts::{ContactStore, MAX_CONTACT_JSON_BYTES},
    database::{database_path, lock_connection, open_sqlcipher, SharedConnection},
    BridgeError,
};
use majik_signature::{
    protocol::v2::ExpectedSignerV2, SignatureHandlerRegistry, MajikSignature,
    DEFAULT_SIGNATURE_ALGORITHMS,
};

const MAX_ACCOUNT_JSON_BYTES: usize = 5 * 1024 * 1024;
const MAX_ACCOUNT_FILE_BYTES: usize = 32 * 1024 * 1024;
const REQUIRED_SIGNING_KEYS: [KeyId; 2] = [KeyId::Ed25519, KeyId::MlDsa87];
const MAX_UNLOCK_ATTEMPTS: u8 = 25;
const MAX_EXPORT_TOTAL_BYTES: usize = 256 * 1024 * 1024;
const MAX_EXPORT_RECORDS: usize = 512;
const DATABASE_KEY_DOMAIN: &[u8] = b"majikah-signature-libreoffice-sqlcipher-v1";

/// Owns locked-at-rest Majik Key binary snapshots and in-memory account objects for one bridge
/// process. Account blobs and contacts share one SQLCipher connection.
pub(crate) struct AccountStore {
    connection: SharedConnection,
    accounts: BTreeMap<String, MajikKey>,
    selected: Option<String>,
    /// Failed passphrase attempts are kept only for this bridge/LibreOffice session.
    failed_unlock_attempts: BTreeMap<String, u8>,
    contacts: ContactStore,
}

impl AccountStore {
    /// Opens the default per-user SQLCipher database and migrates any supported legacy files.
    pub(crate) fn load_default() -> Result<Self, BridgeError> {
        let project_dirs = ProjectDirs::from("com", "Majikah", "MajikSignatureLibreOffice")
            .ok_or_else(|| {
                BridgeError::new(
                    "storage_unavailable",
                    "The operating system did not provide a user-local data directory.",
                )
            })?;
        let data_directory = project_dirs.data_local_dir();
        let database_path = database_path(data_directory);
        let legacy_root = data_directory.join("accounts");
        let key_hex = derive_database_key()?;
        Self::open_with_paths(&database_path, &legacy_root, key_hex.as_str())
    }

    /// Test-only constructor using an isolated database and a deterministic test key.
    #[cfg(test)]
    fn open(root: PathBuf) -> Result<Self, BridgeError> {
        let database_path = root.join("test-majik-signature.sqlite3");
        Self::open_with_paths(&database_path, &root, &"a".repeat(64))
    }

    fn open_with_paths(
        database_path: &Path,
        legacy_root: &Path,
        key_hex: &str,
    ) -> Result<Self, BridgeError> {
        let connection = open_sqlcipher(database_path, key_hex)?;

        // Import account snapshots before contacts. Each source file is retained until its
        // validated encrypted MJKKEY binary has been committed and read back from SQLCipher.
        Self::migrate_legacy_accounts(&connection, legacy_root)?;

        let contacts = ContactStore::open_with_connection(
            Arc::clone(&connection),
            &legacy_root.join("contacts"),
        )?;
        if let Ok(mut entries) = fs::read_dir(legacy_root) {
            if entries.next().is_none() {
                fs::remove_dir(legacy_root).map_err(|_| account_database_error())?;
            }
        }
        let accounts = Self::load_accounts(&connection)?;

        Ok(Self {
            connection,
            accounts,
            selected: None,
            failed_unlock_attempts: BTreeMap::new(),
            contacts,
        })
    }

    fn load_accounts(
        connection: &SharedConnection,
    ) -> Result<BTreeMap<String, MajikKey>, BridgeError> {
        let guard = lock_connection(connection)?;
        let mut statement = guard
            .prepare("SELECT account_id, fingerprint, mjkey FROM accounts ORDER BY rowid")
            .map_err(|_| account_database_error())?;
        let rows = statement
            .query_map([], |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, Vec<u8>>(2)?,
                ))
            })
            .map_err(|_| account_database_error())?;

        let mut accounts = BTreeMap::new();
        for row in rows {
            let (account_id, fingerprint, bytes) = row.map_err(|_| account_database_error())?;
            if bytes.is_empty() || bytes.len() > MAX_ACCOUNT_FILE_BYTES {
                return Err(BridgeError::new(
                    "account_storage_invalid",
                    "An encrypted MJKKEY account record is empty or exceeds its storage limit.",
                ));
            }
            let mut account = MajikKey::from_mjkkey(&bytes).map_err(|_| {
                BridgeError::new(
                    "account_storage_invalid",
                    "An encrypted MJKKEY account record failed validation and was not loaded.",
                )
            })?;
            if account.id() != account_id || account.fingerprint() != fingerprint {
                return Err(BridgeError::new(
                    "account_storage_invalid",
                    "An encrypted MJKKEY account record does not match its database identity.",
                ));
            }
            account.lock();
            if accounts.insert(fingerprint, account).is_some() {
                return Err(BridgeError::new(
                    "account_storage_invalid",
                    "The encrypted account database contains duplicate fingerprints.",
                ));
            }
        }

        Ok(accounts)
    }

    fn migrate_legacy_accounts(
        connection: &SharedConnection,
        legacy_root: &Path,
    ) -> Result<(), BridgeError> {
        let metadata = match fs::symlink_metadata(legacy_root) {
            Ok(metadata) => metadata,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(()),
            Err(_) => return Err(account_database_error()),
        };
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(BridgeError::new(
                "account_storage_invalid",
                "The legacy account storage path is not a regular directory.",
            ));
        }

        let mut paths = Vec::new();
        for entry in fs::read_dir(legacy_root).map_err(|_| account_database_error())? {
            let entry = entry.map_err(|_| account_database_error())?;
            let file_type = entry.file_type().map_err(|_| account_database_error())?;
            if !file_type.is_file() {
                continue;
            }

            let path = entry.path();
            let extension = path
                .extension()
                .and_then(|extension| extension.to_str())
                .unwrap_or_default()
                .to_ascii_lowercase();
            if matches!(extension.as_str(), "mjkey" | "mjkkey" | "json") {
                paths.push(path);
            }
        }

        // Prefer binary containers. This makes interrupted extension renames and old JSON
        // migrations deterministic; the database remains authoritative after a committed row.
        paths.sort_by(|left, right| {
            let rank = |path: &Path| match path
                .extension()
                .and_then(|value| value.to_str())
                .unwrap_or_default()
                .to_ascii_lowercase()
                .as_str()
            {
                "mjkey" => 0,
                "mjkkey" => 1,
                _ => 2,
            };
            rank(left).cmp(&rank(right)).then_with(|| left.cmp(right))
        });

        let mut identities = {
            let guard = lock_connection(connection)?;
            let mut statement = guard
                .prepare("SELECT account_id, fingerprint, mjkey FROM accounts")
                .map_err(|_| account_database_error())?;
            let rows = statement
                .query_map([], |row| {
                    Ok((
                        row.get::<_, String>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, Vec<u8>>(2)?,
                    ))
                })
                .map_err(|_| account_database_error())?;
            let mut known = BTreeMap::new();
            for row in rows {
                let (account_id, fingerprint, blob) = row.map_err(|_| account_database_error())?;
                let mut account = MajikKey::from_mjkkey(&blob).map_err(|_| {
                    BridgeError::new(
                        "account_storage_invalid",
                        "An existing encrypted MJKKEY database record failed validation.",
                    )
                })?;
                account.lock();
                if account.id() != account_id || account.fingerprint() != fingerprint {
                    return Err(BridgeError::new(
                        "account_storage_invalid",
                        "An existing encrypted MJKKEY database record does not match its stored identity.",
                    ));
                }
                if known.insert(fingerprint, account_id).is_some() {
                    return Err(BridgeError::new(
                        "account_storage_invalid",
                        "The encrypted account database contains duplicate fingerprints.",
                    ));
                }
            }
            known
        };

        for path in paths {
            let extension = path
                .extension()
                .and_then(|extension| extension.to_str())
                .unwrap_or_default()
                .to_ascii_lowercase();
            let is_binary = extension == "mjkey" || extension == "mjkkey";
            let maximum_bytes = if is_binary {
                MAX_ACCOUNT_FILE_BYTES
            } else {
                MAX_ACCOUNT_JSON_BYTES
            };

            let file = File::open(&path).map_err(|_| account_database_error())?;
            let metadata = file.metadata().map_err(|_| account_database_error())?;
            if !metadata.is_file() || metadata.len() == 0 || metadata.len() > maximum_bytes as u64 {
                return Err(BridgeError::new(
                    "account_storage_invalid",
                    "A legacy encrypted account file is empty or exceeds its format safety limit.",
                ));
            }

            let mut bytes = Zeroizing::new(Vec::new());
            file.take((maximum_bytes + 1) as u64)
                .read_to_end(&mut bytes)
                .map_err(|_| account_database_error())?;
            if bytes.len() > maximum_bytes {
                return Err(BridgeError::new(
                    "account_storage_invalid",
                    "A legacy encrypted account file exceeds its format safety limit.",
                ));
            }

            let mut account = if is_binary {
                MajikKey::from_mjkkey(&bytes).map_err(|_| {
                    BridgeError::new(
                        "account_storage_invalid",
                        "A legacy MJKKEY account file failed validation and was not migrated.",
                    )
                })?
            } else {
                let json = std::str::from_utf8(&bytes).map_err(|_| {
                    BridgeError::new(
                        "account_storage_invalid",
                        "A legacy encrypted account JSON file is not valid UTF-8.",
                    )
                })?;
                MajikKey::from_json_str(json).map_err(|_| {
                    BridgeError::new(
                        "account_storage_invalid",
                        "A legacy encrypted account JSON file failed Majik Key validation.",
                    )
                })?
            };
            account.lock();

            let account_id = account.id().to_string();
            let fingerprint = account.fingerprint().to_string();
            let expected_name = account_file_name(&fingerprint, &extension);
            if path.file_name().and_then(|value| value.to_str()) != Some(expected_name.as_str()) {
                return Err(BridgeError::new(
                    "account_storage_invalid",
                    "A legacy account filename does not match its validated fingerprint.",
                ));
            }

            if let Some(existing_id) = identities.get(&fingerprint) {
                if existing_id != &account_id {
                    return Err(BridgeError::new(
                        "account_storage_invalid",
                        "A legacy account conflicts with an existing database identity.",
                    ));
                }
                // A previous launch may have committed the row but stopped before deleting
                // the source file. The validated database record wins.
                fs::remove_file(&path).map_err(|_| {
                    BridgeError::new(
                        "account_storage_migration_failed",
                        "A migrated legacy account file could not be removed.",
                    )
                })?;
                continue;
            }
            if identities
                .values()
                .any(|existing_id| existing_id == &account_id)
            {
                return Err(BridgeError::new(
                    "account_storage_invalid",
                    "The legacy account directory contains a duplicate account ID.",
                ));
            }

            let blob = encode_account_mjkkey(&account)?;
            {
                let guard = lock_connection(connection)?;
                guard
                    .execute(
                        "INSERT INTO accounts (account_id, fingerprint, mjkey) VALUES (?1, ?2, ?3)",
                        params![account_id, fingerprint, blob.as_slice()],
                    )
                    .map_err(|_| account_database_error())?;

                let stored: Vec<u8> = guard
                    .query_row(
                        "SELECT mjkey FROM accounts WHERE fingerprint = ?1",
                        params![account.fingerprint()],
                        |row| row.get(0),
                    )
                    .map_err(|_| account_database_error())?;
                if stored.as_slice() != blob.as_slice() {
                    return Err(BridgeError::new(
                        "account_storage_migration_failed",
                        "The migrated MJKKEY account did not match the source binary data.",
                    ));
                }
                let verified = MajikKey::from_mjkkey(&stored).map_err(|_| {
                    BridgeError::new(
                        "account_storage_migration_failed",
                        "The migrated MJKKEY account could not be verified after database storage.",
                    )
                })?;
                if verified.id() != account.id() || verified.fingerprint() != account.fingerprint()
                {
                    return Err(BridgeError::new(
                        "account_storage_migration_failed",
                        "The migrated MJKKEY account did not retain its validated identity.",
                    ));
                }
            }

            identities.insert(fingerprint, account_id);
            // Only remove the plaintext-container file after the binary blob is committed and
            // parsed back successfully. The binary itself remains protected by SQLCipher too.
            fs::remove_file(&path).map_err(|_| {
                BridgeError::new(
                    "account_storage_migration_failed",
                    "The account was migrated into SQLCipher, but its old file could not be removed.",
                )
            })?;
        }

        Ok(())
    }

    /// Persists a passphrase-encrypted MJKKEY binary snapshot and adds the in-memory account.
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
        self.persist_to(account, false)
    }

    fn persist_replace(&self, account: &MajikKey) -> Result<(), BridgeError> {
        self.persist_to(account, true)
    }

    fn persist_to(&self, account: &MajikKey, replace_existing: bool) -> Result<(), BridgeError> {
        let contents = encode_account_mjkkey(account)?;
        if replace_existing {
            let guard = lock_connection(&self.connection)?;
            let changed = guard
                .execute(
                    "UPDATE accounts SET account_id = ?1, mjkey = ?2, updated_at = datetime('now') WHERE fingerprint = ?3",
                    params![account.id(), contents.as_slice(), account.fingerprint()],
                )
                .map_err(|_| account_database_error())?;
            if changed != 1 {
                return Err(account_database_error());
            }
        } else {
            let guard = lock_connection(&self.connection)?;
            guard
                .execute(
                    "INSERT INTO accounts (account_id, fingerprint, mjkey) VALUES (?1, ?2, ?3)",
                    params![account.id(), account.fingerprint(), contents.as_slice()],
                )
                .map_err(|_| {
                    BridgeError::new(
                        "account_already_exists",
                        "An encrypted account record already exists for this fingerprint.",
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
        requested_algorithms: &[String],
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
        // Existing envelopes define their own immutable algorithm policy. For a new
        // signature, validate the user's selection against both the signature registry
        // and the actual key material held by this account.
        let algorithms = if existing_sidecar_path.is_some() {
            Vec::new()
        } else {
            let selected = if requested_algorithms.is_empty() {
                DEFAULT_SIGNATURE_ALGORITHMS
                    .iter()
                    .map(|id| id.to_string())
                    .collect::<Vec<_>>()
            } else {
                requested_algorithms.to_vec()
            };
            let resolved = SignatureHandlerRegistry::resolve(&selected).map_err(|_| {
                BridgeError::new(
                    "signature_profile_invalid",
                    "Choose one or more supported signing algorithms from the available signature registry.",
                )
            })?;
            if !resolved.iter().any(|id| id.starts_with("pq:")) {
                return Err(BridgeError::new(
                    "signature_profile_requires_post_quantum",
                    "A custom signing profile must include at least one post-quantum signature algorithm.",
                ));
            }
            for id in &resolved {
                let key_id = KeyId::parse(id).ok_or_else(|| {
                    BridgeError::new(
                        "signature_profile_invalid",
                        "A selected signature algorithm is not a valid Majik Key identifier.",
                    )
                })?;
                if !account.has_key(key_id) {
                    return Err(BridgeError::new(
                        "signing_keys_missing",
                        "The selected Majik Key does not contain every signing algorithm required by this profile. Create or import the account with the missing signing keys.",
                    ));
                }
            }
            resolved
        };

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
                &algorithms,
            )
            .map_err(|_| {
                BridgeError::new(
                    "signing_keys_missing",
                    "The selected account could not produce the configured signing-profile issuer descriptor.",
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
            // Expected signer descriptors must match the issuer's selected profile exactly.
            signer
                .keys
                .retain(|key| algorithms.iter().any(|id| id == &key.id));
            if algorithms
                .iter()
                .any(|id| !signer.keys.iter().any(|key| &key.id == id))
            {
                return Err(BridgeError::new(
                    "expected_signer_profile_missing",
                    "Every expected signer must have public keys for all algorithms in the selected signing profile.",
                ));
            }
            expected_signers.push(signer);
        }

        crate::document::sign_document_detached_with_options(
            source_path,
            account,
            overwrite_sidecar,
            &expected_signers,
            &algorithms,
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
                // Lock explicitly before serialization; the SDK serializer also enforces this
                // invariant, but the bridge must not rely on UI lock-state checks.
                account.lock();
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

    /// Export selected or all account/contact records into a portable ZIP archive.
    ///
    /// Account entries are canonical, individually passphrase-protected MJKKEY binaries.
    /// Contact entries are normalized public-only Majik Contact JSON. The ZIP itself is not
    /// encrypted; its key entries retain their existing account passphrase protection.
    pub(crate) fn export_data(
        &mut self,
        scope: &str,
        output_path: &str,
    ) -> Result<Value, BridgeError> {
        let include_accounts = matches!(scope, "all" | "keys");
        let include_contacts = matches!(scope, "all" | "contacts");
        if !include_accounts && !include_contacts {
            return Err(BridgeError::new(
                "unsupported_export_scope",
                "Choose all, keys, or contacts as the export scope.",
            ));
        }

        let destination = Path::new(output_path);
        if !destination.is_absolute()
            || destination
                .extension()
                .and_then(|value| value.to_str())
                .map(|value| !value.eq_ignore_ascii_case("zip"))
                .unwrap_or(true)
        {
            return Err(BridgeError::new(
                "invalid_export_path",
                "Choose an absolute local destination with a .zip extension.",
            ));
        }
        let parent = destination
            .parent()
            .filter(|value| !value.as_os_str().is_empty())
            .ok_or_else(|| {
                BridgeError::new(
                    "invalid_export_path",
                    "The export destination must be inside an existing local directory.",
                )
            })?;
        let parent_metadata = fs::symlink_metadata(parent).map_err(|_| {
            BridgeError::new(
                "invalid_export_path",
                "The export destination directory does not exist or cannot be accessed.",
            )
        })?;
        if parent_metadata.file_type().is_symlink() || !parent_metadata.is_dir() {
            return Err(BridgeError::new(
                "invalid_export_path",
                "The export destination must be inside a real directory, not a symbolic link.",
            ));
        }
        match fs::symlink_metadata(destination) {
            Ok(_) => {
                return Err(BridgeError::new(
                    "export_destination_exists",
                    "The selected export file already exists. Choose a new filename; existing files are never overwritten.",
                ));
            }
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            Err(_) => {
                return Err(BridgeError::new(
                    "export_destination_unavailable",
                    "The selected export destination could not be checked safely.",
                ));
            }
        }

        let mut archive_accounts = Vec::new();
        let mut archive_contacts = Vec::new();
        let mut total_bytes = 0usize;
        let mut record_count = 0usize;

        let mut temporary = NamedTempFile::new_in(parent).map_err(|_| {
            BridgeError::new(
                "data_export_failed",
                "A private temporary export file could not be created in the selected directory.",
            )
        })?;
        let options = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
        let mut archive = ZipWriter::new(temporary.as_file_mut());

        if include_accounts {
            for (fingerprint, account) in self.accounts.iter_mut() {
                if record_count >= MAX_EXPORT_RECORDS {
                    return Err(BridgeError::new(
                        "data_export_limit",
                        "The backup contains too many records to export safely in one archive.",
                    ));
                }

                // Every exported key must be locked, including a key unlocked in this session.
                account.lock();
                let bytes = Zeroizing::new(account.to_mjkkey().map_err(|_| {
                    BridgeError::new(
                        "account_export_failed",
                        "An encrypted MJKKEY account could not be serialized for backup.",
                    )
                })?);
                if bytes.is_empty() || bytes.len() > MAX_ACCOUNT_FILE_BYTES {
                    return Err(BridgeError::new(
                        "account_export_failed",
                        "An encrypted MJKKEY account is empty or exceeds its 32 MiB export limit.",
                    ));
                }
                total_bytes = total_bytes.checked_add(bytes.len()).ok_or_else(|| {
                    BridgeError::new(
                        "data_export_limit",
                        "The export archive exceeds its size limit.",
                    )
                })?;
                if total_bytes > MAX_EXPORT_TOTAL_BYTES {
                    return Err(BridgeError::new(
                        "data_export_limit",
                        "The combined export exceeds the 256 MiB uncompressed archive limit.",
                    ));
                }

                let entry_name = format!(
                    "keys/{}.mjkkey",
                    URL_SAFE_NO_PAD.encode(fingerprint.as_bytes())
                );
                archive.start_file(&entry_name, options).map_err(|_| {
                    BridgeError::new(
                        "data_export_failed",
                        "The MJKKEY archive entry could not be created.",
                    )
                })?;
                archive.write_all(bytes.as_slice()).map_err(|_| {
                    BridgeError::new(
                        "data_export_failed",
                        "The MJKKEY archive entry could not be written.",
                    )
                })?;

                let summary = account_summary(account);
                archive_accounts.push(json!({
                    "account_id": account.id().to_string(),
                    "fingerprint": fingerprint,
                    "label": summary.get("label").and_then(Value::as_str).unwrap_or("Majik Key"),
                    "file": entry_name
                }));
                record_count += 1;
            }
        }

        if include_contacts {
            // Export every validated record in storage. contacts_list() intentionally hides a
            // contact that collides with a local account for trust/UI purposes, but a full data
            // export must preserve all saved contact records.
            for contact in self.contacts.list() {
                if record_count >= MAX_EXPORT_RECORDS {
                    return Err(BridgeError::new(
                        "data_export_limit",
                        "The backup contains too many records to export safely in one archive.",
                    ));
                }
                let id = contact.get("id").and_then(Value::as_str).ok_or_else(|| {
                    BridgeError::new(
                        "contact_export_failed",
                        "A trusted contact did not contain a valid identifier.",
                    )
                })?;
                let fingerprint = contact
                    .get("fingerprint")
                    .and_then(Value::as_str)
                    .unwrap_or_default();
                let data = self.contacts.export(id)?;
                let bytes = data.as_bytes();
                if bytes.is_empty() || bytes.len() > MAX_CONTACT_JSON_BYTES {
                    return Err(BridgeError::new(
                        "contact_export_failed",
                        "A trusted contact is empty or exceeds its 16 MiB export limit.",
                    ));
                }
                total_bytes = total_bytes.checked_add(bytes.len()).ok_or_else(|| {
                    BridgeError::new(
                        "data_export_limit",
                        "The export archive exceeds its size limit.",
                    )
                })?;
                if total_bytes > MAX_EXPORT_TOTAL_BYTES {
                    return Err(BridgeError::new(
                        "data_export_limit",
                        "The combined export exceeds the 256 MiB uncompressed archive limit.",
                    ));
                }

                let entry_name = format!("contacts/{}.json", URL_SAFE_NO_PAD.encode(id.as_bytes()));
                archive.start_file(&entry_name, options).map_err(|_| {
                    BridgeError::new(
                        "data_export_failed",
                        "The contact archive entry could not be created.",
                    )
                })?;
                archive.write_all(bytes).map_err(|_| {
                    BridgeError::new(
                        "data_export_failed",
                        "The contact archive entry could not be written.",
                    )
                })?;
                archive_contacts.push(json!({
                    "id": id,
                    "fingerprint": fingerprint,
                    "label": contact.get("label").and_then(Value::as_str).unwrap_or("Trusted signer"),
                    "file": entry_name
                }));
                record_count += 1;
            }
        }

        if record_count == 0 {
            return Err(BridgeError::new(
                "nothing_to_export",
                "There are no local keys or contacts in the selected export category.",
            ));
        }

        let manifest = json!({
            "format": "application/vnd.majikah.signature-backup",
            "schema_version": 1,
            "scope": scope,
            "accounts": archive_accounts,
            "contacts": archive_contacts
        });
        let manifest_bytes = serde_json::to_vec_pretty(&manifest).map_err(|_| {
            BridgeError::new(
                "data_export_failed",
                "The backup manifest could not be serialized.",
            )
        })?;
        archive.start_file("manifest.json", options).map_err(|_| {
            BridgeError::new(
                "data_export_failed",
                "The backup manifest entry could not be created.",
            )
        })?;
        archive.write_all(&manifest_bytes).map_err(|_| {
            BridgeError::new(
                "data_export_failed",
                "The backup manifest could not be written.",
            )
        })?;
        archive.finish().map_err(|_| {
            BridgeError::new(
                "data_export_failed",
                "The backup archive could not be finalized.",
            )
        })?;
        temporary.as_file().sync_all().map_err(|_| {
            BridgeError::new(
                "data_export_failed",
                "The backup archive could not be synchronized to disk.",
            )
        })?;
        temporary.persist_noclobber(destination).map_err(|_| {
            BridgeError::new(
                "export_destination_exists",
                "The destination could not be committed without overwriting an existing file. Choose a new filename.",
            )
        })?;

        Ok(json!({
            "exported": true,
            "scope": scope,
            "path": destination.to_string_lossy(),
            "accounts_exported": manifest["accounts"].as_array().map(Vec::len).unwrap_or(0),
            "contacts_exported": manifest["contacts"].as_array().map(Vec::len).unwrap_or(0),
            "format": "application/zip"
        }))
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

    /// Removes an encrypted account row from the SQLCipher database.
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

        let removed = {
            let guard = lock_connection(&self.connection)?;
            guard
                .execute(
                    "DELETE FROM accounts WHERE fingerprint = ?1",
                    params![fingerprint],
                )
                .map_err(|_| account_database_error())?
        };
        if removed != 1 {
            return Err(BridgeError::new(
                "account_storage_remove_failed",
                "The encrypted account record could not be found in the local database.",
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

fn derive_database_key() -> Result<Zeroizing<String>, BridgeError> {
    let machine_id = machine_uid::get().map_err(|_| {
        BridgeError::new(
            "database_key_unavailable",
            "The operating system could not provide a stable machine identifier for local database encryption.",
        )
    })?;
    Ok(derive_database_key_from_machine_id(&machine_id))
}

fn derive_database_key_from_machine_id(machine_id: &str) -> Zeroizing<String> {
    let mut hasher = Sha256::new();
    hasher.update(DATABASE_KEY_DOMAIN);
    hasher.update(machine_id.as_bytes());
    Zeroizing::new(hex::encode(hasher.finalize()))
}

fn encode_account_mjkkey(account: &MajikKey) -> Result<Zeroizing<Vec<u8>>, BridgeError> {
    // Serialize an encrypted snapshot through the canonical MJKKEY codec. Parse into a temporary
    // locked object so saving never changes the caller's live lock/unlock state.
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
            "The encrypted MJKKEY binary container could not be serialized.",
        )
    })?);
    if contents.is_empty() || contents.len() > MAX_ACCOUNT_FILE_BYTES {
        return Err(BridgeError::new(
            "account_storage_write_failed",
            "The encrypted MJKKEY account exceeds its local storage size limit.",
        ));
    }
    Ok(contents)
}

fn account_database_error() -> BridgeError {
    BridgeError::new(
        "account_storage_failed",
        "The encrypted local account database could not be read or updated safely.",
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use majik_contact::{
        ContactPublicKeyEntry, MajikContact, MajikContactDataV2, MajikContactMeta,
    };
    use majik_key::MajikKeyCreateOptions;

    const PHRASE: &str = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about";

    fn sample_account(label: &str) -> MajikKey {
        MajikKey::create(
            PHRASE,
            "test passphrase",
            Some(label),
            &MajikKeyCreateOptions::default(),
        )
        .expect("create test account")
    }

    #[test]
    fn account_store_starts_empty_and_does_not_select_an_account() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        assert!(store.list().is_empty());
        assert!(store.selected_fingerprint().is_none());
        assert!(directory
            .path()
            .join("test-majik-signature.sqlite3")
            .exists());
    }

    #[test]
    fn stores_locked_mjkkey_binary_blobs_without_changing_live_unlock_state() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let account = sample_account("Original label");
        let fingerprint = account.fingerprint().to_string();

        let mut store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        let summary = store.insert(account).expect("insert account");
        assert_eq!(summary["locked"], false);
        assert!(
            store
                .accounts
                .get(&fingerprint)
                .expect("live account")
                .is_unlocked(),
            "persisting must not lock the live account"
        );

        let bytes: Vec<u8> = {
            let guard = lock_connection(&store.connection).expect("lock database");
            guard
                .query_row(
                    "SELECT mjkey FROM accounts WHERE fingerprint = ?1",
                    params![fingerprint],
                    |row| row.get(0),
                )
                .expect("read binary account blob")
        };
        assert!(bytes.starts_with(b"MJKKEY"));
        let parsed = MajikKey::from_mjkkey(&bytes).expect("parse stored binary account");
        assert_eq!(parsed.fingerprint(), fingerprint);
        assert!(store
            .accounts
            .get(&fingerprint)
            .expect("live account")
            .is_unlocked());
    }

    #[test]
    fn migrates_legacy_encrypted_account_json_to_binary_blob_and_removes_source() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let account = sample_account("Original label");
        let fingerprint = account.fingerprint().to_string();
        let legacy_json = account
            .to_json_string(true)
            .expect("serialize encrypted legacy account");
        let legacy_path = directory
            .path()
            .join(account_file_name(&fingerprint, "json"));
        fs::write(&legacy_path, legacy_json).expect("write legacy JSON account");

        let mut migrated =
            AccountStore::open(directory.path().to_path_buf()).expect("migrate legacy account");
        assert!(
            !legacy_path.exists(),
            "legacy JSON removed after database commit"
        );
        let stored: Vec<u8> = {
            let guard = lock_connection(&migrated.connection).expect("lock database");
            guard
                .query_row(
                    "SELECT mjkey FROM accounts WHERE fingerprint = ?1",
                    params![fingerprint],
                    |row| row.get(0),
                )
                .expect("read migrated MJKKEY blob")
        };
        assert!(stored.starts_with(b"MJKKEY"));
        assert!(migrated
            .accounts
            .get(&fingerprint)
            .expect("loaded account")
            .is_locked());

        let renamed = migrated
            .rename(&fingerprint, "Renamed signing key")
            .expect("rename while locked");
        assert_eq!(renamed["label"], "Renamed signing key");
        drop(migrated);

        let reloaded =
            AccountStore::open(directory.path().to_path_buf()).expect("reload renamed account");
        assert_eq!(reloaded.list()[0]["label"], "Renamed signing key");
        assert!(reloaded
            .accounts
            .get(&fingerprint)
            .expect("reloaded account")
            .is_locked());
    }

    #[test]
    fn migrates_legacy_mjkkey_binary_file_into_database_and_removes_source() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let account = sample_account("Binary account");
        let fingerprint = account.fingerprint().to_string();
        let binary = encode_account_mjkkey(&account).expect("encode MJKKEY binary");
        let legacy_path = directory
            .path()
            .join(account_file_name(&fingerprint, "mjkkey"));
        fs::write(&legacy_path, binary.as_slice()).expect("write legacy binary file");

        let store =
            AccountStore::open(directory.path().to_path_buf()).expect("migrate legacy binary");
        assert!(
            !legacy_path.exists(),
            "legacy binary removed after database commit"
        );
        assert!(store
            .accounts
            .get(&fingerprint)
            .expect("loaded account")
            .is_locked());
    }

    #[test]
    fn unlock_failures_are_counted_and_the_account_is_session_locked_at_25() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let account = sample_account("Protected key");
        let fingerprint = account.fingerprint().to_string();
        let mut store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        store.insert(account).expect("insert account");
        store.lock(&fingerprint).expect("lock test account");

        store
            .failed_unlock_attempts
            .insert(fingerprint.clone(), MAX_UNLOCK_ATTEMPTS - 1);
        let error = store
            .unlock(&fingerprint, "incorrect passphrase")
            .expect_err("incorrect passphrase must fail");
        assert_eq!(error.code, "unlock_failed");
        assert!(error.message.contains("Attempt 25 of 25"));

        let error = store
            .unlock(&fingerprint, "test passphrase")
            .expect_err("session lockout blocks a correct passphrase");
        assert_eq!(error.code, "unlock_attempts_exhausted");
        assert!(store
            .accounts
            .get(&fingerprint)
            .expect("account")
            .is_locked());
    }

    #[test]
    fn successful_unlock_clears_the_session_failure_counter() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let account = sample_account("Protected key");
        let fingerprint = account.fingerprint().to_string();
        let mut store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        store.insert(account).expect("insert account");
        store.lock(&fingerprint).expect("lock test account");
        store.failed_unlock_attempts.insert(fingerprint.clone(), 3);

        let unlocked = store
            .unlock(&fingerprint, "test passphrase")
            .expect("correct passphrase unlocks account");
        assert_eq!(unlocked["locked"], false);
        assert!(!store.failed_unlock_attempts.contains_key(&fingerprint));
    }

    #[test]
    fn bulk_key_export_writes_locked_mjkkey_archive_and_never_overwrites() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let account = sample_account("Exportable key");
        let fingerprint = account.fingerprint().to_string();
        let mut store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        store.insert(account).expect("insert account");
        assert!(
            store
                .accounts
                .get(&fingerprint)
                .expect("account")
                .is_unlocked(),
            "new account should start unlocked in memory"
        );

        let archive_path = directory.path().join("keys-only.zip");
        let result = store
            .export_data("keys", archive_path.to_str().expect("UTF-8 archive path"))
            .expect("export keys");
        assert_eq!(result["accounts_exported"], 1);
        assert_eq!(result["contacts_exported"], 0);
        assert!(store
            .accounts
            .get(&fingerprint)
            .expect("account")
            .is_locked());

        let file = File::open(&archive_path).expect("open archive");
        let mut archive = ZipArchive::new(file).expect("parse ZIP");
        let mut manifest_file = archive.by_name("manifest.json").expect("manifest");
        let mut manifest_text = String::new();
        manifest_file
            .read_to_string(&mut manifest_text)
            .expect("read manifest");
        let manifest: Value = serde_json::from_str(&manifest_text).expect("parse manifest");
        let entry_name = manifest["accounts"][0]["file"]
            .as_str()
            .expect("account entry name")
            .to_owned();
        drop(manifest_file);

        let mut key_file = archive.by_name(&entry_name).expect("MJKKEY entry");
        let mut bytes = Vec::new();
        key_file.read_to_end(&mut bytes).expect("read MJKKEY");
        assert!(bytes.starts_with(b"MJKKEY"));
        let exported = MajikKey::from_mjkkey(&bytes).expect("parse exported MJKKEY");
        assert_eq!(exported.fingerprint(), fingerprint);
        assert!(exported.is_locked());

        let error = store
            .export_data("keys", archive_path.to_str().expect("UTF-8 archive path"))
            .expect_err("existing export destination must never be overwritten");
        assert_eq!(error.code, "export_destination_exists");
    }

    #[test]
    fn bulk_contact_export_writes_normalized_contact_json() {
        let directory = tempfile::tempdir().expect("temporary account directory");
        let mut store = AccountStore::open(directory.path().to_path_buf()).expect("open store");
        let contact = MajikContact::new_v2(MajikContactDataV2 {
            id: "external-contact".to_owned(),
            fingerprint: "external-fingerprint".to_owned(),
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
        .expect("create sample contact");
        let contact_json = serde_json::to_vec(&contact.to_json().expect("serialize contact"))
            .expect("encode contact JSON");
        store
            .import_contact(&contact_json)
            .expect("import sample contact");

        let archive_path = directory.path().join("contacts-only.zip");
        let result = store
            .export_data(
                "contacts",
                archive_path.to_str().expect("UTF-8 archive path"),
            )
            .expect("export contacts");
        assert_eq!(result["accounts_exported"], 0);
        assert_eq!(result["contacts_exported"], 1);

        let file = File::open(&archive_path).expect("open archive");
        let mut archive = ZipArchive::new(file).expect("parse ZIP");
        let mut manifest_file = archive.by_name("manifest.json").expect("manifest");
        let mut manifest_text = String::new();
        manifest_file
            .read_to_string(&mut manifest_text)
            .expect("read manifest");
        let manifest: Value = serde_json::from_str(&manifest_text).expect("parse manifest");
        assert_eq!(manifest["contacts"].as_array().expect("contacts").len(), 1);
        let entry_name = manifest["contacts"][0]["file"]
            .as_str()
            .expect("contact entry name")
            .to_owned();
        drop(manifest_file);

        let mut contact_file = archive.by_name(&entry_name).expect("contact JSON entry");
        let mut exported_json = String::new();
        contact_file
            .read_to_string(&mut exported_json)
            .expect("read contact JSON");
        let exported: Value = serde_json::from_str(&exported_json).expect("parse contact JSON");
        assert_eq!(exported["id"], "external-contact");
        assert_eq!(exported["fingerprint"], "external-fingerprint");
    }

    #[test]
    fn database_key_derivation_is_domain_separated_and_hex_encoded() {
        let first = derive_database_key_from_machine_id("machine-id-test");
        let second = derive_database_key_from_machine_id("machine-id-test");
        assert_eq!(first.as_str(), second.as_str());
        assert_eq!(first.len(), 64);
        assert!(first.bytes().all(|byte| byte.is_ascii_hexdigit()));
        assert_ne!(
            first.as_str(),
            hex::encode(Sha256::digest(b"machine-id-test")),
            "the app-specific domain string must be included"
        );
        assert_ne!(
            first.as_str(),
            derive_database_key_from_machine_id("another-machine-id").as_str()
        );
    }
}

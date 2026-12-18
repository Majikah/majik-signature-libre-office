use std::io::{Cursor, Read};

use base64::{engine::general_purpose::STANDARD, Engine as _};
use majik_key::{
    looks_like_png, looks_like_zip, KeyId, MajikKey, MajikKeyBackup, MajikKeyCreateOptions,
    MnemonicLanguage,
};
use majik_signature::{
    SignatureHandlerRegistry, SIGNATURE_PROFILE_HYBRID_LIGHT_ALGORITHMS,
    SIGNATURE_PROFILE_HYBRID_STANDARD_ALGORITHMS, SIGNATURE_PROFILE_MAXIMUM_PQ_ALGORITHMS,
    SIGNATURE_PROFILE_PQ_HYBRID_COMPACT_ALGORITHMS,
};
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::{json, Value};
use zeroize::{Zeroize, Zeroizing};
use zip::ZipArchive;

use crate::{store::AccountStore, BridgeError};

pub(crate) const PROTOCOL_VERSION: u16 = 1;
const MAX_IMPORT_BYTES: usize = 32 * 1024 * 1024;
const MAX_CONTACT_IMPORT_BYTES: usize = 16 * 1024 * 1024;
const MAX_ZIP_ENTRIES: usize = 32;
const MAX_ZIP_TOTAL_BYTES: u64 = 16 * 1024 * 1024;
const MAX_ZIP_ENTRY_BYTES: u64 = 8 * 1024 * 1024;
const MAX_ZIP_COMPRESSION_RATIO: u64 = 100;
const REQUIRED_SIGNING_KEYS: [KeyId; 2] = [KeyId::Ed25519, KeyId::MlDsa87];

#[derive(Deserialize)]
pub(crate) struct Request {
    pub(crate) protocol_version: u16,
    #[serde(default)]
    pub(crate) request_id: Option<String>,
    #[serde(flatten)]
    pub(crate) operation: Operation,
}

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub(crate) enum Operation {
    Capabilities,
    MnemonicGenerate {
        word_count: u8,
        #[serde(default = "default_language")]
        language: String,
    },
    AccountCreate {
        mnemonic: SecretString,
        passphrase: SecretString,
        #[serde(default)]
        label: Option<String>,
        #[serde(default = "default_language")]
        language: String,
        #[serde(default)]
        keys: Vec<String>,
    },
    AccountImport {
        data_base64: SecretString,
        #[serde(default)]
        new_passphrase: Option<SecretString>,
        #[serde(default)]
        label: Option<String>,
        #[serde(default)]
        language: Option<String>,
        #[serde(default)]
        keys: Vec<String>,
    },
    AccountList,
    AccountSelect {
        fingerprint: String,
    },
    AccountRename {
        fingerprint: String,
        label: String,
    },
    AccountReadiness {
        #[serde(default)]
        fingerprint: Option<String>,
    },
    AccountUnlock {
        fingerprint: String,
        passphrase: SecretString,
    },
    AccountLock {
        fingerprint: String,
    },
    AccountExport {
        fingerprint: String,
        format: String,
    },
    DataExport {
        scope: String,
        output_path: String,
    },
    AccountRemove {
        fingerprint: String,
    },
    ContactList,
    ContactSearch {
        query: String,
    },
    ContactImport {
        data_base64: SecretString,
    },
    ContactExport {
        id: String,
    },
    ContactRemove {
        id: String,
    },
    SignDocumentDetached {
        source_path: String,
        #[serde(default)]
        overwrite_sidecar: bool,
        #[serde(default)]
        expected_contact_ids: Vec<String>,
        #[serde(default)]
        valid_until: Option<String>,
        #[serde(default)]
        existing_sidecar_path: Option<String>,
        #[serde(default)]
        signature_algorithms: Vec<String>,
    },
    SealDocumentDetached {
        sidecar_path: String,
        #[serde(default)]
        output_directory: Option<String>,
        #[serde(default)]
        overwrite_output: bool,
    },
    InspectDocumentDetached {
        sidecar_path: String,
    },
    VerifyDocumentDetached {
        source_path: String,
        #[serde(default)]
        sidecar_path: Option<String>,
        #[serde(default = "default_verify_mode")]
        verification_mode: String,
        #[serde(default)]
        account_fingerprint: Option<String>,
        #[serde(default)]
        contact_id: Option<String>,
    },
    VerifyDocumentRevisionHistory {
        source_path: String,
        revision_paths: Vec<String>,
        #[serde(default)]
        sidecar_path: Option<String>,
        #[serde(default = "default_verify_mode")]
        verification_mode: String,
        #[serde(default)]
        account_fingerprint: Option<String>,
        #[serde(default)]
        contact_id: Option<String>,
    },
    Shutdown,
}

fn default_language() -> String {
    "en".to_string()
}

fn default_verify_mode() -> String {
    "tofu".to_string()
}

/// A secret string has no Debug or Serialize implementation and zeroizes on drop.
pub(crate) struct SecretString(Zeroizing<String>);

impl SecretString {
    fn as_str(&self) -> &str {
        self.0.as_str()
    }
}

impl<'de> Deserialize<'de> for SecretString {
    fn deserialize<D>(deserializer: D) -> Result<Self, D::Error>
    where
        D: Deserializer<'de>,
    {
        String::deserialize(deserializer).map(|value| Self(Zeroizing::new(value)))
    }
}

#[derive(Serialize)]
pub(crate) struct Response {
    protocol_version: u16,
    #[serde(skip_serializing_if = "Option::is_none")]
    request_id: Option<String>,
    ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) result: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<ErrorBody>,
}

#[derive(Serialize)]
struct ErrorBody {
    code: String,
    message: String,
}

impl Response {
    pub(crate) fn success(request_id: Option<String>, result: Value) -> Self {
        Self {
            protocol_version: PROTOCOL_VERSION,
            request_id,
            ok: true,
            result: Some(result),
            error: None,
        }
    }

    pub(crate) fn failure(request_id: Option<String>, code: &'static str, message: &str) -> Self {
        Self {
            protocol_version: PROTOCOL_VERSION,
            request_id,
            ok: false,
            result: None,
            error: Some(ErrorBody {
                code: code.to_string(),
                message: message.to_string(),
            }),
        }
    }
}

/// Routes one parsed operation. The boolean indicates a requested shutdown.
pub(crate) fn dispatch(
    operation: Operation,
    store: &mut AccountStore,
) -> (Result<Value, BridgeError>, bool) {
    let should_shutdown = matches!(&operation, Operation::Shutdown);
    let result = (|| -> Result<Value, BridgeError> {
        match operation {
            Operation::Capabilities => Ok(capabilities()),
            Operation::MnemonicGenerate {
                word_count,
                language,
            } => {
                let language = parse_language(&language)?;
                let strength = match word_count {
                    12 => 128,
                    24 => 256,
                    _ => {
                        return Err(BridgeError::new(
                            "invalid_word_count",
                            "Only 12-word and 24-word recovery phrases are supported.",
                        ))
                    }
                };
                let mnemonic = Zeroizing::new(
                    MajikKey::generate_mnemonic(strength, language)
                        .map_err(|_| BridgeError::sdk())?,
                );
                Ok(json!({
                    "word_count": word_count,
                    "language": language.as_str(),
                    "mnemonic": mnemonic.as_str(),
                    "sensitive": true
                }))
            }
            Operation::AccountCreate {
                mnemonic,
                passphrase,
                label,
                language,
                keys,
            } => {
                validate_recovery_word_count(mnemonic.as_str())?;
                let language = parse_language(&language)?;
                let options = MajikKeyCreateOptions {
                    mnemonic_language: Some(language),
                    keys: resolve_optional_signing_keys(&keys)?,
                    ..MajikKeyCreateOptions::default()
                };
                let account = MajikKey::create(
                    mnemonic.as_str(),
                    passphrase.as_str(),
                    label.as_deref(),
                    &options,
                )
                .map_err(|_| BridgeError::sdk())?;
                let fingerprint = account.fingerprint().to_string();
                let summary = store.insert(account)?;
                Ok(json!({
                    "account": summary,
                    "stored": true,
                    "fingerprint": fingerprint
                }))
            }
            Operation::AccountImport {
                data_base64,
                new_passphrase,
                label,
                language,
                keys,
            } => import_account(
                store,
                data_base64.as_str(),
                new_passphrase.as_ref(),
                label.as_deref(),
                language.as_deref(),
                &keys,
            ),
            Operation::AccountList => Ok(json!({
                "accounts": store.list(),
                "selected_fingerprint": store.selected_fingerprint()
            })),
            Operation::AccountSelect { fingerprint } => {
                let summary = store.select(&fingerprint)?;
                Ok(json!({ "account": summary, "selected": true }))
            }
            Operation::AccountRename { fingerprint, label } => {
                let account = store.rename(&fingerprint, &label)?;
                Ok(json!({ "account": account, "renamed": true }))
            }
            Operation::AccountReadiness { fingerprint } => {
                let summary = store.readiness(fingerprint.as_deref())?;
                Ok(json!({ "account": summary }))
            }
            Operation::AccountUnlock {
                fingerprint,
                passphrase,
            } => {
                let summary = store.unlock(&fingerprint, passphrase.as_str())?;
                Ok(json!({ "account": summary }))
            }
            Operation::AccountLock { fingerprint } => {
                let summary = store.lock(&fingerprint)?;
                Ok(json!({ "account": summary }))
            }
            Operation::AccountExport {
                fingerprint,
                format,
            } => store.export(&fingerprint, &format),
            Operation::DataExport { scope, output_path } => store.export_data(&scope, &output_path),
            Operation::AccountRemove { fingerprint } => {
                store.remove(&fingerprint)?;
                Ok(json!({ "removed": true, "fingerprint": fingerprint }))
            }
            Operation::ContactList => Ok(json!({ "contacts": store.contacts_list() })),
            Operation::ContactSearch { query } => {
                Ok(json!({ "contact_ids": store.contacts_search_public_keys(&query) }))
            }
            Operation::ContactImport { data_base64 } => {
                if data_base64.as_str().len() > (MAX_CONTACT_IMPORT_BYTES * 4 / 3) + 16 {
                    return Err(BridgeError::new(
                        "contact_input_size_invalid",
                        "The encoded contact import exceeds the 16 MiB bridge limit.",
                    ));
                }
                let bytes = STANDARD.decode(data_base64.as_str()).map_err(|_| {
                    BridgeError::new(
                        "contact_input_invalid",
                        "The contact import is not valid Base64.",
                    )
                })?;
                if bytes.is_empty() || bytes.len() > MAX_CONTACT_IMPORT_BYTES {
                    return Err(BridgeError::new(
                        "contact_input_size_invalid",
                        "The contact JSON is empty or exceeds the 16 MiB import limit.",
                    ));
                }
                let contact = store.import_contact(&bytes)?;
                Ok(json!({ "contact": contact, "imported": true }))
            }
            Operation::ContactExport { id } => {
                let data = store.export_contact(&id)?;
                Ok(json!({ "id": id, "format": "application/json", "data": data }))
            }
            Operation::ContactRemove { id } => {
                store.remove_contact(&id)?;
                Ok(json!({ "removed": true, "id": id }))
            }
            Operation::SignDocumentDetached {
                source_path,
                overwrite_sidecar,
                expected_contact_ids,
                valid_until,
                existing_sidecar_path,
                signature_algorithms,
            } => store.sign_document_detached(
                &source_path,
                overwrite_sidecar,
                &expected_contact_ids,
                valid_until.as_deref(),
                existing_sidecar_path.as_deref(),
                &signature_algorithms,
            ),
            Operation::SealDocumentDetached {
                sidecar_path,
                output_directory,
                overwrite_output,
            } => store.seal_document_detached(
                &sidecar_path,
                output_directory.as_deref(),
                overwrite_output,
            ),
            Operation::InspectDocumentDetached { sidecar_path } => {
                store.inspect_document_detached(&sidecar_path)
            }
            Operation::VerifyDocumentDetached {
                source_path,
                sidecar_path,
                verification_mode,
                account_fingerprint,
                contact_id,
            } => store.verify_document_detached(
                &source_path,
                sidecar_path.as_deref(),
                &verification_mode,
                account_fingerprint.as_deref(),
                contact_id.as_deref(),
            ),
            Operation::VerifyDocumentRevisionHistory {
                source_path,
                revision_paths,
                sidecar_path,
                verification_mode,
                account_fingerprint,
                contact_id,
            } => store.verify_document_revision_history(
                &source_path,
                &revision_paths,
                sidecar_path.as_deref(),
                &verification_mode,
                account_fingerprint.as_deref(),
                contact_id.as_deref(),
            ),
            Operation::Shutdown => {
                store.lock_all();
                Ok(json!({ "shutting_down": true }))
            }
        }
    })();

    (result, should_shutdown)
}

fn import_account(
    store: &mut AccountStore,
    encoded: &str,
    new_passphrase: Option<&SecretString>,
    label: Option<&str>,
    language_override: Option<&str>,
    requested_keys: &[String],
) -> Result<Value, BridgeError> {
    if encoded.len() > (MAX_IMPORT_BYTES * 4 / 3) + 16 {
        return Err(BridgeError::new(
            "input_too_large",
            "The encoded import exceeds the bridge input limit.",
        ));
    }

    let mut bytes = Zeroizing::new(STANDARD.decode(encoded.as_bytes()).map_err(|_| {
        BridgeError::new("invalid_base64", "The import payload is not valid Base64.")
    })?);
    if bytes.is_empty() || bytes.len() > MAX_IMPORT_BYTES {
        return Err(BridgeError::new(
            "input_too_large",
            "The import file is empty or exceeds the 32 MiB limit.",
        ));
    }

    if bytes.starts_with(b"MJKKEY") {
        reject_new_passphrase(new_passphrase)?;
        let mut account = MajikKey::from_mjkkey(&bytes).map_err(|_| BridgeError::sdk())?;
        if let Some(label) = label.filter(|value| !value.trim().is_empty()) {
            account.update_label(label).map_err(|_| {
                BridgeError::new(
                    "invalid_account_label",
                    "The imported key name exceeds the 256-character limit.",
                )
            })?;
        }
        return Ok(json!({
            "format": "mjkkey",
            "account": store.insert(account)?,
            "restored_existing_account": true
        }));
    }

    if looks_like_png(&bytes) {
        return Err(BridgeError::new(
            "unsupported_format",
            "MajikByte PNG restore is not available until a Rust PngCodec passes TypeScript/Rust interoperability tests.",
        ));
    }

    if looks_like_zip(&bytes) {
        if zip_contains_png(&bytes)? {
            return Err(BridgeError::new(
                "png_codec_required",
                "This ZIP contains a PNG recovery payload. Import is refused until the Rust MajikByte codec can validate the PNG and compare it with backup.json.",
            ));
        }

        let backup = MajikKeyBackup::from_zip(&bytes, None).map_err(|_| {
            BridgeError::new(
                "invalid_recovery_zip",
                "The ZIP does not contain a valid supported mnemonic recovery backup.",
            )
        })?;
        return create_recovered_account(
            store,
            backup,
            new_passphrase,
            label,
            language_override,
            requested_keys,
        );
    }

    let kind = classify_json(&bytes)?;
    let text = Zeroizing::new(String::from_utf8(std::mem::take(&mut *bytes)).map_err(|_| {
        BridgeError::new("invalid_encoding", "The Majik Key JSON file must be UTF-8.")
    })?);

    match kind {
        ImportKind::EncryptedAccount => {
            reject_new_passphrase(new_passphrase)?;
            let mut account =
                MajikKey::from_json_str(text.as_str()).map_err(|_| BridgeError::sdk())?;
            if let Some(label) = label.filter(|value| !value.trim().is_empty()) {
                account.update_label(label).map_err(|_| {
                    BridgeError::new(
                        "invalid_account_label",
                        "The imported key name exceeds the 256-character limit.",
                    )
                })?;
            }
            Ok(json!({
                "format": "encrypted_account_json",
                "account": store.insert(account)?,
                "restored_existing_account": true
            }))
        }
        ImportKind::MnemonicBackup => {
            let backup = MajikKeyBackup::from_json_str(text.as_str()).map_err(|_| {
                BridgeError::new(
                    "invalid_recovery_backup",
                    "The JSON is not a valid Majik Key mnemonic recovery backup.",
                )
            })?;
            create_recovered_account(
                store,
                backup,
                new_passphrase,
                label,
                language_override,
                requested_keys,
            )
        }
    }
}

fn create_recovered_account(
    store: &mut AccountStore,
    backup: MajikKeyBackup,
    new_passphrase: Option<&SecretString>,
    label: Option<&str>,
    language_override: Option<&str>,
    requested_keys: &[String],
) -> Result<Value, BridgeError> {
    let new_passphrase = new_passphrase.ok_or_else(|| {
        BridgeError::new(
            "new_passphrase_required",
            "A recovery backup requires a new vault passphrase to create an encrypted local account.",
        )
    })?;

    let mnemonic_json = backup.to_json();
    if !matches!(mnemonic_json.seed.len(), 12 | 24) {
        return Err(BridgeError::new(
            "invalid_word_count",
            "Only 12-word and 24-word recovery backups are supported.",
        ));
    }
    let language = match language_override {
        Some(value) => parse_language(value)?,
        None => mnemonic_json.language.unwrap_or(MnemonicLanguage::En),
    };
    let options = MajikKeyCreateOptions {
        mnemonic_language: Some(language),
        keys: resolve_optional_signing_keys(requested_keys)?,
        ..MajikKeyCreateOptions::default()
    };
    let account =
        MajikKey::from_mnemonic_json(&mnemonic_json, new_passphrase.as_str(), label, &options)
            .map_err(|_| {
                BridgeError::new(
        "invalid_recovery_backup",
        "The recovery phrase could not be validated or used to create the local account.",
    )
            })?;

    Ok(json!({
        "format": "mnemonic_recovery",
        "account": store.insert(account)?,
        "restored_from_recovery": true,
        "warning": "This backup contains plaintext recovery words. Keep the original backup private and offline."
    }))
}

fn reject_new_passphrase(passphrase: Option<&SecretString>) -> Result<(), BridgeError> {
    if passphrase.is_some() {
        return Err(BridgeError::new(
            "unexpected_new_passphrase",
            "Encrypted account JSON and MJKKEY preserve the existing vault. Import the account locked, then unlock it with its existing passphrase.",
        ));
    }
    Ok(())
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum ImportKind {
    EncryptedAccount,
    MnemonicBackup,
}

fn classify_json(bytes: &[u8]) -> Result<ImportKind, BridgeError> {
    let mut value: Value = serde_json::from_slice(bytes).map_err(|_| {
        BridgeError::new(
            "unrecognized_format",
            "The file is not a supported Majik Key account or recovery JSON artifact.",
        )
    })?;

    let (has_recovery_shape, has_account_shape) = value
        .as_object()
        .map(|object| {
            (
                object.contains_key("seed") && object.contains_key("id"),
                object.contains_key("fingerprint")
                    && object.contains_key("salt")
                    && object.contains_key("backup"),
            )
        })
        .unwrap_or((false, false));

    // Recovery JSON contains plaintext words. Clear the parsed probe before returning.
    zeroize_json_value(&mut value);

    match (has_recovery_shape, has_account_shape) {
        (true, false) => Ok(ImportKind::MnemonicBackup),
        (false, true) => Ok(ImportKind::EncryptedAccount),
        _ => Err(BridgeError::new(
            "unrecognized_format",
            "The JSON schema is not a supported mnemonic backup or encrypted account. File extensions are not used to guess the format.",
        )),
    }
}

/// Rejects PNG-bearing ZIPs before the upstream parser can choose its JSON fallback.
/// This protects the integrity rule that a co-packaged PNG and JSON must both be checked.
fn zip_contains_png(bytes: &[u8]) -> Result<bool, BridgeError> {
    let mut archive = ZipArchive::new(Cursor::new(bytes))
        .map_err(|_| BridgeError::new("invalid_zip", "The recovery ZIP archive is malformed."))?;
    if archive.len() > MAX_ZIP_ENTRIES {
        return Err(BridgeError::new(
            "invalid_zip",
            "The recovery ZIP contains too many entries.",
        ));
    }

    let mut total_uncompressed = 0u64;
    for index in 0..archive.len() {
        let mut entry = archive.by_index(index).map_err(|_| {
            BridgeError::new(
                "invalid_zip",
                "A recovery ZIP entry could not be inspected.",
            )
        })?;
        if entry.is_dir() {
            continue;
        }

        let uncompressed = entry.size();
        let compressed = entry.compressed_size();
        if uncompressed > MAX_ZIP_ENTRY_BYTES {
            return Err(BridgeError::new(
                "invalid_zip",
                "A recovery ZIP entry exceeds the size limit.",
            ));
        }
        total_uncompressed = total_uncompressed
            .checked_add(uncompressed)
            .ok_or_else(|| {
                BridgeError::new(
                    "invalid_zip",
                    "The recovery ZIP size calculation overflowed.",
                )
            })?;
        if total_uncompressed > MAX_ZIP_TOTAL_BYTES {
            return Err(BridgeError::new(
                "invalid_zip",
                "The recovery ZIP exceeds the total uncompressed size limit.",
            ));
        }
        if (uncompressed > 0 && compressed == 0)
            || (compressed > 0
                && uncompressed > compressed.saturating_mul(MAX_ZIP_COMPRESSION_RATIO))
        {
            return Err(BridgeError::new(
                "invalid_zip",
                "A recovery ZIP entry exceeds the allowed compression ratio.",
            ));
        }

        let mut signature = [0u8; 8];
        let read = entry.read(&mut signature).map_err(|_| {
            BridgeError::new(
                "invalid_zip",
                "A recovery ZIP entry could not be decompressed.",
            )
        })?;
        if read == signature.len() && signature == [0x89, b'P', b'N', b'G', 0x0d, 0x0a, 0x1a, 0x0a]
        {
            return Ok(true);
        }
    }
    Ok(false)
}

fn validate_recovery_word_count(mnemonic: &str) -> Result<(), BridgeError> {
    let word_count = mnemonic.split_whitespace().count();
    if matches!(word_count, 12 | 24) {
        Ok(())
    } else {
        Err(BridgeError::new(
            "invalid_word_count",
            "Only 12-word and 24-word recovery phrases are supported.",
        ))
    }
}

fn resolve_optional_signing_keys(requested: &[String]) -> Result<Vec<KeyId>, BridgeError> {
    let supported = MajikKey::supported_keys();
    let mut resolved = Vec::with_capacity(requested.len());
    for value in requested {
        let id = KeyId::parse(value).ok_or_else(|| {
            BridgeError::new(
                "unsupported_signing_key",
                "One of the selected signing algorithms is not recognized by this Majik Key SDK version.",
            )
        })?;
        if !supported.contains(&id)
            || SignatureHandlerRegistry::get(value).is_none()
            || !(value.starts_with("classic:") || value.starts_with("pq:"))
        {
            return Err(BridgeError::new(
                "unsupported_signing_key",
                "Only implemented, supported signing algorithms can be added to a new account. Key-agreement, encryption, ML-KEM, and Web3 wallet options are not selectable here.",
            ));
        }
        if resolved.contains(&id) {
            return Err(BridgeError::new(
                "duplicate_signing_key",
                "A signing algorithm may only be selected once.",
            ));
        }
        resolved.push(id);
    }
    Ok(resolved)
}

fn parse_language(value: &str) -> Result<MnemonicLanguage, BridgeError> {
    match value {
        "en" => Ok(MnemonicLanguage::En),
        "fr" => Ok(MnemonicLanguage::Fr),
        "es" => Ok(MnemonicLanguage::Es),
        "it" => Ok(MnemonicLanguage::It),
        "ja" => Ok(MnemonicLanguage::Ja),
        "ko" => Ok(MnemonicLanguage::Ko),
        "czech" => Ok(MnemonicLanguage::Czech),
        "pt" => Ok(MnemonicLanguage::Pt),
        "zh-cn" => Ok(MnemonicLanguage::ZhCn),
        "zh-tw" => Ok(MnemonicLanguage::ZhTw),
        _ => Err(BridgeError::new(
            "unsupported_language",
            "The requested BIP-39 wordlist language is not supported by this Majik Key SDK version.",
        )),
    }
}

fn capabilities() -> Value {
    let supported_keys = MajikKey::supported_keys();
    let signing_algorithms = SignatureHandlerRegistry::list()
        .iter()
        .filter(|algorithm| {
            KeyId::parse(algorithm.id).is_some_and(|id| supported_keys.contains(&id))
        })
        .map(|algorithm| {
            json!({
                "id": algorithm.id,
                "name": algorithm.name,
                "family": if algorithm.id.starts_with("classic:") { "classic" } else { "pq" },
                "standard": algorithm.standard,
                "signature_bytes": algorithm.signature_bytes,
            })
        })
        .collect::<Vec<_>>();
    let signature_profiles = vec![
        json!({
            "id": "hybrid-standard",
            "label": "Hybrid Standard",
            "description": "Recommended for most signing. Combines Ed25519 with ML-DSA-87.",
            "algorithms": SIGNATURE_PROFILE_HYBRID_STANDARD_ALGORITHMS,
        }),
        json!({
            "id": "hybrid-light",
            "label": "Hybrid Light",
            "description": "A lighter hybrid option using Ed25519 with ML-DSA-44.",
            "algorithms": SIGNATURE_PROFILE_HYBRID_LIGHT_ALGORITHMS,
        }),
        json!({
            "id": "pq-hybrid-compact",
            "label": "PQ Hybrid Compact",
            "description": "Combines two post-quantum signatures with a smaller hash-based signature.",
            "algorithms": SIGNATURE_PROFILE_PQ_HYBRID_COMPACT_ALGORITHMS,
        }),
        json!({
            "id": "maximum-pq",
            "label": "Maximum Post-Quantum",
            "description": "Combines ML-DSA-87 with a higher-category hash-based signature.",
            "algorithms": SIGNATURE_PROFILE_MAXIMUM_PQ_ALGORITHMS,
        }),
    ];
    json!({
        "protocol_version": PROTOCOL_VERSION,
        "bridge_version": env!("CARGO_PKG_VERSION"),
        "key_sdk": "majik-key 1.4.0",
        "signature_sdk": "majik-signature 2.3.0",
        "supported_mnemonic_word_counts": [12, 24],
        "supported_mnemonic_languages": MnemonicLanguage::ALL.iter().map(MnemonicLanguage::as_str).collect::<Vec<_>>(),
        "supported_key_ids": supported_keys.iter().map(KeyId::as_str).collect::<Vec<_>>(),
        "supported_signing_algorithms": signing_algorithms,
        "signature_profiles": signature_profiles,
        "default_hybrid_signing_keys": REQUIRED_SIGNING_KEYS.iter().map(KeyId::as_str).collect::<Vec<_>>(),
        "import_formats": {
            "mnemonic_backup_json": true,
            "encrypted_account_json": true,
            "mjkkey": true,
            "zip_without_png": true,
            "zip_with_png": false,
            "majikbyte_png": false
        },
        "signing_commands": true,
        "writer_detached_signing": true,
        "libreoffice_file_detached_signing": true,
        "verification_commands": true,
        "writer_detached_verification": true,
        "libreoffice_file_detached_verification": true,
        "trusted_contact_store": true,
        "trusted_contact_management": true,
        "trusted_contact_public_key_search": true,
        "max_trusted_contacts": 256,
        "verification_modes": ["tofu", "account", "contact"],
        "max_document_bytes": crate::document::MAX_DOCUMENT_BYTES,
        "supported_document_modules": ["writer", "calc", "impress", "draw"],
        "account_storage": "sqlcipher_database_with_passphrase_encrypted_mjkkey_blobs",
        "data_export": true,
        "secrets_transport": "stdin_jsonl_only"
    })
}

pub(crate) fn zeroize_json_value(value: &mut Value) {
    match value {
        Value::String(text) => text.zeroize(),
        Value::Array(items) => items.iter_mut().for_each(zeroize_json_value),
        Value::Object(items) => items.values_mut().for_each(zeroize_json_value),
        _ => {}
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn json_import_detection_uses_schema_not_filename() {
        assert_eq!(
            classify_json(br#"{"id":"backup-id","seed":["alpha","bravo"]}"#).unwrap(),
            ImportKind::MnemonicBackup
        );
        assert_eq!(
            classify_json(br#"{"fingerprint":"f","salt":"s","backup":"b"}"#).unwrap(),
            ImportKind::EncryptedAccount
        );
    }

    #[test]
    fn ambiguous_or_incomplete_json_is_rejected() {
        assert!(classify_json(br#"{"id":"x"}"#).is_err());
        assert!(classify_json(br#"[]"#).is_err());
        assert!(classify_json(br#"not-json"#).is_err());
        assert!(classify_json(
            br#"{"id":"x","seed":[],"fingerprint":"f","salt":"s","backup":"b"}"#
        )
        .is_err());
    }

    #[test]
    fn default_hybrid_profile_requires_both_signing_key_ids() {
        assert_eq!(
            REQUIRED_SIGNING_KEYS
                .iter()
                .map(KeyId::as_str)
                .collect::<Vec<_>>(),
            vec!["classic:ed25519", "pq:ml-dsa-87"]
        );
    }

    #[test]
    fn account_provisioning_accepts_supported_signatures_and_rejects_kem_or_web3() {
        assert_eq!(
            resolve_optional_signing_keys(&["pq:ml-dsa-65".to_owned()])
                .expect("supported post-quantum signature key"),
            vec![KeyId::MlDsa65]
        );
        assert_eq!(
            resolve_optional_signing_keys(&["pq:ml-kem-768".to_owned()])
                .expect_err("ML-KEM is an encryption key, not a signature algorithm")
                .code,
            "unsupported_signing_key"
        );
        assert_eq!(
            resolve_optional_signing_keys(&["web3:eth".to_owned()])
                .expect_err("Web3 wallet keys are not signing-algorithm choices")
                .code,
            "unsupported_signing_key"
        );
    }

    #[test]
    fn capability_signing_catalog_contains_only_registered_signature_algorithms() {
        let catalog = capabilities();
        let algorithms = catalog["supported_signing_algorithms"]
            .as_array()
            .expect("signing algorithm catalog");
        assert!(!algorithms.is_empty());
        for algorithm in algorithms {
            let id = algorithm["id"].as_str().expect("algorithm ID");
            assert!(id.starts_with("classic:") || id.starts_with("pq:"));
            assert!(SignatureHandlerRegistry::get(id).is_some());
            assert!(!id.contains("ml-kem"));
        }
        assert!(algorithms
            .iter()
            .all(|item| item["family"].as_str() != Some("web3")));
    }

    #[test]
    fn direct_recovery_phrase_must_have_twelve_or_twenty_four_words() {
        assert!(validate_recovery_word_count("word ".repeat(12).trim()).is_ok());
        assert!(validate_recovery_word_count("word ".repeat(24).trim()).is_ok());
        assert!(validate_recovery_word_count("word ".repeat(15).trim()).is_err());
    }

    #[test]
    fn zip_preflight_detects_png_payloads_without_decoding_them() {
        use std::io::Write;
        use zip::{write::SimpleFileOptions, CompressionMethod, ZipWriter};

        let mut cursor = Cursor::new(Vec::new());
        {
            let mut writer = ZipWriter::new(&mut cursor);
            let options =
                SimpleFileOptions::default().compression_method(CompressionMethod::Stored);
            writer
                .start_file("backup.png", options)
                .expect("start PNG entry");
            writer
                .write_all(&[0x89, b'P', b'N', b'G', 0x0d, 0x0a, 0x1a, 0x0a])
                .expect("write PNG signature");
            writer.finish().expect("finish ZIP");
        }

        assert!(zip_contains_png(&cursor.into_inner()).expect("inspect ZIP"));
    }

    #[test]
    fn zip_preflight_allows_archives_without_png_payloads() {
        use std::io::Write;
        use zip::{write::SimpleFileOptions, CompressionMethod, ZipWriter};

        let mut cursor = Cursor::new(Vec::new());
        {
            let mut writer = ZipWriter::new(&mut cursor);
            let options =
                SimpleFileOptions::default().compression_method(CompressionMethod::Stored);
            writer
                .start_file("backup.json", options)
                .expect("start JSON entry");
            writer.write_all(b"{}").expect("write JSON entry");
            writer.finish().expect("finish ZIP");
        }

        assert!(!zip_contains_png(&cursor.into_inner()).expect("inspect ZIP"));
    }

    #[test]
    fn language_mapping_matches_majik_key_wordlists() {
        assert_eq!(parse_language("en").unwrap(), MnemonicLanguage::En);
        assert_eq!(parse_language("zh-cn").unwrap(), MnemonicLanguage::ZhCn);
        assert!(parse_language("fil").is_err());
    }

    #[test]
    fn detached_verification_sidecar_path_is_optional_for_existing_clients() {
        let adjacent_request: Request = serde_json::from_str(
            r#"{"protocol_version":1,"op":"verify_document_detached","source_path":"/tmp/report.odt"}"#,
        )
        .expect("parse legacy adjacent-sidecar request");
        match adjacent_request.operation {
            Operation::VerifyDocumentDetached {
                source_path,
                sidecar_path,
                verification_mode,
                ..
            } => {
                assert_eq!(source_path, "/tmp/report.odt");
                assert!(sidecar_path.is_none());
                assert_eq!(verification_mode, "tofu");
            }
            _ => panic!("expected detached verification operation"),
        }

        let selected_request: Request = serde_json::from_str(
            r#"{"protocol_version":1,"op":"verify_document_detached","source_path":"/tmp/report.odt","sidecar_path":"/tmp/recovered.mjksig"}"#,
        )
        .expect("parse selected-sidecar request");
        match selected_request.operation {
            Operation::VerifyDocumentDetached { sidecar_path, .. } => {
                assert_eq!(sidecar_path.as_deref(), Some("/tmp/recovered.mjksig"));
            }
            _ => panic!("expected detached verification operation"),
        }
    }

    #[test]
    fn historical_verification_sidecar_path_is_optional_for_existing_clients() {
        let request: Request = serde_json::from_str(
            r#"{"protocol_version":1,"op":"verify_document_revision_history","source_path":"/tmp/report.odt","revision_paths":["/tmp/report-v1.odt"]}"#,
        )
        .expect("parse legacy revision-history request");
        match request.operation {
            Operation::VerifyDocumentRevisionHistory {
                revision_paths,
                sidecar_path,
                ..
            } => {
                assert_eq!(revision_paths, vec!["/tmp/report-v1.odt".to_owned()]);
                assert!(sidecar_path.is_none());
            }
            _ => panic!("expected revision-history operation"),
        }
    }

    #[test]
    fn sensitive_response_values_are_zeroized_recursively_before_drop() {
        let mut response = json!({
            "mnemonic": "synthetic recovery phrase sentinel",
            "nested": {
                "passphrase": "synthetic passphrase sentinel",
                "items": ["synthetic export sentinel", 7]
            },
            "non_secret_flag": true
        });

        zeroize_json_value(&mut response);

        assert_eq!(response["mnemonic"], "");
        assert_eq!(response["nested"]["passphrase"], "");
        assert_eq!(response["nested"]["items"][0], "");
        assert_eq!(response["nested"]["items"][1], 7);
        assert_eq!(response["non_secret_flag"], true);
    }

    #[test]
    fn secret_fields_reject_non_string_json_values() {
        let number: Result<SecretString, _> = serde_json::from_str("123");
        let boolean: Result<SecretString, _> = serde_json::from_str("true");
        let array: Result<SecretString, _> = serde_json::from_str(r#"["phrase"]"#);

        assert!(number.is_err());
        assert!(boolean.is_err());
        assert!(array.is_err());
    }
}

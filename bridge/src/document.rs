//! Bounded-memory detached signing of saved local documents.
//!
//! This module deliberately hashes the exact bytes from the source file. It does not
//! strip existing embedded envelopes or rewrite the original document.

use std::{
    ffi::OsString,
    fs::{self, File, Metadata},
    io::{Read, Seek, SeekFrom, Write},
    path::{Path, PathBuf},
    time::SystemTime,
};

use majik_key::MajikKey;
use majik_signature::{
    core::hash::streaming::StreamingHashOptions,
    protocol::v2::{ExpectedSignerV2, MajikSignatureEnvelopeV2},
    BatchSignModeV2, BatchSignOptionsV2, BatchSignResultV2, BatchStreamingOptionsV2,
    MajikSignature, StreamingBatchFileInputV2,
};
use serde_json::{json, Value};
use tempfile::NamedTempFile;

use crate::BridgeError;

/// Maximum accepted source document size. The SDK reads the file incrementally.
pub(crate) const MAX_DOCUMENT_BYTES: u64 = 100 * 1024 * 1024 * 1024;
const HASH_CHUNK_BYTES: usize = 1024 * 1024;

/// Sign one absolute local document path and atomically create a filename-suffixed MJKSIG sidecar.
pub(crate) fn sign_document_detached(
    source_path: &str,
    key: &MajikKey,
) -> Result<Value, BridgeError> {
    let path = resolve_source_path(source_path)?;
    let mut source = open_source_file(&path)?;
    let before = source
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    validate_regular_file(&before)?;

    if before.len() > MAX_DOCUMENT_BYTES {
        return Err(BridgeError::new(
            "document_too_large",
            "The document exceeds the 100 GiB signing limit.",
        ));
    }

    let signing_options = BatchSignOptionsV2 {
        mode: Some(BatchSignModeV2::Separate),
        continue_on_error: false,
        ..Default::default()
    };
    let mut inputs = [StreamingBatchFileInputV2 {
        // This is an internal manifest identifier, not a user-controlled filesystem path.
        path: "writer-document".to_owned(),
        reader: &mut source,
        total_bytes: Some(before.len()),
        mime_type: None,
    }];
    let mut streaming = BatchStreamingOptionsV2 {
        chunk_size: HASH_CHUNK_BYTES,
        max_bytes_per_file: Some(MAX_DOCUMENT_BYTES),
        cancellation: None,
        on_progress: None,
    };

    let signed = MajikSignature::sign_batch_detached_stream(
        &mut inputs,
        key,
        Some(&signing_options),
        &mut streaming,
    )
    .map_err(|_| {
        BridgeError::new(
            "document_signing_failed",
            "Majik Signature could not sign the saved document. Check the file and key, then try again.",
        )
    })?;

    drop(inputs);

    // The SDK consumes the reader through EOF. Detect in-place edits and path replacement
    // before any sidecar is committed.
    let after_open = source
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    let current_path_file = open_source_file(&path)?;
    let after_path = current_path_file
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;

    if !same_file_identity(&before, &after_open)
        || !same_file_identity(&before, &after_path)
        || !same_file_state(&before, &after_open)
        || !same_file_state(&before, &after_path)
        || after_open.len() != before.len()
    {
        return Err(BridgeError::new(
            "document_changed_during_signing",
            "The document changed while it was being signed. No sidecar was written; save it again and retry.",
        ));
    }

    let signature_blob = match signed {
        BatchSignResultV2::Separate {
            mut signatures,
            failures,
        } => {
            if !failures.is_empty() || signatures.len() != 1 {
                return Err(BridgeError::new(
                    "document_signing_failed",
                    "The Rust signing SDK did not return exactly one detached signature.",
                ));
            }
            signatures.pop().expect("one signature was checked").blob
        }
        BatchSignResultV2::Map { .. } => {
            return Err(BridgeError::new(
                "document_signing_failed",
                "The Rust signing SDK returned an unexpected batch output mode.",
            ));
        }
    };

    let sidecar_path = sidecar_path_for(&path)?;
    write_sidecar_noclobber(&sidecar_path, &signature_blob)?;

    Ok(json!({
        "signed": true,
        "format": "application/vnd.majikah.mjksig",
        "sidecar_path": sidecar_path.to_string_lossy().as_ref(),
        "bytes_processed": before.len(),
        "signer_id": key.fingerprint().to_string(),
        "source_modified": false
    }))
}

fn resolve_source_path(source_path: &str) -> Result<PathBuf, BridgeError> {
    let requested = Path::new(source_path);
    if !requested.is_absolute() {
        return Err(BridgeError::new(
            "invalid_document_path",
            "The signing source must be an absolute local file path.",
        ));
    }
    let file_name = requested.file_name().ok_or_else(|| {
        BridgeError::new(
            "invalid_document_path",
            "The signing source path is invalid.",
        )
    })?;
    let parent = requested.parent().ok_or_else(|| {
        BridgeError::new(
            "invalid_document_path",
            "The signing source path is invalid.",
        )
    })?;
    let canonical_parent = fs::canonicalize(parent).map_err(|_| {
        BridgeError::new(
            "document_not_found",
            "The saved document could not be found at its local path.",
        )
    })?;
    let resolved = canonical_parent.join(file_name);
    let metadata = fs::symlink_metadata(&resolved).map_err(|_| {
        BridgeError::new(
            "document_not_found",
            "The saved document could not be found at its local path.",
        )
    })?;
    if metadata.file_type().is_symlink() || !metadata.is_file() {
        return Err(BridgeError::new(
            "document_not_regular",
            "Only regular local document files can be signed.",
        ));
    }
    Ok(resolved)
}

fn open_source_file(path: &Path) -> Result<File, BridgeError> {
    #[cfg(unix)]
    {
        use rustix::fs::{open, Mode, OFlags};
        let descriptor = open(
            path,
            OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC,
            Mode::empty(),
        )
        .map_err(|_| {
            BridgeError::new(
                "document_open_failed",
                "The saved document could not be opened safely.",
            )
        })?;
        let file = File::from(descriptor);
        let metadata = file
            .metadata()
            .map_err(|_| document_error("document_metadata_failed"))?;
        validate_regular_file(&metadata)?;
        Ok(file)
    }

    #[cfg(windows)]
    {
        use std::{
            fs::OpenOptions,
            os::windows::fs::{MetadataExt, OpenOptionsExt},
        };
        use windows_sys::Win32::Storage::FileSystem::{
            FILE_ATTRIBUTE_REPARSE_POINT, FILE_FLAG_OPEN_REPARSE_POINT,
        };

        let mut options = OpenOptions::new();
        options
            .read(true)
            .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT);
        let file = options.open(path).map_err(|_| {
            BridgeError::new(
                "document_open_failed",
                "The saved document could not be opened safely.",
            )
        })?;
        let metadata = file
            .metadata()
            .map_err(|_| document_error("document_metadata_failed"))?;
        if metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return Err(BridgeError::new(
                "document_not_regular",
                "Symbolic links and reparse-point files cannot be signed.",
            ));
        }
        validate_regular_file(&metadata)?;
        Ok(file)
    }

    #[cfg(not(any(unix, windows)))]
    {
        let file = File::open(path).map_err(|_| {
            BridgeError::new(
                "document_open_failed",
                "The saved document could not be opened safely.",
            )
        })?;
        let metadata = file
            .metadata()
            .map_err(|_| document_error("document_metadata_failed"))?;
        validate_regular_file(&metadata)?;
        Ok(file)
    }
}

fn validate_regular_file(metadata: &Metadata) -> Result<(), BridgeError> {
    if !metadata.is_file() {
        return Err(BridgeError::new(
            "document_not_regular",
            "Only regular local document files can be signed.",
        ));
    }
    Ok(())
}

/// Compare stable file identity using APIs available on the supported stable toolchains.
fn same_file_identity(before: &Metadata, after: &Metadata) -> bool {
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        before.dev() == after.dev() && before.ino() == after.ino()
    }

    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        before.creation_time() == after.creation_time()
            && before.file_attributes()
                & windows_sys::Win32::Storage::FileSystem::FILE_ATTRIBUTE_REPARSE_POINT
                == 0
            && after.file_attributes()
                & windows_sys::Win32::Storage::FileSystem::FILE_ATTRIBUTE_REPARSE_POINT
                == 0
    }

    #[cfg(not(any(unix, windows)))]
    {
        before.len() == after.len()
    }
}

fn same_file_state(before: &Metadata, after: &Metadata) -> bool {
    before.len() == after.len() && modified_time(before) == modified_time(after)
}

fn modified_time(metadata: &Metadata) -> Option<SystemTime> {
    metadata.modified().ok()
}

fn sidecar_path_for(source: &Path) -> Result<PathBuf, BridgeError> {
    let file_name = source.file_name().ok_or_else(|| {
        BridgeError::new("invalid_document_path", "The document filename is invalid.")
    })?;
    let mut sidecar_name = OsString::from(file_name);
    sidecar_name.push(".mjksig");
    Ok(source
        .parent()
        .ok_or_else(|| {
            BridgeError::new(
                "invalid_document_path",
                "The document directory is invalid.",
            )
        })?
        .join(sidecar_name))
}

fn write_sidecar_noclobber(path: &Path, bytes: &[u8]) -> Result<(), BridgeError> {
    match fs::symlink_metadata(path) {
        Ok(_) => {
            return Err(BridgeError::new(
                "sidecar_exists",
                "A detached .mjksig sidecar already exists. It was not overwritten.",
            ))
        }
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
        Err(_) => return Err(document_error("sidecar_write_failed")),
    }

    let parent = path
        .parent()
        .ok_or_else(|| document_error("sidecar_write_failed"))?;
    let mut temporary =
        NamedTempFile::new_in(parent).map_err(|_| document_error("sidecar_write_failed"))?;
    temporary
        .write_all(bytes)
        .and_then(|_| temporary.as_file().sync_all())
        .map_err(|_| document_error("sidecar_write_failed"))?;

    temporary.persist_noclobber(path).map_err(|error| {
        if error.error.kind() == std::io::ErrorKind::AlreadyExists || path.exists() {
            BridgeError::new(
                "sidecar_exists",
                "A detached .mjksig sidecar already exists. It was not overwritten.",
            )
        } else {
            document_error("sidecar_write_failed")
        }
    })?;
    Ok(())
}

fn document_error(code: &'static str) -> BridgeError {
    let message = match code {
        "document_metadata_failed" => "The saved document metadata could not be read.",
        "sidecar_write_failed" => "The detached signature sidecar could not be written safely.",
        _ => "The local document operation could not be completed.",
    };
    BridgeError::new(code, message)
}

/// Maximum accepted detached sidecar size. The document itself is streamed.
const MAX_SIGNATURE_SIDECAR_BYTES: u64 = 16 * 1024 * 1024;
/// Bound signer-record processing so one sidecar cannot trigger unbounded full-file passes.
const MAX_SIGNATURE_RECORDS: usize = 32;

/// Verify the adjacent detached sidecar against the exact saved document bytes.
///
/// The selected local Majik Key is an independent trust source only for records whose
/// signer fingerprint matches it. Other signature records are checked against the public
/// keys carried by those records and are explicitly labeled as embedded/untrusted.
pub(crate) fn verify_document_detached(
    source_path: &str,
    trusted_key: Option<&MajikKey>,
    trusted_signers: &[ExpectedSignerV2],
) -> Result<Value, BridgeError> {
    let path = resolve_source_path(source_path)?;
    let sidecar_path = sidecar_path_for(&path)?;

    let mut source = open_source_file(&path)?;
    let source_before = source
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    validate_regular_file(&source_before)?;
    if source_before.len() > MAX_DOCUMENT_BYTES {
        return Err(BridgeError::new(
            "document_too_large",
            "The document exceeds the 100 GiB verification limit.",
        ));
    }

    match fs::symlink_metadata(&sidecar_path) {
        Ok(metadata) if metadata.file_type().is_symlink() || !metadata.is_file() => {
            return Err(BridgeError::new(
                "signature_sidecar_not_regular",
                "The adjacent .mjksig sidecar must be a regular local file, not a link or special file.",
            ));
        }
        Ok(_) => {}
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            return Err(BridgeError::new(
                "signature_sidecar_missing",
                "No adjacent .mjksig sidecar was found for this Writer document.",
            ));
        }
        Err(_) => {
            return Err(BridgeError::new(
                "signature_sidecar_unavailable",
                "The adjacent .mjksig sidecar could not be inspected.",
            ));
        }
    }

    let mut sidecar = open_source_file(&sidecar_path).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_open_failed",
            "The adjacent .mjksig sidecar could not be opened safely.",
        )
    })?;
    let sidecar_before = sidecar.metadata().map_err(|_| {
        BridgeError::new(
            "signature_sidecar_read_failed",
            "The adjacent .mjksig sidecar metadata could not be read.",
        )
    })?;
    validate_regular_file(&sidecar_before).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_not_regular",
            "The adjacent .mjksig sidecar is not a regular local file.",
        )
    })?;
    if sidecar_before.len() == 0 || sidecar_before.len() > MAX_SIGNATURE_SIDECAR_BYTES {
        return Err(BridgeError::new(
            "signature_sidecar_size_invalid",
            "The adjacent .mjksig sidecar is empty or exceeds the 16 MiB safety limit.",
        ));
    }

    let mut sidecar_bytes = Vec::with_capacity(sidecar_before.len() as usize);
    (&mut sidecar)
        .take(MAX_SIGNATURE_SIDECAR_BYTES + 1)
        .read_to_end(&mut sidecar_bytes)
        .map_err(|_| {
            BridgeError::new(
                "signature_sidecar_read_failed",
                "The adjacent .mjksig sidecar could not be read.",
            )
        })?;
    if sidecar_bytes.len() as u64 > MAX_SIGNATURE_SIDECAR_BYTES {
        return Err(BridgeError::new(
            "signature_sidecar_size_invalid",
            "The adjacent .mjksig sidecar exceeds the 16 MiB safety limit.",
        ));
    }
    let sidecar_after = sidecar.metadata().map_err(|_| {
        BridgeError::new(
            "signature_sidecar_read_failed",
            "The adjacent .mjksig sidecar metadata could not be rechecked.",
        )
    })?;
    let sidecar_path_file = open_source_file(&sidecar_path).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_changed",
            "The adjacent .mjksig sidecar path changed while it was being read.",
        )
    })?;
    let sidecar_path_after = sidecar_path_file.metadata().map_err(|_| {
        BridgeError::new(
            "signature_sidecar_read_failed",
            "The adjacent .mjksig sidecar path could not be rechecked.",
        )
    })?;
    if !same_file_identity(&sidecar_before, &sidecar_after)
        || !same_file_identity(&sidecar_before, &sidecar_path_after)
        || !same_file_state(&sidecar_before, &sidecar_after)
        || !same_file_state(&sidecar_before, &sidecar_path_after)
    {
        return Err(BridgeError::new(
            "signature_sidecar_changed",
            "The .mjksig sidecar changed while it was being read. No verification result was produced.",
        ));
    }

    let envelope = MajikSignatureEnvelopeV2::from_mjksig(&sidecar_bytes).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_invalid",
            "The adjacent .mjksig sidecar is malformed, unsupported, or failed structural validation.",
        )
    })?;
    envelope.validate().map_err(|_| {
        BridgeError::new(
            "signature_envelope_invalid",
            "The detached signature envelope failed structural validation.",
        )
    })?;

    if envelope.file_versions().len() > 1 {
        return Err(BridgeError::new(
            "revision_history_not_supported",
            "This verification workflow does not yet verify sidecars containing multiple historical document revisions.",
        ));
    }

    let records = envelope.signatures();
    if records.is_empty() {
        return Err(BridgeError::new(
            "signature_records_missing",
            "The detached signature envelope contains no signer records.",
        ));
    }
    if records.len() > MAX_SIGNATURE_RECORDS {
        return Err(BridgeError::new(
            "signature_records_exceeded",
            "The detached signature envelope exceeds the 32-signer verification limit.",
        ));
    }

    let policy_integrity = envelope.verify_policy_integrity();
    let revision_integrity = envelope.verify_signature_revision_integrity();
    let version_chain_integrity = envelope.verify_version_chain_integrity();
    let seal_integrity = if envelope.is_sealed() {
        Some(envelope.verify_seal())
    } else {
        None
    };

    let mut signer_results = Vec::with_capacity(records.len());
    let mut trusted_signer_count = 0usize;
    let mut caller_signer_count = 0usize;
    let mut stored_signer_count = 0usize;
    let mut cryptographic_failures = 0usize;

    for record in records {
        let signer_id = record.signer_id().to_owned();
        let algorithms = record.algorithms();
        let caller_signer = trusted_key
            .filter(|key| key.fingerprint() == signer_id.as_str())
            .and_then(|key| {
                MajikSignature::expected_signer_from_key_with_algorithms(key, &algorithms).ok()
            });
        let stored_signer = if caller_signer.is_none() {
            trusted_signers
                .iter()
                .find(|signer| signer.signer_id == signer_id)
                .and_then(|signer| {
                    let mut keys = Vec::with_capacity(algorithms.len());
                    for algorithm in &algorithms {
                        keys.push(
                            signer
                                .keys
                                .iter()
                                .find(|key| key.id == algorithm.as_str())?
                                .clone(),
                        );
                    }
                    keys.sort_by(|left, right| left.id.cmp(&right.id));
                    Some(ExpectedSignerV2 {
                        signer_id: signer_id.clone(),
                        keys,
                    })
                })
        } else {
            None
        };
        let (expected_signer, key_source) = if let Some(signer) = caller_signer {
            caller_signer_count += 1;
            trusted_signer_count += 1;
            (signer, "caller")
        } else if let Some(signer) = stored_signer {
            stored_signer_count += 1;
            trusted_signer_count += 1;
            (signer, "trusted_store")
        } else {
            (
                ExpectedSignerV2 {
                    signer_id: signer_id.clone(),
                    keys: record.to_json().keys,
                },
                "embedded",
            )
        };

        source.seek(SeekFrom::Start(0)).map_err(|_| {
            BridgeError::new(
                "document_read_failed",
                "The saved document could not be rewound for signature verification.",
            )
        })?;
        let mut streaming = StreamingHashOptions {
            chunk_size: HASH_CHUNK_BYTES,
            threshold_bytes: 0,
            max_bytes: Some(MAX_DOCUMENT_BYTES),
            total_bytes: Some(source_before.len()),
            cancellation: None,
            on_progress: None,
        };
        let verification =
            record.verify_reader_with_options(&mut source, &expected_signer, None, &mut streaming);

        let (valid, reason, timestamp, content_type) = match verification {
            Ok(result) => (result.valid, result.reason, result.timestamp, result.content_type),
            Err(_) => (
                false,
                Some("The signature could not be evaluated using the available public keys and document bytes.".to_owned()),
                record.timestamp().to_owned(),
                record.to_json().content_type,
            ),
        };
        if !valid {
            cryptographic_failures += 1;
        }
        signer_results.push(json!({
            "signer_id": signer_id,
            "valid": valid,
            "key_source": key_source,
            "identity_trusted": key_source == "caller" && valid,
            "algorithms": algorithms,
            "timestamp": timestamp,
            "content_type": content_type,
            "reason": reason
        }));
    }

    let source_after = source
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    let path_check = open_source_file(&path)?;
    let path_after = path_check
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    if !same_file_identity(&source_before, &source_after)
        || !same_file_identity(&source_before, &path_after)
        || !same_file_state(&source_before, &source_after)
        || !same_file_state(&source_before, &path_after)
    {
        return Err(BridgeError::new(
            "document_changed_during_verification",
            "The document changed while it was being verified. No verification result was accepted.",
        ));
    }

    let seal_valid = seal_integrity.as_ref().is_none_or(|result| result.valid);
    let integrity_valid = cryptographic_failures == 0
        && policy_integrity.valid
        && revision_integrity.valid
        && version_chain_integrity.valid
        && seal_valid;
    let identity_trusted = integrity_valid && trusted_signer_count == records.len();
    let trust_status = if !integrity_valid {
        "invalid"
    } else if identity_trusted {
        "identity_pinned"
    } else if trusted_signer_count > 0 {
        "partially_trusted"
    } else {
        "integrity_only"
    };

    let mut reasons = Vec::new();
    if cryptographic_failures > 0 {
        reasons.push("One or more signer records did not verify against the document bytes and selected public keys.");
    }
    if !policy_integrity.valid {
        reasons.push("The envelope signer/algorithm policy integrity check failed.");
    }
    if !revision_integrity.valid {
        reasons.push("The envelope's signature-to-revision integrity check failed.");
    }
    if !version_chain_integrity.valid {
        reasons.push("The envelope's document-version chain integrity check failed.");
    }
    if seal_integrity.as_ref().is_some_and(|result| !result.valid) {
        reasons.push("The envelope integrity seal failed verification.");
    }
    if integrity_valid && !identity_trusted {
        reasons.push("Cryptographic integrity passed, but at least one signer identity was not pinned to an independent local trust source.");
    }

    Ok(json!({
        "verification_completed": true,
        "integrity_valid": integrity_valid,
        "identity_trusted": identity_trusted,
        "trust_status": trust_status,
        "key_source": if caller_signer_count == records.len() { "caller" } else if stored_signer_count == records.len() { "trusted_store" } else if trusted_signer_count == 0 { "embedded" } else { "mixed" },
        "source_path": path.to_string_lossy().as_ref(),
        "sidecar_path": sidecar_path.to_string_lossy().as_ref(),
        "bytes_checked": source_before.len(),
        "signature_count": records.len(),
        "trusted_signer_count": trusted_signer_count,
        "trusted_store_signer_count": stored_signer_count,
        "caller_signer_count": caller_signer_count,
        "untrusted_signer_count": records.len() - trusted_signer_count,
        "policy_integrity_valid": policy_integrity.valid,
        "policy_integrity_reason": policy_integrity.reason,
        "revision_integrity_valid": revision_integrity.valid,
        "revision_integrity_reason": revision_integrity.reason,
        "version_chain_integrity_valid": version_chain_integrity.valid,
        "version_chain_integrity_reason": version_chain_integrity.reason,
        "seal_present": seal_integrity.is_some(),
        "seal_integrity_valid": seal_integrity.as_ref().map(|result| result.valid),
        "seal_integrity_reason": seal_integrity.and_then(|result| result.reason),
        "signatures": signer_results,
        "reasons": reasons,
        "source_modified": false
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use majik_key::{MajikKeyCreateOptions, MnemonicLanguage};
    use majik_signature::{EnvelopeInputV2, VerifyFileV2Options};

    fn ready_key() -> MajikKey {
        let mnemonic =
            MajikKey::generate_mnemonic(128, MnemonicLanguage::En).expect("generate test mnemonic");
        MajikKey::create(
            &mnemonic,
            "test-only passphrase",
            Some("Writer signing test"),
            &MajikKeyCreateOptions::default(),
        )
        .expect("create test Majik Key")
    }

    #[test]
    fn detached_signing_preserves_source_and_verifies_the_sidecar() {
        // PQ signing and verification use significantly more stack than the default
        // 2 MiB Rust test-harness thread. Keep the larger stack test-only.
        std::thread::Builder::new()
            .name("writer-detached-signing-test".to_owned())
            .stack_size(32 * 1024 * 1024)
            .spawn(|| {
                let directory = tempfile::tempdir().expect("test directory");
                let document = directory.path().join("report.txt");
                let original = b"writer document fixture: exact saved bytes\n";
                fs::write(&document, original).expect("write document");

                let key = ready_key();
                let result =
                    sign_document_detached(document.to_str().expect("UTF-8 test path"), &key)
                        .expect("sign detached document");
                let sidecar = PathBuf::from(result["sidecar_path"].as_str().expect("sidecar path"));

                assert_eq!(fs::read(&document).expect("read original"), original);
                assert!(sidecar.is_file());
                assert!(sidecar
                    .file_name()
                    .unwrap()
                    .to_string_lossy()
                    .ends_with(".txt.mjksig"));

                let envelope = EnvelopeInputV2::Mjksig(fs::read(&sidecar).expect("read sidecar"));
                let trusted_signer = MajikSignature::expected_signer_from_key(&key)
                    .expect("derive independent trust descriptor");
                let verify_options = VerifyFileV2Options {
                    expected_signers: Some(vec![trusted_signer]),
                    allow_embedded_signers: false,
                    mime_type: Some("text/plain".to_owned()),
                    force_fallback: true,
                    ..Default::default()
                };
                let verification = MajikSignature::verify_file_detached(
                    original,
                    &envelope,
                    Some(&verify_options),
                )
                .expect("verify detached evidence");
                assert!(verification.valid, "{:?}", verification.reason);
            })
            .expect("spawn high-stack signing test")
            .join()
            .expect("detached signing test thread should finish");
    }
    #[test]
    fn detached_signing_never_overwrites_an_existing_sidecar() {
        let directory = tempfile::tempdir().expect("test directory");
        let document = directory.path().join("report.txt");
        let sidecar = directory.path().join("report.txt.mjksig");
        fs::write(&document, b"document bytes").expect("write document");
        fs::write(&sidecar, b"keep this existing file").expect("write existing sidecar");

        let key = ready_key();
        let error = sign_document_detached(document.to_str().expect("UTF-8 test path"), &key)
            .expect_err("existing sidecar must not be overwritten");

        assert_eq!(error.code, "sidecar_exists");
        assert_eq!(
            fs::read(sidecar).expect("read original sidecar"),
            b"keep this existing file"
        );
    }

    #[cfg(unix)]
    #[test]
    fn detached_signing_rejects_a_symlink_source() {
        use std::os::unix::fs::symlink;

        let directory = tempfile::tempdir().expect("test directory");
        let real = directory.path().join("real.txt");
        let alias = directory.path().join("alias.txt");
        fs::write(&real, b"document bytes").expect("write document");
        symlink(&real, &alias).expect("create symlink");

        let key = ready_key();
        let error = sign_document_detached(alias.to_str().expect("UTF-8 test path"), &key)
            .expect_err("symlink source must be rejected");
        assert_eq!(error.code, "document_not_regular");
    }

    #[test]
    fn detached_verification_separates_identity_trust_from_integrity_and_detects_tampering() {
        // The PQ verification path needs a larger stack than Rust's default test worker.
        std::thread::Builder::new()
            .name("writer-detached-verification-test".to_owned())
            .stack_size(32 * 1024 * 1024)
            .spawn(|| {
                let directory = tempfile::tempdir().expect("test directory");
                let document = directory.path().join("verification-report.odt");
                let original = b"writer detached verification fixture\n";
                fs::write(&document, original).expect("write source document");

                let mut key = ready_key();
                sign_document_detached(document.to_str().expect("UTF-8 test path"), &key)
                    .expect("create detached sidecar");

                // Public-key trust material remains available when the account is locked.
                key.lock();
                let pinned = verify_document_detached(
                    document.to_str().expect("UTF-8 test path"),
                    Some(&key),
                    &[],
                )
                .expect("verify with selected local signer");
                assert_eq!(pinned["integrity_valid"], true);
                assert_eq!(pinned["identity_trusted"], true);
                assert_eq!(pinned["trust_status"], "identity_pinned");
                assert_eq!(pinned["trusted_signer_count"], 1);

                // A different selected account must not pin the signer identity.
                let other_key = ready_key();
                let integrity_only = verify_document_detached(
                    document.to_str().expect("UTF-8 test path"),
                    Some(&other_key),
                    &[],
                )
                .expect("verify using the envelope key without claiming identity trust");
                assert_eq!(integrity_only["integrity_valid"], true);
                assert_eq!(integrity_only["identity_trusted"], false);
                assert_eq!(integrity_only["trust_status"], "integrity_only");
                assert_eq!(integrity_only["untrusted_signer_count"], 1);

                fs::write(&document, b"tampered writer document bytes\n")
                    .expect("tamper source document");
                let tampered = verify_document_detached(
                    document.to_str().expect("UTF-8 test path"),
                    Some(&key),
                    &[],
                )
                .expect("return a failed verification result");
                assert_eq!(tampered["integrity_valid"], false);
                assert_eq!(tampered["identity_trusted"], false);
                assert_eq!(tampered["trust_status"], "invalid");
                assert_eq!(tampered["signatures"][0]["valid"], false);
            })
            .expect("spawn high-stack verification test")
            .join()
            .expect("detached verification test thread should finish");
    }

    #[test]
    fn detached_verification_accepts_an_independently_pinned_store_entry() {
        std::thread::Builder::new()
            .name("writer-trust-store-verification-test".to_owned())
            .stack_size(32 * 1024 * 1024)
            .spawn(|| {
                let directory = tempfile::tempdir().expect("test directory");
                let document = directory.path().join("trusted-contact.odt");
                fs::write(&document, b"trusted signer fixture").expect("write document");
                let mut signer_key = ready_key();
                sign_document_detached(document.to_str().expect("UTF-8 test path"), &signer_key)
                    .expect("create detached sidecar");
                signer_key.lock();
                let trusted = MajikSignature::expected_signer_from_key(&signer_key)
                    .expect("derive public-only trusted signer");
                let verified = verify_document_detached(
                    document.to_str().expect("UTF-8 test path"),
                    None,
                    &[trusted],
                )
                .expect("verify with the persistent-store descriptor");
                assert_eq!(verified["integrity_valid"], true);
                assert_eq!(verified["identity_trusted"], true);
                assert_eq!(verified["trust_status"], "identity_pinned");
                assert_eq!(verified["key_source"], "trusted_store");
                assert_eq!(verified["trusted_store_signer_count"], 1);
            })
            .expect("spawn high-stack trust verification test")
            .join()
            .expect("trust-store verification test should finish");
    }

    #[test]
    fn detached_verification_reports_a_missing_adjacent_sidecar() {
        let directory = tempfile::tempdir().expect("test directory");
        let document = directory.path().join("unsigned.odt");
        fs::write(&document, b"unsigned writer fixture").expect("write source document");

        let error =
            verify_document_detached(document.to_str().expect("UTF-8 test path"), None, &[])
                .expect_err("missing sidecar must not be accepted");

        assert_eq!(error.code, "signature_sidecar_missing");
    }

    #[test]
    fn detached_verification_rejects_a_malformed_sidecar() {
        let directory = tempfile::tempdir().expect("test directory");
        let document = directory.path().join("malformed.odt");
        let sidecar = directory.path().join("malformed.odt.mjksig");
        fs::write(&document, b"document bytes").expect("write source document");
        fs::write(&sidecar, b"not a MJKSIG container").expect("write malformed sidecar");

        let error =
            verify_document_detached(document.to_str().expect("UTF-8 test path"), None, &[])
                .expect_err("malformed sidecar must not be accepted");

        assert_eq!(error.code, "signature_sidecar_invalid");
    }

    #[cfg(unix)]
    #[test]
    fn detached_verification_rejects_a_symlink_sidecar() {
        use std::os::unix::fs::symlink;

        let directory = tempfile::tempdir().expect("test directory");
        let document = directory.path().join("linked.odt");
        let real_sidecar = directory.path().join("real.mjksig");
        let sidecar = directory.path().join("linked.odt.mjksig");
        fs::write(&document, b"document bytes").expect("write source document");
        fs::write(&real_sidecar, b"not a real sidecar").expect("write sidecar fixture");
        symlink(&real_sidecar, &sidecar).expect("create sidecar symlink");

        let error =
            verify_document_detached(document.to_str().expect("UTF-8 test path"), None, &[])
                .expect_err("symlink sidecar must be rejected");

        assert_eq!(error.code, "signature_sidecar_not_regular");
    }
}

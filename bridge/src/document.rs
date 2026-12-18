//! Bounded-memory detached signing of saved local documents.
//!
//! This module deliberately hashes the exact bytes from the source file. It does not
//! strip existing embedded envelopes or rewrite the original document.

use std::{
    collections::HashSet,
    ffi::OsString,
    fs::{self, File, Metadata},
    io::{Read, Seek, SeekFrom, Write},
    path::{Path, PathBuf},
    time::SystemTime,
};

use majik_key::MajikKey;
use majik_signature::{
    core::hash::{
        streaming::{hash_reader_with_algorithm, StreamingHashOptions},
        HashAlgorithmId, MajikHash,
    },
    protocol::v2::{
        find_signature_revision_index, types::SignOptionsV2, ExpectedSignerV2, FileVersionV2Input,
        MajikSignatureEnvelopeV2, MajikSignatureRecordV2,
    },
    BatchSignModeV2, BatchSignOptionsV2, BatchSignResultV2, BatchStreamingOptionsV2,
    MajikSignature, StreamingBatchFileInputV2,
};
use serde_json::{json, Value};
use tempfile::NamedTempFile;
use time::{format_description::well_known::Rfc3339, OffsetDateTime};

use crate::BridgeError;

/// Maximum accepted source document size. The SDK reads the file incrementally.
pub(crate) const MAX_DOCUMENT_BYTES: u64 = 100 * 1024 * 1024 * 1024;
const HASH_CHUNK_BYTES: usize = 1024 * 1024;
/// Maximum aggregate bytes read from user-supplied historical revision files.
const MAX_REVISION_ARCHIVE_BYTES: u64 = MAX_DOCUMENT_BYTES;
/// A valid chain contains at most 128 versions, so at most 127 archived predecessors.
const MAX_REVISION_ARCHIVE_FILES: usize = 127;

/// Sign using the selected detached-signature policy and optional expiry.
pub(crate) fn sign_document_detached_with_options(
    source_path: &str,
    key: &MajikKey,
    overwrite_sidecar: bool,
    expected_signers: &[ExpectedSignerV2],
    signature_algorithms: &[String],
    valid_until: Option<&str>,
    existing_sidecar_path: Option<&str>,
) -> Result<Value, BridgeError> {
    if let Some(sidecar) = existing_sidecar_path {
        if !expected_signers.is_empty() {
            return Err(BridgeError::new(
                "expected_signers_already_set",
                "Expected signers are fixed by the issuer's existing envelope and cannot be changed when appending a signature.",
            ));
        }
        return append_signature_to_detached_sidecar(source_path, sidecar, key, valid_until);
    }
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

    let validated_expiry = valid_until.map(validate_valid_until).transpose()?;
    let signing_options = BatchSignOptionsV2 {
        mode: Some(BatchSignModeV2::Separate),
        continue_on_error: false,
        expected_signers: (!expected_signers.is_empty()).then(|| expected_signers.to_vec()),
        algorithms: Some(signature_algorithms.to_vec()),
        valid_until: validated_expiry.clone(),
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
    .map_err(|error| {
        BridgeError::new(
            "document_signing_failed",
            format!(
                "Majik Signature could not sign the saved document: {}",
                error.message()
            ),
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

    let envelope = MajikSignatureEnvelopeV2::from_mjksig(&signature_blob).map_err(|_| {
        BridgeError::new(
            "document_signing_failed",
            "The signing SDK returned an invalid MJKSIG envelope.",
        )
    })?;
    let envelope_info = envelope.get_envelope_info();
    let signatories = envelope_info.signatories.as_ref();
    let pending_count = signatories.map(|items| items.pending.len()).unwrap_or(0);
    let signed_count = signatories
        .map(|items| items.signed.len())
        .unwrap_or(envelope_info.signature_count);
    let expected_count = signatories
        .map(|items| items.all.len())
        .unwrap_or(envelope_info.signature_count);
    let issuer_matches = envelope_info
        .issuer
        .as_ref()
        .is_some_and(|issuer| issuer.signer_id == key.fingerprint());
    let can_seal = !envelope_info.is_sealed && issuer_matches && pending_count == 0;
    let envelope_json = envelope.to_json();
    let signer_record = envelope_json
        .signatures
        .iter()
        .find(|record| record.signer_id == key.fingerprint())
        .or_else(|| envelope_json.signatures.first());
    let signature_timestamp = signer_record.map(|record| record.timestamp.clone());
    let signature_expiry = signer_record.and_then(|record| record.valid_until.clone());
    let technical_envelope = serde_json::to_value(&envelope_json).map_err(|_| {
        BridgeError::new(
            "document_signing_failed",
            "The signing envelope details could not be encoded.",
        )
    })?;
    let technical_info = serde_json::to_value(&envelope_info).map_err(|_| {
        BridgeError::new(
            "document_signing_failed",
            "The signing summary could not be encoded.",
        )
    })?;

    let sidecar_path = sidecar_path_for(&path)?;
    if overwrite_sidecar {
        write_sidecar_replace(&sidecar_path, &signature_blob)?;
    } else {
        write_sidecar_noclobber(&sidecar_path, &signature_blob)?;
    }

    Ok(json!({
        "signed": true,
        "format": "application/vnd.majikah.mjksig",
        "sidecar_path": sidecar_path.to_string_lossy().as_ref(),
        "bytes_processed": before.len(),
        "sidecar_bytes": signature_blob.len(),
        "signer_id": key.fingerprint().to_string(),
        "algorithms": envelope.algorithms(),
        "signature_timestamp": signature_timestamp,
        "valid_until": signature_expiry,
        "expected_signer_count": expected_count,
        "signed_signer_count": signed_count,
        "pending_signer_count": pending_count,
        "can_seal": can_seal,
        "is_sealed": envelope_info.is_sealed,
        "source_modified": false,
        "technical": {
            "protocol_version": envelope.version(),
            "envelope_info": technical_info,
            "envelope": technical_envelope
        }
    }))
}

/// Append an expected signer to an existing detached V2 envelope without buffering the document.
fn append_signature_to_detached_sidecar(
    source_path: &str,
    sidecar_path: &str,
    key: &MajikKey,
    valid_until: Option<&str>,
) -> Result<Value, BridgeError> {
    let document_path = resolve_source_path(source_path)?;
    let sidecar = resolve_sidecar_path(sidecar_path)?;
    if sidecar == document_path {
        return Err(BridgeError::new(
            "signature_sidecar_is_document",
            "The selected .mjksig sidecar must be a separate file from the signed document.",
        ));
    }

    let mut document = open_source_file(&document_path)?;
    let document_before = document
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    validate_regular_file(&document_before)?;
    if document_before.len() > MAX_DOCUMENT_BYTES {
        return Err(BridgeError::new(
            "document_too_large",
            "The document exceeds the 100 GiB signing limit.",
        ));
    }

    let mut sidecar_file = open_source_file(&sidecar)?;
    let sidecar_before = sidecar_file
        .metadata()
        .map_err(|_| document_error("signature_sidecar_read_failed"))?;
    if sidecar_before.len() == 0 || sidecar_before.len() > MAX_SIGNATURE_SIDECAR_BYTES {
        return Err(BridgeError::new(
            "signature_sidecar_size_invalid",
            "The existing signature sidecar is empty or exceeds the 16 MiB limit.",
        ));
    }
    let mut sidecar_bytes = Vec::with_capacity(sidecar_before.len() as usize);
    (&mut sidecar_file)
        .take(MAX_SIGNATURE_SIDECAR_BYTES + 1)
        .read_to_end(&mut sidecar_bytes)
        .map_err(|_| document_error("signature_sidecar_read_failed"))?;
    if sidecar_bytes.len() as u64 != sidecar_before.len() {
        return Err(BridgeError::new(
            "signature_sidecar_changed",
            "The existing signature sidecar changed while it was being read.",
        ));
    }

    let mut envelope = MajikSignatureEnvelopeV2::from_mjksig(&sidecar_bytes).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_invalid",
            "The existing detached sidecar is not a supported Majik Signature V2 envelope.",
        )
    })?;
    if envelope.is_sealed() {
        return Err(BridgeError::new(
            "signature_already_sealed",
            "This envelope is already sealed and cannot receive additional signatures.",
        ));
    }
    // The SDK allowlist check validates the key profile and authorization policy,
    // but does not by itself prevent an identity from appending a second record.
    // Enforce one signature per signer identity before doing any expensive signing.
    if envelope
        .signatures()
        .iter()
        .any(|record| record.signer_id() == key.fingerprint())
    {
        return Err(BridgeError::new(
            "expected_signer_not_authorized",
            "The selected Majik Key has already signed this envelope and cannot append another signature.",
        ));
    }
    let algorithms = envelope.allowed_signing_algorithms();
    if algorithms.is_empty() {
        return Err(BridgeError::new(
            "signature_policy_invalid",
            "The existing envelope does not permit a supported signature algorithm.",
        ));
    }
    let expected = MajikSignature::expected_signer_from_key_with_algorithms(key, &algorithms)
        .map_err(|_| {
            BridgeError::new(
                "expected_signer_mismatch",
                "The selected Majik Key cannot satisfy the existing envelope's signer profile.",
            )
        })?;
    envelope.assert_can_sign(&expected).map_err(|_| {
        BridgeError::new(
            "expected_signer_not_authorized",
            "The selected Majik Key is not an outstanding expected signer for this envelope, or has already signed.",
        )
    })?;

    let issuer_record = envelope.signatures().first().ok_or_else(|| {
        BridgeError::new(
            "signature_issuer_missing",
            "The existing envelope has no issuer signature.",
        )
    })?;
    let hash_algorithm = issuer_record
        .content_hash()
        .map(|hash| hash.alg())
        .map_err(|_| {
            BridgeError::new(
                "signature_envelope_invalid",
                "The issuer's content hash is not valid.",
            )
        })?;
    let issuer_json = issuer_record.to_json();
    let expected_content_hash = issuer_record.content_hash().map_err(|_| {
        BridgeError::new(
            "signature_envelope_invalid",
            "The issuer's content hash could not be read.",
        )
    })?;
    let validated_expiry = valid_until.map(validate_valid_until).transpose()?;
    let previous_versions = envelope.file_versions();
    let next_version = previous_versions
        .last()
        .map(|entry| entry.version.saturating_add(1))
        .unwrap_or(1);
    let previous_version_hash = previous_versions
        .last()
        .map(|entry| MajikSignatureEnvelopeV2::hash_file_version_entry(entry, Some(hash_algorithm)))
        .transpose()
        .map_err(|_| {
            BridgeError::new(
                "signature_envelope_invalid",
                "The previous file-version commitment could not be computed.",
            )
        })?
        .map(|hash| hash.to_json());
    let version_timestamp = canonical_timestamp_now();
    let version_entry = FileVersionV2Input {
        version: next_version,
        timestamp: version_timestamp.clone(),
        content_hash: expected_content_hash.to_json(),
        previous_version_hash,
        created_by: Some(key.fingerprint().to_string()),
        message: Some("Expected signer signature".to_owned()),
    };
    envelope = envelope.with_file_version(version_entry).map_err(|error| {
        BridgeError::new(
            "signature_revision_append_failed",
            format!(
                "A new signer revision could not be appended to the V2 envelope: {}",
                error.message()
            ),
        )
    })?;
    let version_chain_hash = MajikSignatureEnvelopeV2::hash_file_version_chain(
        envelope.file_versions(),
        Some(hash_algorithm),
    )
    .map_err(|_| {
        BridgeError::new(
            "signature_envelope_invalid",
            "The updated signer revision chain could not be hashed.",
        )
    })?;
    let session_context_hash = issuer_json
        .session_context_hash
        .as_ref()
        .map(MajikHash::from_json)
        .transpose()
        .map_err(|_| {
            BridgeError::new(
                "signature_envelope_invalid",
                "The issuer's session-context commitment is invalid.",
            )
        })?;
    let sign_options = SignOptionsV2 {
        algorithms: Some(algorithms.clone()),
        hash_algorithm: Some(hash_algorithm),
        content_type: issuer_json.content_type.clone(),
        timestamp: Some(version_timestamp),
        valid_until: validated_expiry.clone(),
        version_chain_hash: Some(version_chain_hash),
        session_context_hash,
        // policy_hash is deliberately absent: only the issuer signature carries it.
        ..Default::default()
    };
    let mut streaming = StreamingHashOptions {
        chunk_size: HASH_CHUNK_BYTES,
        threshold_bytes: 0,
        max_bytes: Some(MAX_DOCUMENT_BYTES),
        total_bytes: Some(document_before.len()),
        cancellation: None,
        on_progress: None,
    };
    let signature = MajikSignatureRecordV2::sign_reader_with_options(
        &mut document,
        key,
        Some(&sign_options),
        &mut streaming,
    )
    .map_err(|_| {
        BridgeError::new(
            "document_signing_failed",
            "The selected expected signer could not sign the current document.",
        )
    })?;
    if !signature
        .content_hash()
        .map(|hash| hash.equals(&expected_content_hash))
        .unwrap_or(false)
    {
        return Err(BridgeError::new(
            "document_content_mismatch",
            "The selected document does not match the content originally signed by the issuer. Open the exact file originally signed before adding another signer.",
        ));
    }
    envelope = envelope.with_signature(&signature).map_err(|error| {
        BridgeError::new(
            "expected_signer_not_authorized",
            format!(
                "The signature could not be appended under the existing envelope policy: {}",
                error.message()
            ),
        )
    })?;

    let document_after = document
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    let current_document = open_source_file(&document_path)?;
    let document_after_path = current_document
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    let sidecar_after = sidecar_file
        .metadata()
        .map_err(|_| document_error("signature_sidecar_read_failed"))?;
    let current_sidecar = open_source_file(&sidecar)?;
    let sidecar_after_path = current_sidecar
        .metadata()
        .map_err(|_| document_error("signature_sidecar_read_failed"))?;
    if !same_file_identity(&document_before, &document_after)
        || !same_file_identity(&document_before, &document_after_path)
        || !same_file_state(&document_before, &document_after)
        || !same_file_state(&document_before, &document_after_path)
        || !same_file_identity(&sidecar_before, &sidecar_after)
        || !same_file_identity(&sidecar_before, &sidecar_after_path)
        || !same_file_state(&sidecar_before, &sidecar_after)
        || !same_file_state(&sidecar_before, &sidecar_after_path)
    {
        return Err(BridgeError::new(
            "document_or_sidecar_changed",
            "The document or signature sidecar changed while the new signer was being added. No replacement was written.",
        ));
    }

    // On Windows the target cannot be replaced while this process still holds
    // read handles to it. The metadata snapshots above preserve the pre-write
    // identity/state checks; close both handles before the atomic replacement.
    drop(current_sidecar);
    drop(sidecar_file);

    let output = envelope.to_mjksig().map_err(|_| {
        BridgeError::new(
            "document_signing_failed",
            "The updated envelope could not be encoded as a detached MJKSIG sidecar.",
        )
    })?;
    write_sidecar_replace(&sidecar, &output)?;
    drop(output);

    let updated_info = envelope.get_envelope_info();
    let signatories = updated_info.signatories.as_ref();
    let pending_count = signatories.map(|items| items.pending.len()).unwrap_or(0);
    let signed_count = signatories
        .map(|items| items.signed.len())
        .unwrap_or(updated_info.signature_count);
    let expected_count = signatories
        .map(|items| items.all.len())
        .unwrap_or(updated_info.signature_count);
    let signer_timestamp = envelope
        .signatures()
        .iter()
        .find(|record| record.signer_id() == key.fingerprint())
        .map(|record| record.timestamp().to_string());
    let technical_envelope = serde_json::to_value(envelope.to_json()).map_err(|_| {
        BridgeError::new(
            "document_signing_failed",
            "The updated envelope could not be summarized.",
        )
    })?;
    let technical_info = serde_json::to_value(&updated_info).map_err(|_| {
        BridgeError::new(
            "document_signing_failed",
            "The updated signer state could not be summarized.",
        )
    })?;

    Ok(json!({
        "signed": true,
        "appended": true,
        "format": "application/vnd.majikah.mjksig",
        "sidecar_path": sidecar.to_string_lossy().as_ref(),
        "bytes_processed": document_before.len(),
        "sidecar_bytes": fs::metadata(&sidecar).map(|item| item.len()).unwrap_or(0),
        "signer_id": key.fingerprint().to_string(),
        "algorithms": algorithms,
        "signature_timestamp": signer_timestamp,
        "valid_until": validated_expiry,
        "expected_signer_count": expected_count,
        "signed_signer_count": signed_count,
        "pending_signer_count": pending_count,
        "can_seal": pending_count == 0 && updated_info.issuer.as_ref().is_some_and(|issuer| issuer.signer_id == key.fingerprint()),
        "is_sealed": updated_info.is_sealed,
        "source_modified": false,
        "technical": {
            "protocol_version": envelope.version(),
            "envelope_info": technical_info,
            "envelope": technical_envelope
        }
    }))
}

/// Match Majik Signature's canonical JavaScript-style UTC timestamp representation.
fn canonical_timestamp_now() -> String {
    let now = OffsetDateTime::now_utc();
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}.{:03}Z",
        now.year(),
        u8::from(now.month()),
        now.day(),
        now.hour(),
        now.minute(),
        now.second(),
        now.millisecond()
    )
}

/// Validate an optional RFC 3339 expiry before handing it to the signing SDK.
fn validate_valid_until(value: &str) -> Result<String, BridgeError> {
    let parsed = OffsetDateTime::parse(value, &Rfc3339).map_err(|_| {
        BridgeError::new(
            "valid_until_invalid",
            "Choose a valid ISO 8601 expiration date and time.",
        )
    })?;
    if parsed <= OffsetDateTime::now_utc() {
        return Err(BridgeError::new(
            "valid_until_past",
            "The expiration date and time must be in the future.",
        ));
    }
    Ok(value.to_owned())
}

/// Inspect a detached sidecar without exposing any private key material.
pub(crate) fn inspect_detached_sidecar(sidecar_path: &str) -> Result<Value, BridgeError> {
    let path = resolve_sidecar_path(sidecar_path)?;
    let mut file = open_source_file(&path)?;
    let before = file
        .metadata()
        .map_err(|_| document_error("signature_sidecar_read_failed"))?;
    validate_regular_file(&before)?;
    if before.len() == 0 || before.len() > MAX_SIGNATURE_SIDECAR_BYTES {
        return Err(BridgeError::new(
            "signature_sidecar_size_invalid",
            "The selected signature sidecar is empty or exceeds the 16 MiB limit.",
        ));
    }
    let mut bytes = Vec::with_capacity(before.len() as usize);
    (&mut file)
        .take(MAX_SIGNATURE_SIDECAR_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| document_error("signature_sidecar_read_failed"))?;
    let after = file
        .metadata()
        .map_err(|_| document_error("signature_sidecar_read_failed"))?;
    let current = open_source_file(&path)?;
    let after_path = current
        .metadata()
        .map_err(|_| document_error("signature_sidecar_read_failed"))?;
    if bytes.len() as u64 != before.len()
        || !same_file_identity(&before, &after)
        || !same_file_identity(&before, &after_path)
        || !same_file_state(&before, &after)
        || !same_file_state(&before, &after_path)
    {
        return Err(BridgeError::new(
            "signature_sidecar_changed",
            "The detached signature sidecar changed while it was being inspected.",
        ));
    }

    let envelope = MajikSignatureEnvelopeV2::from_mjksig(&bytes).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_invalid",
            "The selected file is not a valid supported Majik Signature sidecar.",
        )
    })?;
    let info = envelope.get_envelope_info();
    let signed = info
        .signatories
        .as_ref()
        .map(|signatories| signatories.signed.clone())
        .unwrap_or_default();
    let pending = info
        .signatories
        .as_ref()
        .map(|signatories| signatories.pending.clone())
        .unwrap_or_default();
    let signed_signers = signed
        .iter()
        .map(|item| {
            json!({
                "signer_id": item.signer_id.clone(),
                "signed_at": item.signed_at.clone(),
                "timestamp_source": "local_system_clock"
            })
        })
        .collect::<Vec<_>>();
    let pending_signers = pending
        .iter()
        .map(|item| {
            json!({
                "signer_id": item.signer_id.clone()
            })
        })
        .collect::<Vec<_>>();
    let technical_info = serde_json::to_value(&info).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_invalid",
            "The envelope inspection summary could not be serialized.",
        )
    })?;
    let technical_envelope = serde_json::to_value(envelope.to_json()).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_invalid",
            "The envelope inspection data could not be serialized.",
        )
    })?;
    let issuer_signer_id = info.issuer.as_ref().map(|issuer| issuer.signer_id.clone());
    let has_issuer = issuer_signer_id.is_some();
    Ok(json!({
        "inspected": true,
        "sidecar_path": path.to_string_lossy().as_ref(),
        "is_sealed": info.is_sealed,
        "issuer_signer_id": issuer_signer_id,
        "signature_count": info.signature_count,
        "signed_signers": signed_signers,
        "pending_signers": pending_signers,
        "pending_signer_count": pending.len(),
        "can_be_sealed": !info.is_sealed && pending.is_empty() && has_issuer,
        "seal_integrity": info.seal_integrity,
        "technical": {
            "protocol_version": envelope.version(),
            "envelope_info": technical_info,
            "envelope": technical_envelope
        }
    }))
}

/// Seal a detached sidecar into a separate Sealed_ sidecar, preserving the original.
pub(crate) fn seal_document_detached(
    sidecar_path: &str,
    sealed_by: &str,
    output_directory: Option<&str>,
    overwrite_output: bool,
) -> Result<Value, BridgeError> {
    if sealed_by.trim().is_empty() {
        return Err(BridgeError::new(
            "seal_identity_required",
            "Select the Majik Key account that issued this signature before sealing.",
        ));
    }

    let source_path = resolve_sidecar_path(sidecar_path)?;
    let mut source = open_source_file(&source_path)?;
    let before = source
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    validate_regular_file(&before)?;
    if before.len() == 0 || before.len() > MAX_SIGNATURE_SIDECAR_BYTES {
        return Err(BridgeError::new(
            "signature_sidecar_size_invalid",
            "The selected detached sidecar is empty or exceeds the 16 MiB limit.",
        ));
    }

    let mut sidecar_bytes = Vec::with_capacity(before.len() as usize);
    (&mut source)
        .take(MAX_SIGNATURE_SIDECAR_BYTES + 1)
        .read_to_end(&mut sidecar_bytes)
        .map_err(|_| document_error("signature_sidecar_read_failed"))?;
    let after_open = source
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    let current_path_file = open_source_file(&source_path)?;
    let after_path = current_path_file
        .metadata()
        .map_err(|_| document_error("document_metadata_failed"))?;
    if sidecar_bytes.len() as u64 != before.len()
        || !same_file_identity(&before, &after_open)
        || !same_file_identity(&before, &after_path)
        || !same_file_state(&before, &after_open)
        || !same_file_state(&before, &after_path)
    {
        return Err(BridgeError::new(
            "signature_sidecar_changed",
            "The detached signature sidecar changed while it was being read. Retry with the current sidecar.",
        ));
    }

    let envelope = MajikSignatureEnvelopeV2::from_mjksig(&sidecar_bytes).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_invalid",
            "The selected file is not a valid supported Majik Signature sidecar.",
        )
    })?;
    if envelope.is_sealed() {
        return Err(BridgeError::new(
            "signature_already_sealed",
            "This detached signature envelope is already sealed.",
        ));
    }
    let info = envelope.get_envelope_info();
    let issuer = info.issuer.as_ref().ok_or_else(|| {
        BridgeError::new(
            "signature_issuer_missing",
            "The detached envelope does not contain a resolvable issuer.",
        )
    })?;
    if issuer.signer_id != sealed_by {
        return Err(BridgeError::new(
            "seal_issuer_required",
            "Only the original issuer account can seal this detached signature envelope.",
        ));
    }
    if info
        .signatories
        .as_ref()
        .is_some_and(|signatories| !signatories.pending.is_empty())
    {
        return Err(BridgeError::new(
            "seal_signers_pending",
            "The envelope still has expected signers who have not signed. It can be sealed after all expected signatures are present.",
        ));
    }

    let timestamp = canonical_timestamp_now();
    let sealed = envelope
        .with_seal(sealed_by, &timestamp, Some(HashAlgorithmId::Sha3_512))
        .map_err(|_| {
            BridgeError::new(
                "document_sealing_failed",
                "The Majik Signature SDK could not seal this detached envelope.",
            )
        })?;
    let sealed_bytes = sealed.to_mjksig().map_err(|_| {
        BridgeError::new(
            "document_sealing_failed",
            "The sealed envelope could not be serialized as an MJKSIG sidecar.",
        )
    })?;
    let destination = sealed_sidecar_path_for(&source_path, output_directory)?;
    if overwrite_output {
        write_sidecar_replace(&destination, &sealed_bytes)?;
    } else {
        write_sidecar_noclobber(&destination, &sealed_bytes)?;
    }

    let sealed_info = sealed.get_envelope_info();
    let technical_envelope = serde_json::to_value(sealed.to_json()).map_err(|_| {
        BridgeError::new(
            "document_sealing_failed",
            "The sealed envelope details could not be encoded.",
        )
    })?;
    let technical_info = serde_json::to_value(&sealed_info).map_err(|_| {
        BridgeError::new(
            "document_sealing_failed",
            "The sealed envelope summary could not be encoded.",
        )
    })?;

    Ok(json!({
        "sealed": true,
        "input_sidecar_path": source_path.to_string_lossy().as_ref(),
        "sealed_sidecar_path": destination.to_string_lossy().as_ref(),
        "sealed_by": sealed_by,
        "seal_timestamp": timestamp,
        "seal_hash": sealed.seal().map(|seal| seal.hash.clone()),
        "signature_count": sealed_info.signature_count,
        "technical": {
            "protocol_version": sealed.version(),
            "envelope_info": technical_info,
            "envelope": technical_envelope
        }
    }))
}

fn sealed_sidecar_path_for(
    source: &Path,
    output_directory: Option<&str>,
) -> Result<PathBuf, BridgeError> {
    let file_name = source.file_name().ok_or_else(|| {
        BridgeError::new(
            "invalid_signature_sidecar_path",
            "The detached signature filename is invalid.",
        )
    })?;
    let output_parent = if let Some(directory) = output_directory {
        let requested = Path::new(directory);
        if !requested.is_absolute() {
            return Err(BridgeError::new(
                "invalid_output_directory",
                "Choose a valid absolute local folder for the sealed signature.",
            ));
        }
        let canonical = fs::canonicalize(requested).map_err(|_| {
            BridgeError::new(
                "output_directory_unavailable",
                "The selected sealed-signature folder could not be found or accessed.",
            )
        })?;
        if !canonical.is_dir() {
            return Err(BridgeError::new(
                "invalid_output_directory",
                "The selected sealed-signature location must be a folder.",
            ));
        }
        canonical
    } else {
        source
            .parent()
            .ok_or_else(|| document_error("sidecar_write_failed"))?
            .to_path_buf()
    };
    let mut sealed_name = OsString::from("Sealed_");
    sealed_name.push(file_name);
    Ok(output_parent.join(sealed_name))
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

fn resolve_sidecar_path(sidecar_path: &str) -> Result<PathBuf, BridgeError> {
    let requested = Path::new(sidecar_path);
    if !requested.is_absolute() {
        return Err(BridgeError::new(
            "invalid_signature_sidecar_path",
            "The selected signature sidecar must be an absolute local file path.",
        ));
    }
    let file_name = requested.file_name().ok_or_else(|| {
        BridgeError::new(
            "invalid_signature_sidecar_path",
            "The selected signature sidecar path is invalid.",
        )
    })?;
    let parent = requested.parent().ok_or_else(|| {
        BridgeError::new(
            "invalid_signature_sidecar_path",
            "The selected signature sidecar path is invalid.",
        )
    })?;
    let canonical_parent = fs::canonicalize(parent).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_missing",
            "The selected signature sidecar could not be found at its local path.",
        )
    })?;
    let resolved = canonical_parent.join(file_name);
    let metadata = fs::symlink_metadata(&resolved).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_missing",
            "The selected signature sidecar could not be found at its local path.",
        )
    })?;
    if metadata.file_type().is_symlink() || !metadata.is_file() {
        return Err(BridgeError::new(
            "signature_sidecar_not_regular",
            "The selected signature sidecar must be a regular local file, not a link or special file.",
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

fn write_sidecar_replace(path: &Path, bytes: &[u8]) -> Result<(), BridgeError> {
    let replace_existing = match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.file_type().is_symlink() || !metadata.is_file() => {
            return Err(BridgeError::new(
                "signature_sidecar_not_regular",
                "The existing .mjksig sidecar is not a regular file and cannot be replaced safely.",
            ));
        }
        Ok(_) => true,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => false,
        Err(_) => return Err(document_error("sidecar_write_failed")),
    };

    let parent = path
        .parent()
        .ok_or_else(|| document_error("sidecar_write_failed"))?;
    let mut temporary =
        NamedTempFile::new_in(parent).map_err(|_| document_error("sidecar_write_failed"))?;
    temporary
        .write_all(bytes)
        .and_then(|_| temporary.as_file().sync_all())
        .map_err(|_| document_error("sidecar_write_failed"))?;

    if replace_existing {
        // Commit the complete new signature by replacing the existing sidecar
        // atomically. Until the rename succeeds, the previous sidecar is intact.
        temporary
            .persist(path)
            .map_err(|_| document_error("sidecar_write_failed"))?;
    } else {
        // If a sidecar appeared after the initial inspection, never overwrite it
        // without a fresh explicit user decision.
        temporary.persist_noclobber(path).map_err(|error| {
            if error.error.kind() == std::io::ErrorKind::AlreadyExists || path.exists() {
                BridgeError::new(
                    "sidecar_exists",
                    "A detached .mjksig sidecar appeared before the new signature could be committed. It was not overwritten.",
                )
            } else {
                document_error("sidecar_write_failed")
            }
        })?;
    }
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

/// Verify the selected or adjacent detached sidecar against the exact saved document bytes.
///
/// The selected local Majik Key is an independent trust source only for records whose
/// signer fingerprint matches it. Other signature records are checked against the public
/// keys carried by those records and are explicitly labeled as embedded/untrusted.
/// Earlier revisions are checked as signed commitments unless their original bytes are
/// supplied through the archive-assisted workflow.
pub(crate) fn verify_document_detached(
    source_path: &str,
    trusted_key: Option<&MajikKey>,
    trusted_signers: &[ExpectedSignerV2],
) -> Result<Value, BridgeError> {
    verify_document_detached_with_history_files(
        source_path,
        None,
        &[],
        trusted_key,
        trusted_signers,
    )
}

/// Verify using a user-selected detached sidecar rather than the adjacent default.
pub(crate) fn verify_document_detached_with_sidecar(
    source_path: &str,
    sidecar_path: &str,
    trusted_key: Option<&MajikKey>,
    trusted_signers: &[ExpectedSignerV2],
) -> Result<Value, BridgeError> {
    verify_document_detached_with_history_files(
        source_path,
        Some(sidecar_path),
        &[],
        trusted_key,
        trusted_signers,
    )
}

/// Verify a detached sidecar using caller-supplied historical files as a streaming archive.
///
/// Each supplied file is matched to the revision chain by its algorithm-tagged content
/// digest. No historical file is loaded fully into memory and filenames/order are not used
/// as evidence of a match.
pub(crate) fn verify_document_revision_history(
    source_path: &str,
    revision_paths: &[String],
    trusted_key: Option<&MajikKey>,
    trusted_signers: &[ExpectedSignerV2],
) -> Result<Value, BridgeError> {
    verify_document_revision_history_with_optional_sidecar(
        source_path,
        None,
        revision_paths,
        trusted_key,
        trusted_signers,
    )
}

/// Verify retained historical files against a user-selected sidecar.
pub(crate) fn verify_document_revision_history_with_sidecar(
    source_path: &str,
    sidecar_path: &str,
    revision_paths: &[String],
    trusted_key: Option<&MajikKey>,
    trusted_signers: &[ExpectedSignerV2],
) -> Result<Value, BridgeError> {
    verify_document_revision_history_with_optional_sidecar(
        source_path,
        Some(sidecar_path),
        revision_paths,
        trusted_key,
        trusted_signers,
    )
}

fn verify_document_revision_history_with_optional_sidecar(
    source_path: &str,
    sidecar_path: Option<&str>,
    revision_paths: &[String],
    trusted_key: Option<&MajikKey>,
    trusted_signers: &[ExpectedSignerV2],
) -> Result<Value, BridgeError> {
    if revision_paths.is_empty() {
        return Err(BridgeError::new(
            "revision_files_missing",
            "Select at least one retained historical document file to verify revision history.",
        ));
    }
    verify_document_detached_with_history_files(
        source_path,
        sidecar_path,
        revision_paths,
        trusted_key,
        trusted_signers,
    )
}

fn verify_document_detached_with_history_files(
    source_path: &str,
    requested_sidecar_path: Option<&str>,
    revision_paths: &[String],
    trusted_key: Option<&MajikKey>,
    trusted_signers: &[ExpectedSignerV2],
) -> Result<Value, BridgeError> {
    let path = resolve_source_path(source_path)?;
    let sidecar_path = match requested_sidecar_path {
        Some(selected_path) => resolve_sidecar_path(selected_path)?,
        None => sidecar_path_for(&path)?,
    };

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
                "The selected or adjacent .mjksig sidecar must be a regular local file, not a link or special file.",
            ));
        }
        Ok(_) => {}
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            return Err(BridgeError::new(
                "signature_sidecar_missing",
                "No selected or adjacent .mjksig sidecar was found for this document.",
            ));
        }
        Err(_) => {
            return Err(BridgeError::new(
                "signature_sidecar_unavailable",
                "The selected or adjacent .mjksig sidecar could not be inspected.",
            ));
        }
    }

    let mut sidecar = open_source_file(&sidecar_path).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_open_failed",
            "The selected or adjacent .mjksig sidecar could not be opened safely.",
        )
    })?;
    let sidecar_before = sidecar.metadata().map_err(|_| {
        BridgeError::new(
            "signature_sidecar_read_failed",
            "The selected or adjacent .mjksig sidecar metadata could not be read.",
        )
    })?;
    validate_regular_file(&sidecar_before).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_not_regular",
            "The selected .mjksig sidecar is not a regular local file.",
        )
    })?;
    if sidecar_path == path {
        return Err(BridgeError::new(
            "signature_sidecar_is_document",
            "The selected signature sidecar must be a separate file from the document.",
        ));
    }
    if sidecar_before.len() == 0 || sidecar_before.len() > MAX_SIGNATURE_SIDECAR_BYTES {
        return Err(BridgeError::new(
            "signature_sidecar_size_invalid",
            "The selected .mjksig sidecar is empty or exceeds the 16 MiB safety limit.",
        ));
    }

    let mut sidecar_bytes = Vec::with_capacity(sidecar_before.len() as usize);
    (&mut sidecar)
        .take(MAX_SIGNATURE_SIDECAR_BYTES + 1)
        .read_to_end(&mut sidecar_bytes)
        .map_err(|_| {
            BridgeError::new(
                "signature_sidecar_read_failed",
                "The selected or adjacent .mjksig sidecar could not be read.",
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
            "The selected or adjacent .mjksig sidecar metadata could not be rechecked.",
        )
    })?;
    let sidecar_path_file = open_source_file(&sidecar_path).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_changed",
            "The selected or adjacent .mjksig sidecar path changed while it was being read.",
        )
    })?;
    let sidecar_path_after = sidecar_path_file.metadata().map_err(|_| {
        BridgeError::new(
            "signature_sidecar_read_failed",
            "The selected or adjacent .mjksig sidecar path could not be rechecked.",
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
            "The selected .mjksig sidecar is malformed, unsupported, or failed structural validation.",
        )
    })?;
    envelope.validate().map_err(|_| {
        BridgeError::new(
            "signature_envelope_invalid",
            "The detached signature envelope failed structural validation.",
        )
    })?;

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
    let versions = envelope.file_versions();
    let latest_revision_index = versions.len().checked_sub(1);
    let mut record_revision_indices = Vec::with_capacity(records.len());
    for record in records {
        let revision_index = if versions.is_empty() {
            None
        } else {
            find_signature_revision_index(record, &envelope).map_err(|_| {
                BridgeError::new(
                    "revision_chain_invalid",
                    "A signer record could not be matched to the detached envelope revision chain.",
                )
            })?
        };
        record_revision_indices.push(revision_index);
    }

    let mut signer_results = Vec::with_capacity(records.len());
    let mut trusted_signer_count = 0usize;
    let mut caller_signer_count = 0usize;
    let mut stored_signer_count = 0usize;
    let mut cryptographic_failures = 0usize;
    let mut revision_commitment_valid = vec![true; versions.len()];
    let mut revision_signature_counts = vec![0usize; versions.len()];
    let mut revision_verified_signature_counts = vec![0usize; versions.len()];

    for (record_index, record) in records.iter().enumerate() {
        let signer_id = record.signer_id().to_owned();
        let algorithms = record.algorithms();
        let (expected_signer, key_source) =
            resolve_expected_signer(record, trusted_key, trusted_signers);
        match key_source {
            "caller" => {
                caller_signer_count += 1;
                trusted_signer_count += 1;
            }
            "trusted_store" => {
                stored_signer_count += 1;
                trusted_signer_count += 1;
            }
            _ => {}
        }

        let revision_index = record_revision_indices[record_index];
        let revision_mapping_invalid = !versions.is_empty() && revision_index.is_none();
        let commitment_only = revision_index
            .zip(latest_revision_index)
            .is_some_and(|(index, latest)| index < latest);

        if let Some(index) = revision_index {
            revision_signature_counts[index] += 1;
        }

        let (valid, reason, timestamp, content_type) = if revision_mapping_invalid {
            (
                false,
                Some(
                    "The signer record does not map to a revision in the envelope chain."
                        .to_owned(),
                ),
                record.timestamp().to_owned(),
                record.to_json().content_type,
            )
        } else {
            let verification = if commitment_only {
                record.verify_commitment(&expected_signer, None)
            } else {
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
                record.verify_reader_with_options(
                    &mut source,
                    &expected_signer,
                    None,
                    &mut streaming,
                )
            };

            match verification {
                Ok(result) => (
                    result.valid,
                    result.reason,
                    result.timestamp,
                    result.content_type,
                ),
                Err(_) => (
                    false,
                    Some("The signature could not be evaluated using the available public keys and signed content.".to_owned()),
                    record.timestamp().to_owned(),
                    record.to_json().content_type,
                ),
            }
        };

        if !valid {
            cryptographic_failures += 1;
            if let Some(index) = revision_index {
                revision_commitment_valid[index] = false;
            }
        } else if let Some(index) = revision_index {
            revision_verified_signature_counts[index] += 1;
        }

        signer_results.push(json!({
            "signer_id": signer_id,
            "valid": valid,
            "key_source": key_source,
            "identity_trusted": key_source != "embedded" && valid,
            "algorithms": algorithms,
            "timestamp": timestamp,
            "timestamp_source": "local_system_clock",
            "content_type": content_type,
            "valid_until": record.to_json().valid_until,
            "revision_version": revision_index.map(|index| versions[index].version),
            "commitment_only": commitment_only,
            "revision_verification": if commitment_only { "commitment_only" } else if revision_mapping_invalid { "unmatched" } else { "current_content" },
            "reason": reason
        }));
    }

    if let Some(latest_index) = latest_revision_index {
        if revision_signature_counts[latest_index] == 0 {
            cryptographic_failures += 1;
        }
    }

    let mut historical_revisions = versions
        .iter()
        .enumerate()
        .take(latest_revision_index.unwrap_or(0))
        .map(|(index, version)| {
            let count = revision_signature_counts[index];
            let commitment_valid_count = revision_verified_signature_counts[index];
            let status = if !revision_integrity.valid || !version_chain_integrity.valid {
                "chain_invalid"
            } else if count == 0 {
                "unmatched"
            } else if !revision_commitment_valid[index] {
                "signature_invalid"
            } else {
                "commitment_only"
            };
            json!({
                "version": version.version,
                "timestamp": version.timestamp,
                "created_by": version.created_by,
                "content_hash": version.content_hash,
                "signature_count": count,
                "commitment_valid_signature_count": commitment_valid_count,
                "verified_signature_count": 0,
                "verification_status": status,
                "content_verified": false
            })
        })
        .collect::<Vec<_>>();

    let mut archive_file_results = Vec::new();
    if !revision_paths.is_empty() {
        let latest_index = latest_revision_index.ok_or_else(|| {
            BridgeError::new(
                "revision_history_missing",
                "The detached sidecar does not contain a historical revision chain.",
            )
        })?;
        if latest_index == 0 {
            return Err(BridgeError::new(
                "revision_history_missing",
                "The detached sidecar does not contain any earlier revisions to verify.",
            ));
        }
        if revision_paths.len() > latest_index || revision_paths.len() > MAX_REVISION_ARCHIVE_FILES
        {
            return Err(BridgeError::new(
                "revision_archive_count_exceeded",
                "Select no more than one retained file per historical revision.",
            ));
        }

        let expected_revision_hashes = versions
            .iter()
            .map(|version| MajikHash::from_json(&version.content_hash))
            .collect::<Result<Vec<_>, _>>()
            .map_err(|_| {
                BridgeError::new(
                    "revision_hash_invalid",
                    "A revision content hash could not be decoded safely.",
                )
            })?;
        let mut hash_algorithms = Vec::<HashAlgorithmId>::new();
        for expected_hash in expected_revision_hashes.iter().take(latest_index) {
            let algorithm = expected_hash.alg();
            if !hash_algorithms.contains(&algorithm) {
                hash_algorithms.push(algorithm);
            }
        }

        let mut seen_archive_files = HashSet::<PathBuf>::new();
        let mut total_archive_bytes = 0u64;
        for revision_source_path in revision_paths {
            let revision_path = resolve_source_path(revision_source_path)?;
            if revision_path == path
                || revision_path == sidecar_path
                || !seen_archive_files.insert(revision_path.clone())
            {
                return Err(BridgeError::new(
                    "revision_archive_duplicate",
                    "The current document and sidecar must not be selected, and historical file paths must be unique.",
                ));
            }

            let mut revision_file = open_source_file(&revision_path)?;
            let revision_before = revision_file
                .metadata()
                .map_err(|_| document_error("document_metadata_failed"))?;
            validate_regular_file(&revision_before)?;
            if revision_before.len() > MAX_DOCUMENT_BYTES {
                return Err(BridgeError::new(
                    "revision_file_too_large",
                    "A selected historical document exceeds the 100 GiB per-file limit.",
                ));
            }
            total_archive_bytes = total_archive_bytes
                .checked_add(revision_before.len())
                .ok_or_else(|| {
                    BridgeError::new(
                        "revision_archive_too_large",
                        "The selected historical files exceed the aggregate archive-verification limit.",
                    )
                })?;
            if total_archive_bytes > MAX_REVISION_ARCHIVE_BYTES {
                return Err(BridgeError::new(
                    "revision_archive_too_large",
                    "The selected historical files exceed the 100 GiB aggregate archive-verification limit.",
                ));
            }

            let mut matched_versions = Vec::new();
            if revision_integrity.valid && version_chain_integrity.valid {
                for algorithm in &hash_algorithms {
                    revision_file.seek(SeekFrom::Start(0)).map_err(|_| {
                        BridgeError::new(
                            "revision_file_read_failed",
                            "A selected historical document could not be rewound for streaming verification.",
                        )
                    })?;
                    let mut streaming = StreamingHashOptions {
                        chunk_size: HASH_CHUNK_BYTES,
                        threshold_bytes: 0,
                        max_bytes: Some(MAX_DOCUMENT_BYTES),
                        total_bytes: Some(revision_before.len()),
                        cancellation: None,
                        on_progress: None,
                    };
                    let hashed =
                        hash_reader_with_algorithm(&mut revision_file, *algorithm, &mut streaming)
                            .map_err(|_| {
                                BridgeError::new(
                                    "revision_file_read_failed",
                                    "A selected historical document could not be hashed safely.",
                                )
                            })?;

                    for (revision_index, expected_hash) in expected_revision_hashes
                        .iter()
                        .take(latest_index)
                        .enumerate()
                    {
                        if expected_hash.alg() != *algorithm || !expected_hash.equals(&hashed.hash)
                        {
                            continue;
                        }
                        matched_versions.push(versions[revision_index].version);
                        let mut all_signatures_valid = revision_commitment_valid[revision_index];
                        let record_indices = record_revision_indices
                            .iter()
                            .enumerate()
                            .filter_map(|(index, candidate)| {
                                (*candidate == Some(revision_index)).then_some(index)
                            })
                            .collect::<Vec<_>>();

                        for record_index in &record_indices {
                            let record = &records[*record_index];
                            let (expected_signer, key_source) =
                                resolve_expected_signer(record, trusted_key, trusted_signers);
                            let verification = MajikSignature::verify_digest(
                                &hashed.hash,
                                record,
                                &expected_signer,
                                None,
                            );
                            let (valid, reason) = match verification {
                                Ok(result) => (result.valid, result.reason),
                                Err(_) => (
                                    false,
                                    Some("The historical file digest could not be verified against the signer record.".to_owned()),
                                ),
                            };
                            if !valid {
                                all_signatures_valid = false;
                            }
                            if let Some(result) = signer_results[*record_index].as_object_mut() {
                                result.insert("valid".to_owned(), json!(valid));
                                result.insert(
                                    "identity_trusted".to_owned(),
                                    json!(key_source != "embedded" && valid),
                                );
                                result.insert("commitment_only".to_owned(), json!(false));
                                result.insert(
                                    "revision_verification".to_owned(),
                                    json!(if valid {
                                        "archive_verified"
                                    } else {
                                        "archive_invalid"
                                    }),
                                );
                                result.insert("reason".to_owned(), json!(reason));
                            }
                        }

                        let status = if record_indices.is_empty() {
                            "missing_signature"
                        } else if all_signatures_valid {
                            "verified"
                        } else {
                            "signature_invalid"
                        };
                        if let Some(result) = historical_revisions[revision_index].as_object_mut() {
                            result.insert("verification_status".to_owned(), json!(status));
                            result.insert("content_verified".to_owned(), json!(true));
                            result.insert(
                                "verified_signature_count".to_owned(),
                                json!(if all_signatures_valid {
                                    record_indices.len()
                                } else {
                                    0
                                }),
                            );
                            result.insert(
                                "archive_file".to_owned(),
                                json!(revision_path
                                    .file_name()
                                    .unwrap_or_default()
                                    .to_string_lossy()),
                            );
                        }
                    }
                }
            }

            let revision_after = revision_file
                .metadata()
                .map_err(|_| document_error("document_metadata_failed"))?;
            let revision_path_check = open_source_file(&revision_path)?;
            let revision_path_after = revision_path_check
                .metadata()
                .map_err(|_| document_error("document_metadata_failed"))?;
            if !same_file_identity(&revision_before, &revision_after)
                || !same_file_identity(&revision_before, &revision_path_after)
                || !same_file_state(&revision_before, &revision_after)
                || !same_file_state(&revision_before, &revision_path_after)
            {
                return Err(BridgeError::new(
                    "revision_file_changed_during_verification",
                    "A selected historical document changed while it was being verified. No history verification result was accepted.",
                ));
            }

            archive_file_results.push(json!({
                "file_name": revision_path.file_name().unwrap_or_default().to_string_lossy(),
                "matched_versions": matched_versions,
                "matched": !matched_versions.is_empty()
            }));
        }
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

    let sidecar_final = open_source_file(&sidecar_path).map_err(|_| {
        BridgeError::new(
            "signature_sidecar_changed",
            "The .mjksig sidecar path changed during revision verification.",
        )
    })?;
    let sidecar_final_metadata = sidecar_final.metadata().map_err(|_| {
        BridgeError::new(
            "signature_sidecar_read_failed",
            "The .mjksig sidecar metadata could not be rechecked.",
        )
    })?;
    if !same_file_identity(&sidecar_before, &sidecar_final_metadata)
        || !same_file_state(&sidecar_before, &sidecar_final_metadata)
    {
        return Err(BridgeError::new(
            "signature_sidecar_changed",
            "The .mjksig sidecar changed during revision verification. No result was accepted.",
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

    let historical_revision_count = historical_revisions.len();
    let historically_verified_count = historical_revisions
        .iter()
        .filter(|revision| revision["verification_status"] == "verified")
        .count();
    let history_complete =
        historical_revision_count > 0 && historically_verified_count == historical_revision_count;
    let history_verification_status = if historical_revision_count == 0 {
        "not_applicable"
    } else if history_complete {
        "archive_verified"
    } else if historically_verified_count > 0 {
        "partially_archive_verified"
    } else {
        "commitment_only"
    };
    if historical_revision_count > 0 && !history_complete {
        if revision_paths.is_empty() {
            reasons.push("Earlier revisions were verified as signed commitments only; their original file bytes were not supplied.");
        } else {
            reasons.push("Some earlier revision files were not supplied or did not match the signed revision chain.");
        }
    }
    if archive_file_results
        .iter()
        .any(|file| file["matched"] == false)
    {
        reasons.push(
            "One or more selected historical files did not match any signed revision content hash.",
        );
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
        "revision_count": versions.len(),
        "history_verification_status": history_verification_status,
        "history_verification_complete": history_complete,
        "historically_verified_revision_count": historically_verified_count,
        "historical_revision_count": historical_revision_count,
        "historical_revisions": historical_revisions,
        "archive_files": archive_file_results,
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

/// Resolve exactly the signature algorithms declared by a record from an independent local
/// trust source where possible. Embedded public keys are a verification input only; they do
/// not independently establish signer identity.
fn resolve_expected_signer(
    record: &MajikSignatureRecordV2,
    trusted_key: Option<&MajikKey>,
    trusted_signers: &[ExpectedSignerV2],
) -> (ExpectedSignerV2, &'static str) {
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

    if let Some(signer) = caller_signer {
        (signer, "caller")
    } else if let Some(signer) = stored_signer {
        (signer, "trusted_store")
    } else {
        (
            ExpectedSignerV2 {
                signer_id,
                keys: record.to_json().keys,
            },
            "embedded",
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use majik_key::{MajikKeyCreateOptions, MnemonicLanguage};
    use majik_signature::{
        EnvelopeInputV2, SignFileV2Options, VerifyFileV2Options, DEFAULT_SIGNATURE_ALGORITHMS,
    };

    fn default_signature_algorithms() -> Vec<String> {
        DEFAULT_SIGNATURE_ALGORITHMS
            .iter()
            .map(|algorithm| algorithm.to_string())
            .collect()
    }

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
    fn sidecar_overwrite_requires_explicit_path_and_replaces_atomically() {
        let directory = tempfile::tempdir().expect("temporary sidecar directory");
        let sidecar = directory.path().join("signed.odt.mjksig");
        fs::write(&sidecar, b"previous sidecar").expect("write existing sidecar");

        let error = write_sidecar_noclobber(&sidecar, b"new sidecar")
            .expect_err("ordinary writes must not overwrite an existing sidecar");
        assert_eq!(error.code, "sidecar_exists");
        assert_eq!(
            fs::read(&sidecar).expect("read old sidecar"),
            b"previous sidecar"
        );

        write_sidecar_replace(&sidecar, b"replacement sidecar")
            .expect("explicit replacement should succeed");
        assert_eq!(
            fs::read(&sidecar).expect("read replacement"),
            b"replacement sidecar"
        );
    }

    #[cfg(unix)]
    #[test]
    fn sidecar_overwrite_rejects_symlink_targets() {
        use std::os::unix::fs::symlink;

        let directory = tempfile::tempdir().expect("temporary sidecar directory");
        let target = directory.path().join("real.mjksig");
        let sidecar = directory.path().join("linked.mjksig");
        fs::write(&target, b"keep this target").expect("write target");
        symlink(&target, &sidecar).expect("create sidecar link");

        let error = write_sidecar_replace(&sidecar, b"must not write")
            .expect_err("sidecar symlinks must be rejected");
        assert_eq!(error.code, "signature_sidecar_not_regular");
        assert_eq!(fs::read(&target).expect("read target"), b"keep this target");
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
                let result = sign_document_detached_with_options(
                    document.to_str().expect("UTF-8 test path"),
                    &key,
                    false,
                    &[],
                    &default_signature_algorithms(),
                    None,
                    None,
                )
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
    fn generated_envelope_timestamps_use_canonical_millisecond_utc_format() {
        let timestamp = canonical_timestamp_now();
        assert_eq!(timestamp.len(), 24);
        assert_eq!(&timestamp[19..20], ".");
        assert_eq!(&timestamp[23..24], "Z");
        assert!(OffsetDateTime::parse(&timestamp, &Rfc3339).is_ok());
    }

    #[test]
    fn expected_signer_can_append_streamingly_then_issuer_can_seal_original_envelope() {
        std::thread::Builder::new()
            .name("writer-expected-signer-append-test".to_owned())
            .stack_size(48 * 1024 * 1024)
            .spawn(|| {
                let directory = tempfile::tempdir().expect("test directory");
                let document = directory.path().join("multi-signer-report.odt");
                let original = b"multi-signer document content must remain identical\\n";
                fs::write(&document, original).expect("write source document");

                let issuer = ready_key();
                let expected_key = ready_key();
                let issuer_signer = MajikSignature::expected_signer_from_key(&issuer)
                    .expect("derive issuer signer descriptor");
                let expected = MajikSignature::expected_signer_from_key(&expected_key)
                    .expect("derive expected signer descriptor");
                let allowlist = [issuer_signer, expected];
                let issuer_result = sign_document_detached_with_options(
                    document.to_str().expect("UTF-8 document path"),
                    &issuer,
                    false,
                    &allowlist,
                    &default_signature_algorithms(),
                    Some("2027-01-15T12:00:00.000Z"),
                    None,
                )
                .expect("issuer creates allowlisted detached envelope");
                let adjacent_sidecar = issuer_result["sidecar_path"]
                    .as_str()
                    .expect("issuer sidecar path");
                let received_folder = directory.path().join("received");
                fs::create_dir_all(&received_folder).expect("create received folder");
                let sidecar = received_folder.join("issuer-provided.mjksig");
                fs::rename(adjacent_sidecar, &sidecar)
                    .expect("move issuer sidecar to received folder");
                let sidecar = sidecar.to_string_lossy().into_owned();

                let original_sidecar_bytes = fs::read(&sidecar).expect("read issuer sidecar");
                let inspection = inspect_detached_sidecar(&sidecar)
                    .expect("inspect newly created allowlisted envelope");
                assert_eq!(inspection["pending_signer_count"], 1);
                assert_eq!(inspection["can_be_sealed"], false);

                let unauthorized_key = ready_key();
                let unauthorized = append_signature_to_detached_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    &sidecar,
                    &unauthorized_key,
                    None,
                )
                .expect_err("a key outside the allowlist must not append");
                assert_eq!(unauthorized.code, "expected_signer_not_authorized");
                assert_eq!(
                    fs::read(&sidecar).expect("read unchanged issuer sidecar"),
                    original_sidecar_bytes
                );

                let initial = MajikSignatureEnvelopeV2::from_mjksig(&original_sidecar_bytes)
                    .expect("parse issuer envelope");
                let initial_info = initial.get_envelope_info();
                assert_eq!(initial_info.signature_count, 1);
                assert_eq!(
                    initial_info
                        .signatories
                        .as_ref()
                        .expect("signatories")
                        .pending
                        .len(),
                    1
                );
                assert_eq!(issuer_result["can_seal"], false);

                let appended = append_signature_to_detached_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    &sidecar,
                    &expected_key,
                    None,
                )
                .expect("expected signer appends their signature");
                assert_eq!(appended["appended"], true);
                assert_eq!(appended["pending_signer_count"], 0);
                assert_eq!(appended["signed_signer_count"], 2);
                assert_eq!(appended["can_seal"], false);
                assert_eq!(
                    fs::read(&document).expect("read unchanged document"),
                    original
                );

                let completed = MajikSignatureEnvelopeV2::from_mjksig(
                    &fs::read(&sidecar).expect("read completed sidecar"),
                )
                .expect("parse completed envelope");
                let completed_inspection = inspect_detached_sidecar(&sidecar)
                    .expect("inspect completed unsealed envelope");
                assert_eq!(completed_inspection["pending_signer_count"], 0);
                assert_eq!(completed_inspection["can_be_sealed"], true);

                let completed_info = completed.get_envelope_info();
                assert_eq!(completed_info.signature_count, 2);
                let appended_record = completed
                    .signatures()
                    .iter()
                    .find(|record| record.signer_id() == expected_key.fingerprint())
                    .expect("appended expected signer record");
                assert!(
                    find_signature_revision_index(appended_record, &completed)
                        .expect("resolve appended signer's revision")
                        .is_some(),
                    "each expected signer must commit to its own fileVersions entry"
                );
                assert!(completed_info
                    .signatories
                    .as_ref()
                    .expect("signatories")
                    .pending
                    .is_empty());
                assert_eq!(
                    completed_info.issuer.as_ref().expect("issuer").signer_id,
                    issuer.fingerprint()
                );

                let output_directory = directory.path().join("sealed output");
                fs::create_dir(&output_directory).expect("create alternate seal output directory");
                let sealed_filename = format!(
                    "Sealed_{}",
                    Path::new(&sidecar)
                        .file_name()
                        .expect("sidecar filename")
                        .to_string_lossy()
                );
                let prior_output = output_directory.join(&sealed_filename);
                fs::write(&prior_output, b"existing sealed file")
                    .expect("write existing sealed output");

                let conflict = seal_document_detached(
                    &sidecar,
                    issuer.fingerprint(),
                    Some(output_directory.to_str().expect("UTF-8 output directory")),
                    false,
                )
                .expect_err("existing sealed output must require a user decision");
                assert_eq!(conflict.code, "sidecar_exists");
                assert_eq!(
                    fs::read(&prior_output).expect("read existing sealed output"),
                    b"existing sealed file"
                );

                let seal_result = seal_document_detached(
                    &sidecar,
                    issuer.fingerprint(),
                    Some(output_directory.to_str().expect("UTF-8 output directory")),
                    true,
                )
                .expect("explicit overwrite seals to alternate folder");
                let sealed_path = seal_result["sealed_sidecar_path"]
                    .as_str()
                    .expect("sealed sidecar path");
                assert_eq!(Path::new(sealed_path).file_name(), prior_output.file_name());
                assert_eq!(
                    fs::canonicalize(Path::new(sealed_path)).expect("canonical sealed path"),
                    fs::canonicalize(&prior_output).expect("canonical expected sealed path")
                );
                assert_eq!(seal_result["sealed"], true);
                assert!(Path::new(sealed_path).is_file());

                let sealed = MajikSignatureEnvelopeV2::from_mjksig(
                    &fs::read(sealed_path).expect("read sealed sidecar"),
                )
                .expect("parse sealed envelope");
                assert!(sealed.is_sealed());
                assert_eq!(sealed.get_envelope_info().signature_count, 2);

                // The original remains the completed-but-unsealed envelope.
                let preserved = MajikSignatureEnvelopeV2::from_mjksig(
                    &fs::read(&sidecar).expect("read preserved original sidecar"),
                )
                .expect("parse preserved original");
                assert!(!preserved.is_sealed());
            })
            .expect("spawn high-stack expected signer test")
            .join()
            .expect("expected signer append test should finish");
    }

    #[test]
    fn issuer_cannot_seal_while_expected_signers_are_pending() {
        std::thread::Builder::new()
            .name("writer-pending-seal-test".to_owned())
            .stack_size(48 * 1024 * 1024)
            .spawn(|| {
                let directory = tempfile::tempdir().expect("test directory");
                let document = directory.path().join("pending-report.txt");
                fs::write(&document, b"pending signer fixture").expect("write document");
                let issuer = ready_key();
                let expected_key = ready_key();
                let issuer_signer = MajikSignature::expected_signer_from_key(&issuer)
                    .expect("derive issuer signer descriptor");
                let expected = MajikSignature::expected_signer_from_key(&expected_key)
                    .expect("derive expected signer descriptor");
                let allowlist = [issuer_signer, expected];
                let result = sign_document_detached_with_options(
                    document.to_str().expect("UTF-8 document path"),
                    &issuer,
                    false,
                    &allowlist,
                    &default_signature_algorithms(),
                    None,
                    None,
                )
                .expect("sign with pending expected signer");
                let error = seal_document_detached(
                    result["sidecar_path"].as_str().expect("sidecar path"),
                    issuer.fingerprint(),
                    None,
                    false,
                )
                .expect_err("sealing must wait until all expected signers complete");
                assert_eq!(error.code, "seal_signers_pending");
            })
            .expect("spawn high-stack pending-seal test")
            .join()
            .expect("pending-seal test should finish");
    }
    #[test]
    fn detached_signing_never_overwrites_an_existing_sidecar() {
        let directory = tempfile::tempdir().expect("test directory");
        let document = directory.path().join("report.txt");
        let sidecar = directory.path().join("report.txt.mjksig");
        fs::write(&document, b"document bytes").expect("write document");
        fs::write(&sidecar, b"keep this existing file").expect("write existing sidecar");

        let key = ready_key();
        let error = sign_document_detached_with_options(
            document.to_str().expect("UTF-8 test path"),
            &key,
            false,
            &[],
            &default_signature_algorithms(),
            None,
            None,
        )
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
        let error = sign_document_detached_with_options(
            alias.to_str().expect("UTF-8 test path"),
            &key,
            false,
            &[],
            &default_signature_algorithms(),
            None,
            None,
        )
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
                sign_document_detached_with_options(
                    document.to_str().expect("UTF-8 test path"),
                    &key,
                    false,
                    &[],
                    &default_signature_algorithms(),
                    None,
                    None,
                )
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
                sign_document_detached_with_options(
                    document.to_str().expect("UTF-8 test path"),
                    &signer_key,
                    false,
                    &[],
                    &default_signature_algorithms(),
                    None,
                    None,
                )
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

    #[test]
    fn detached_revision_history_is_commitment_only_until_original_files_are_supplied() {
        std::thread::Builder::new()
            .name("writer-historical-revision-test".to_owned())
            .stack_size(32 * 1024 * 1024)
            .spawn(|| {
                let directory = tempfile::tempdir().expect("test directory");
                let document = directory.path().join("revision-current.txt");
                let historical = directory.path().join("revision-original.txt");
                let sidecar_directory = directory.path().join("signature-evidence");
                fs::create_dir_all(&sidecar_directory).expect("create sidecar directory");
                let sidecar = sidecar_directory.join("renamed-revision-sidecar.bin");
                let original_bytes = b"the original saved document revision\n";
                let current_bytes = b"the current saved document revision\n";
                let first_key = ready_key();
                let second_key = ready_key();

                let first = MajikSignature::sign_file_detached(
                    original_bytes,
                    &first_key,
                    Some(&SignFileV2Options {
                        mime_type: Some("text/plain".to_owned()),
                        force_fallback: true,
                        ..Default::default()
                    }),
                )
                .expect("create first detached revision");
                let first_envelope = MajikSignatureEnvelopeV2::from_json(first.envelope.clone())
                    .expect("parse first revision envelope");
                let second = MajikSignature::sign_file_detached(
                    current_bytes,
                    &second_key,
                    Some(&SignFileV2Options {
                        existing_envelope: Some(EnvelopeInputV2::Envelope(Box::new(
                            first_envelope,
                        ))),
                        mime_type: Some("text/plain".to_owned()),
                        force_fallback: true,
                        ..Default::default()
                    }),
                )
                .expect("append second detached revision");

                fs::write(&historical, &first.blob).expect("write retained historical bytes");
                fs::write(&document, &second.blob).expect("write current document bytes");
                fs::write(&sidecar, &second.mjksig).expect("write revision sidecar");

                let commitment_only = verify_document_detached_with_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    sidecar.to_str().expect("UTF-8 sidecar path"),
                    None,
                    &[],
                )
                .expect("verify latest bytes and prior signature commitment");
                assert_eq!(commitment_only["integrity_valid"], true);
                assert_eq!(commitment_only["revision_count"], 2);
                assert_eq!(
                    commitment_only["history_verification_status"],
                    "commitment_only"
                );
                assert_eq!(commitment_only["history_verification_complete"], false);
                assert_eq!(
                    commitment_only["historical_revisions"][0]["content_verified"],
                    false
                );
                assert_eq!(
                    commitment_only["historical_revisions"][0]["verified_signature_count"],
                    0
                );
                assert_eq!(
                    commitment_only["historical_revisions"][0]["verification_status"],
                    "commitment_only"
                );

                let archive_verified = verify_document_revision_history_with_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    sidecar.to_str().expect("UTF-8 sidecar path"),
                    &[historical.to_string_lossy().into_owned()],
                    None,
                    &[],
                )
                .expect("verify retained historical bytes");
                assert_eq!(archive_verified["integrity_valid"], true);
                assert_eq!(
                    archive_verified["history_verification_status"],
                    "archive_verified"
                );
                assert_eq!(archive_verified["history_verification_complete"], true);
                assert_eq!(archive_verified["historically_verified_revision_count"], 1);
                assert_eq!(
                    archive_verified["historical_revisions"][0]["content_verified"],
                    true
                );
                assert_eq!(
                    archive_verified["historical_revisions"][0]["verification_status"],
                    "verified"
                );
                assert_eq!(archive_verified["archive_files"][0]["matched"], true);

                fs::write(&historical, b"tampered historical file bytes\n")
                    .expect("tamper retained historical bytes");
                let unmatched_archive = verify_document_revision_history_with_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    sidecar.to_str().expect("UTF-8 sidecar path"),
                    &[historical.to_string_lossy().into_owned()],
                    None,
                    &[],
                )
                .expect("return an explicit unmatched-file result");
                assert_eq!(unmatched_archive["integrity_valid"], true);
                assert_eq!(unmatched_archive["history_verification_complete"], false);
                assert_eq!(
                    unmatched_archive["historical_revisions"][0]["verification_status"],
                    "commitment_only"
                );
                assert_eq!(unmatched_archive["archive_files"][0]["matched"], false);
            })
            .expect("spawn high-stack historical revision test")
            .join()
            .expect("historical revision test thread should finish");
    }

    #[test]
    fn detached_verification_accepts_a_moved_and_renamed_sidecar() {
        std::thread::Builder::new()
            .name("writer-sidecar-recovery-test".to_owned())
            .stack_size(32 * 1024 * 1024)
            .spawn(|| {
                let directory = tempfile::tempdir().expect("test directory");
                let document = directory.path().join("recovered-report.odt");
                let retained_directory = directory.path().join("signature-evidence");
                let moved_sidecar = retained_directory.join("previously-exported-evidence.bin");
                fs::create_dir_all(&retained_directory).expect("create evidence directory");
                fs::write(&document, b"detached sidecar relocation fixture\n")
                    .expect("write document");

                let key = ready_key();
                let signed = sign_document_detached_with_options(
                    document.to_str().expect("UTF-8 document path"),
                    &key,
                    false,
                    &[],
                    &default_signature_algorithms(),
                    None,
                    None,
                )
                .expect("create adjacent sidecar");
                let adjacent_sidecar =
                    PathBuf::from(signed["sidecar_path"].as_str().expect("sidecar path"));
                fs::rename(&adjacent_sidecar, &moved_sidecar)
                    .expect("move and rename detached sidecar");

                let missing = verify_document_detached(
                    document.to_str().expect("UTF-8 document path"),
                    Some(&key),
                    &[],
                )
                .expect_err("adjacent lookup must not silently find a moved sidecar");
                assert_eq!(missing.code, "signature_sidecar_missing");

                let recovered = verify_document_detached_with_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    moved_sidecar.to_str().expect("UTF-8 sidecar path"),
                    Some(&key),
                    &[],
                )
                .expect("verify using explicitly selected sidecar");
                assert_eq!(recovered["integrity_valid"], true);
                assert_eq!(recovered["identity_trusted"], true);
                let expected_sidecar_path =
                    fs::canonicalize(&moved_sidecar).expect("canonicalize moved sidecar path");
                assert_eq!(
                    recovered["sidecar_path"],
                    expected_sidecar_path.to_string_lossy().as_ref()
                );

                let same_file = verify_document_detached_with_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    document.to_str().expect("UTF-8 document path"),
                    Some(&key),
                    &[],
                )
                .expect_err("document cannot be used as its own sidecar");
                assert_eq!(same_file.code, "signature_sidecar_is_document");

                let relative = verify_document_detached_with_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    "relative-evidence.mjksig",
                    Some(&key),
                    &[],
                )
                .expect_err("relative sidecar paths must be rejected");
                assert_eq!(relative.code, "invalid_signature_sidecar_path");
            })
            .expect("spawn high-stack sidecar recovery test")
            .join()
            .expect("sidecar recovery test should finish");
    }

    #[cfg(unix)]
    #[test]
    fn detached_verification_rejects_a_selected_symlink_sidecar() {
        use std::os::unix::fs::symlink;

        let directory = tempfile::tempdir().expect("test directory");
        let document = directory.path().join("selected-sidecar.odt");
        let real_sidecar = directory.path().join("real-evidence.mjksig");
        let linked_sidecar = directory.path().join("linked-evidence.mjksig");
        fs::write(&document, b"document bytes").expect("write document");
        fs::write(&real_sidecar, b"not a valid container").expect("write sidecar");
        symlink(&real_sidecar, &linked_sidecar).expect("create selected sidecar symlink");

        let error = verify_document_detached_with_sidecar(
            document.to_str().expect("UTF-8 document path"),
            linked_sidecar.to_str().expect("UTF-8 sidecar path"),
            None,
            &[],
        )
        .expect_err("selected symlink sidecar must be rejected");
        assert_eq!(error.code, "signature_sidecar_not_regular");
    }

    #[test]
    fn two_independent_expected_signers_complete_before_issuer_sealing_and_verification() {
        std::thread::Builder::new()
            .name("writer-two-expected-signers-regression".to_owned())
            .stack_size(64 * 1024 * 1024)
            .spawn(|| {
                let directory = tempfile::tempdir().expect("test directory");
                let document = directory.path().join("two-signer-report.odt");
                let original = b"synthetic multi-signer Writer evidence\\n";
                fs::write(&document, original).expect("write document");

                // Each generated key is independent; only the issuer's public policy
                // is shared with the two expected signers.
                let issuer = ready_key();
                let signer_a = ready_key();
                let signer_b = ready_key();
                let unauthorized = ready_key();
                assert_ne!(issuer.fingerprint(), signer_a.fingerprint());
                assert_ne!(signer_a.fingerprint(), signer_b.fingerprint());

                let allowlist = [
                    MajikSignature::expected_signer_from_key(&issuer)
                        .expect("issuer public descriptor"),
                    MajikSignature::expected_signer_from_key(&signer_a)
                        .expect("first expected signer descriptor"),
                    MajikSignature::expected_signer_from_key(&signer_b)
                        .expect("second expected signer descriptor"),
                ];
                let created = sign_document_detached_with_options(
                    document.to_str().expect("UTF-8 document path"),
                    &issuer,
                    false,
                    &allowlist,
                    &default_signature_algorithms(),
                    None,
                    None,
                )
                .expect("issuer creates two-signer envelope");
                let sidecar = created["sidecar_path"]
                    .as_str()
                    .expect("created sidecar path")
                    .to_owned();
                assert_eq!(created["expected_signer_count"], 3);
                assert_eq!(created["signed_signer_count"], 1);
                assert_eq!(created["pending_signer_count"], 2);
                assert_eq!(created["can_seal"], false);

                let original_sidecar = fs::read(&sidecar).expect("read initial sidecar");
                let pending = inspect_detached_sidecar(&sidecar).expect("inspect pending envelope");
                assert_eq!(pending["pending_signer_count"], 2);
                assert_eq!(pending["can_be_sealed"], false);

                let rejected = append_signature_to_detached_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    &sidecar,
                    &unauthorized,
                    None,
                )
                .expect_err("a signer outside the issuer allowlist must be rejected");
                assert_eq!(rejected.code, "expected_signer_not_authorized");
                assert_eq!(
                    fs::read(&sidecar).expect("sidecar remains unchanged after rejection"),
                    original_sidecar
                );

                let first_append = append_signature_to_detached_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    &sidecar,
                    &signer_a,
                    None,
                )
                .expect("first invited signer appends");
                assert_eq!(first_append["signed_signer_count"], 2);
                assert_eq!(first_append["pending_signer_count"], 1);
                assert_eq!(first_append["can_seal"], false);
                let sidecar_after_first_append =
                    fs::read(&sidecar).expect("capture sidecar before duplicate attempt");

                let duplicate = append_signature_to_detached_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    &sidecar,
                    &signer_a,
                    None,
                )
                .expect_err("the same expected signer must not sign twice");
                assert_eq!(duplicate.code, "expected_signer_not_authorized");
                assert_eq!(
                    fs::read(&sidecar)
                        .expect("sidecar remains unchanged after duplicate rejection"),
                    sidecar_after_first_append
                );

                let second_append = append_signature_to_detached_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    &sidecar,
                    &signer_b,
                    None,
                )
                .expect("second invited signer appends");
                assert_eq!(second_append["signed_signer_count"], 3);
                assert_eq!(second_append["pending_signer_count"], 0);
                assert_eq!(second_append["can_seal"], false);
                assert_eq!(fs::read(&document).expect("read signed document"), original);

                let completed =
                    inspect_detached_sidecar(&sidecar).expect("inspect completed envelope");
                assert_eq!(completed["pending_signer_count"], 0);
                assert_eq!(completed["can_be_sealed"], true);

                let all_trusted = [
                    MajikSignature::expected_signer_from_key(&issuer)
                        .expect("issuer trust descriptor"),
                    MajikSignature::expected_signer_from_key(&signer_a)
                        .expect("signer A trust descriptor"),
                    MajikSignature::expected_signer_from_key(&signer_b)
                        .expect("signer B trust descriptor"),
                ];
                let fully_pinned = verify_document_detached(
                    document.to_str().expect("UTF-8 document path"),
                    None,
                    &all_trusted,
                )
                .expect("verify using all three independent trust descriptors");
                assert_eq!(fully_pinned["integrity_valid"], true);
                assert_eq!(fully_pinned["identity_trusted"], true);
                assert_eq!(fully_pinned["trust_status"], "identity_pinned");
                assert_eq!(fully_pinned["trusted_signer_count"], 3);

                // The bridge's user-facing verification modes intentionally select
                // one independent identity at a time. The other records remain
                // integrity-checked but are not silently promoted to trusted.
                let one_contact = MajikSignature::expected_signer_from_key(&signer_a)
                    .expect("one contact trust descriptor");
                let partially_pinned = verify_document_detached(
                    document.to_str().expect("UTF-8 document path"),
                    None,
                    &[one_contact],
                )
                .expect("verify with one explicitly trusted signer");
                assert_eq!(partially_pinned["integrity_valid"], true);
                assert_eq!(partially_pinned["identity_trusted"], false);
                assert_eq!(partially_pinned["trust_status"], "partially_trusted");
                assert_eq!(partially_pinned["trusted_signer_count"], 1);

                let wrong_issuer =
                    seal_document_detached(&sidecar, unauthorized.fingerprint(), None, false)
                        .expect_err("only the original issuer may seal");
                assert_eq!(wrong_issuer.code, "seal_issuer_required");

                let sealed = seal_document_detached(&sidecar, issuer.fingerprint(), None, false)
                    .expect("original issuer seals the completed envelope");
                assert_eq!(sealed["sealed"], true);
                let sealed_path = sealed["sealed_sidecar_path"]
                    .as_str()
                    .expect("sealed sidecar path");
                assert!(Path::new(sealed_path).is_file());

                let sealed_verification = verify_document_detached_with_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    sealed_path,
                    None,
                    &all_trusted,
                )
                .expect("verify all signer records and the seal");
                assert_eq!(sealed_verification["integrity_valid"], true);
                assert_eq!(sealed_verification["identity_trusted"], true);
                assert_eq!(sealed_verification["seal_present"], true);
                assert_eq!(sealed_verification["seal_integrity_valid"], true);

                // Sealing creates a distinct evidence file and never mutates the
                // completed unsealed envelope that was originally circulated.
                let preserved_original = MajikSignatureEnvelopeV2::from_mjksig(
                    &fs::read(&sidecar).expect("read original envelope"),
                )
                .expect("parse original unsealed envelope");
                assert!(!preserved_original.is_sealed());

                fs::write(&document, b"attacker-modified document bytes\\n")
                    .expect("tamper with document");
                let tampered = verify_document_detached_with_sidecar(
                    document.to_str().expect("UTF-8 document path"),
                    sealed_path,
                    None,
                    &all_trusted,
                )
                .expect("tampering produces a verification result");
                assert_eq!(tampered["integrity_valid"], false);
                assert_eq!(tampered["identity_trusted"], false);
                assert_eq!(tampered["trust_status"], "invalid");
            })
            .expect("spawn high-stack two-signer regression")
            .join()
            .expect("two-signer regression should finish");
    }

    #[test]
    fn expiration_inputs_reject_malformed_and_past_values() {
        let malformed = validate_valid_until("not-an-iso8601-date")
            .expect_err("malformed expiration must be rejected");
        assert_eq!(malformed.code, "valid_until_invalid");

        let past = validate_valid_until("2000-01-01T00:00:00Z")
            .expect_err("past expiration must be rejected");
        assert_eq!(past.code, "valid_until_past");
    }
}

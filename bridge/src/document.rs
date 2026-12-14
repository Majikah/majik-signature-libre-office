//! Bounded-memory detached signing of saved local documents.
//!
//! This module deliberately hashes the exact bytes from the source file. It does not
//! strip existing embedded envelopes or rewrite the original document.

use std::{
    ffi::OsString,
    fs::{self, File, Metadata},
    io::Write,
    path::{Path, PathBuf},
    time::SystemTime,
};

use majik_key::MajikKey;
use majik_signature::{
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
    drop(streaming);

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
}

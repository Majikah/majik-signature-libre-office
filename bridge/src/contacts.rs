//! Public-only trusted contact storage backed by the Majik Contact data model.
//!
//! Contacts are validated and normalized by majik-contact, then persisted in the bridge's shared
//! SQLCipher database. The store adds the application trust policy: contacts must contain at
//! least one supported signing key, may not identify or reuse a signing key belonging to a local
//! account, and are never returned to the Python UI with raw public-key bytes.

use std::{
    collections::BTreeMap,
    fs::{self, File},
    io::{Cursor, Read},
    path::Path,
};

#[cfg(test)]
use std::path::PathBuf;

use base64::{
    engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD},
    Engine as _,
};
use flate2::read::GzDecoder;
use majik_contact::{
    normalize_majik_contact_card_slice, ContactPublicKeyEntry, MajikContact, MajikContactDataV2,
    MajikContactMeta,
};
use majik_key::MajikKey;
use majik_signature::{
    protocol::v2::{ExpectedSignerV2, SignerKeyEntry},
    MajikSignature, SignatureHandlerRegistry,
};
use rusqlite::params;
use serde_json::{json, Value};
use sha3::{Digest, Sha3_512};

use crate::{
    database::{lock_connection, SharedConnection},
    BridgeError,
};

const MAX_CONTACTS: usize = 256;
pub(crate) const MAX_CONTACT_JSON_BYTES: usize = 16 * 1024 * 1024;
const MAX_CONTACT_PNG_RGBA_BYTES: usize = 64 * 1024 * 1024;
const PNG_SIGNATURE: &[u8; 8] = b"\x89PNG\r\n\x1a\n";

/// Owns independently added public contact identities. It never stores private keys.
pub(crate) struct ContactStore {
    connection: SharedConnection,
    contacts: BTreeMap<String, MajikContact>,
}

impl ContactStore {
    /// Open the shared SQLCipher-backed contact repository and migrate legacy JSON files.
    pub(crate) fn open_with_connection(
        connection: SharedConnection,
        legacy_root: &Path,
    ) -> Result<Self, BridgeError> {
        let mut contacts: BTreeMap<String, MajikContact> = BTreeMap::new();
        {
            let guard = lock_connection(&connection)?;
            let mut statement = guard
                .prepare("SELECT id, fingerprint, json FROM contacts ORDER BY rowid")
                .map_err(|_| storage_error())?;
            let rows = statement
                .query_map([], |row| {
                    Ok((
                        row.get::<_, String>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, String>(2)?,
                    ))
                })
                .map_err(|_| storage_error())?;

            for row in rows {
                let (id, fingerprint, json) = row.map_err(|_| storage_error())?;
                let contact = parse_contact_json(json.as_bytes())?;
                validate_contact_signing_keys(&contact)?;
                if contact.id() != id || contact.fingerprint() != fingerprint {
                    return Err(BridgeError::new(
                        "contact_storage_invalid",
                        "A trusted-contact database row does not match its validated identity.",
                    ));
                }
                if contacts.len() >= MAX_CONTACTS
                    || contacts.contains_key(&id)
                    || contacts
                        .values()
                        .any(|existing| existing.fingerprint() == fingerprint)
                {
                    return Err(BridgeError::new(
                        "contact_storage_invalid",
                        "The trusted-contact database contains duplicate identities or exceeds its contact limit.",
                    ));
                }
                contacts.insert(id, contact);
            }
        }

        Self::migrate_legacy_json_files(&connection, legacy_root, &mut contacts)?;
        Ok(Self {
            connection,
            contacts,
        })
    }

    /// Test-only convenience constructor. Production always shares the AccountStore connection.
    #[cfg(test)]
    pub(crate) fn open(legacy_root: PathBuf) -> Result<Self, BridgeError> {
        use crate::database::{create_private_directory, open_sqlcipher};

        create_private_directory(&legacy_root)?;
        let database_path = legacy_root
            .parent()
            .unwrap_or(&legacy_root)
            .join("test-majik-signature.sqlite3");
        let connection = open_sqlcipher(&database_path, &"b".repeat(64))?;
        Self::open_with_connection(connection, &legacy_root)
    }

    fn migrate_legacy_json_files(
        connection: &SharedConnection,
        legacy_root: &Path,
        contacts: &mut BTreeMap<String, MajikContact>,
    ) -> Result<(), BridgeError> {
        let metadata = match fs::symlink_metadata(legacy_root) {
            Ok(metadata) => metadata,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(()),
            Err(_) => return Err(storage_error()),
        };
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(BridgeError::new(
                "contact_storage_invalid",
                "The legacy contact storage path is not a regular directory.",
            ));
        }

        for item in fs::read_dir(legacy_root).map_err(|_| storage_error())? {
            let item = item.map_err(|_| storage_error())?;
            let path = item.path();
            if path.extension().and_then(|value| value.to_str()) != Some("json") {
                continue;
            }

            let file_type = item.file_type().map_err(|_| storage_error())?;
            if !file_type.is_file() {
                return Err(BridgeError::new(
                    "contact_storage_invalid",
                    "A legacy contact entry is not a regular file.",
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
                    "A legacy contact entry is empty or exceeds the 16 MiB JSON limit.",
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
                    "A legacy contact file changed while it was being migrated.",
                ));
            }

            let contact = parse_contact_json(&bytes)?;
            validate_contact_signing_keys(&contact)?;
            let expected_path = contact_path(legacy_root, contact.fingerprint());
            if expected_path.file_name() != path.file_name() {
                return Err(BridgeError::new(
                    "contact_storage_invalid",
                    "A legacy contact entry does not match its stored fingerprint.",
                ));
            }

            let id = contact.id().to_owned();
            if let Some(existing) = contacts.get(&id) {
                if existing.fingerprint() != contact.fingerprint() {
                    return Err(BridgeError::new(
                        "contact_storage_invalid",
                        "A legacy contact conflicts with an existing database identity.",
                    ));
                }
                fs::remove_file(&path).map_err(|_| storage_error())?;
                continue;
            }
            if contacts
                .values()
                .any(|existing| existing.fingerprint() == contact.fingerprint())
                || contacts.len() >= MAX_CONTACTS
            {
                return Err(BridgeError::new(
                    "contact_storage_invalid",
                    "The legacy contact store contains a duplicate identity or exceeds its contact limit.",
                ));
            }

            let serialized = contact.to_json().map_err(|_| storage_error())?;
            let json = serde_json::to_string(&serialized).map_err(|_| storage_error())?;
            {
                let guard = lock_connection(connection)?;
                guard
                    .execute(
                        "INSERT INTO contacts (id, fingerprint, json) VALUES (?1, ?2, ?3)",
                        params![contact.id(), contact.fingerprint(), &json],
                    )
                    .map_err(|_| storage_error())?;

                let stored_json: String = guard
                    .query_row(
                        "SELECT json FROM contacts WHERE id = ?1",
                        params![contact.id()],
                        |row| row.get(0),
                    )
                    .map_err(|_| storage_error())?;
                if stored_json != json {
                    return Err(BridgeError::new(
                        "contact_storage_migration_failed",
                        "The migrated contact record did not match the normalized source data.",
                    ));
                }
                let stored_contact = parse_contact_json(stored_json.as_bytes())?;
                validate_contact_signing_keys(&stored_contact)?;
                if stored_contact.id() != contact.id()
                    || stored_contact.fingerprint() != contact.fingerprint()
                {
                    return Err(BridgeError::new(
                        "contact_storage_migration_failed",
                        "The migrated contact record did not retain its validated identity.",
                    ));
                }
            }

            contacts.insert(id, contact);
            // Delete only after the encrypted database row has committed successfully.
            fs::remove_file(&path).map_err(|_| storage_error())?;
        }

        // Remove the old directory only when migration left it completely empty.
        if fs::read_dir(legacy_root)
            .map_err(|_| storage_error())?
            .next()
            .is_none()
        {
            fs::remove_dir(legacy_root).map_err(|_| storage_error())?;
        }

        Ok(())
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

        let contact = parse_contact_input(bytes)?;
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
        let json = serde_json::to_string(&serialized).map_err(|_| storage_error())?;
        if json.len() > MAX_CONTACT_JSON_BYTES {
            return Err(BridgeError::new(
                "contact_input_size_invalid",
                "The normalized contact JSON exceeds the 16 MiB storage limit.",
            ));
        }

        {
            let guard = lock_connection(&self.connection)?;
            guard
                .execute(
                    "INSERT INTO contacts (id, fingerprint, json) VALUES (?1, ?2, ?3)",
                    params![contact.id(), contact.fingerprint(), json],
                )
                .map_err(|_| storage_error())?;
        }

        let summary = contact_summary(&contact);
        self.contacts.insert(contact.id().to_owned(), contact);
        Ok(summary)
    }

    /// Return safe contact metadata only; public-key bytes remain inside the Rust store.
    pub(crate) fn list(&self) -> Vec<Value> {
        self.contacts.values().map(contact_summary).collect()
    }

    /// Return matching contact IDs when a query fragment occurs in a public key.
    ///
    /// Public-key bytes stay inside the Rust contact store; only IDs are returned to
    /// the Python UI. Base64 searches are case-sensitive, while hex searches are
    /// case-insensitive and accept an optional 0x prefix.
    pub(crate) fn search_public_keys(&self, query: &str) -> Vec<String> {
        let compact_query = query
            .chars()
            .filter(|value| !value.is_whitespace())
            .collect::<String>();
        if compact_query.len() < 8 || compact_query.len() > 4096 {
            return Vec::new();
        }
        let hex_query = compact_query
            .strip_prefix("0x")
            .or_else(|| compact_query.strip_prefix("0X"))
            .unwrap_or(&compact_query)
            .to_ascii_lowercase();

        self.contacts
            .values()
            .filter(|contact| {
                contact.get_public_keys().into_iter().any(|key| {
                    let standard = STANDARD.encode(&key.public_key);
                    let url_safe = URL_SAFE_NO_PAD.encode(&key.public_key);
                    let hexadecimal = key
                        .public_key
                        .iter()
                        .map(|byte| format!("{:02x}", byte))
                        .collect::<String>();
                    standard.contains(&compact_query)
                        || url_safe.contains(&compact_query)
                        || hexadecimal.contains(&hex_query)
                })
            })
            .map(|contact| contact.id().to_owned())
            .collect()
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
        if !self.contacts.contains_key(id) {
            return Err(BridgeError::new(
                "contact_not_found",
                "The requested trusted contact was not found.",
            ));
        }
        let removed = {
            let guard = lock_connection(&self.connection)?;
            guard
                .execute("DELETE FROM contacts WHERE id = ?1", params![id])
                .map_err(|_| storage_error())?
        };
        if removed != 1 {
            return Err(storage_error());
        }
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

/// Accept contact JSON/card JSON or a MajikBytes PNG contact invite.
fn parse_contact_input(bytes: &[u8]) -> Result<MajikContact, BridgeError> {
    if !bytes.starts_with(PNG_SIGNATURE) {
        return parse_contact_json(bytes);
    }

    // MajikBytes.fromPNG(file).bytes yields the UTF-8 invite string. The desktop
    // contact manager stores a standard-Base64 gzip contact-card JSON in it.
    let invite_bytes = decode_majikbytes_png(bytes)?;
    let invite = std::str::from_utf8(&invite_bytes).map_err(|_| {
        BridgeError::new(
            "contact_png_invalid",
            "The MajikBytes PNG payload is not valid UTF-8 contact invite data.",
        )
    })?;
    let invite = invite.trim();
    if invite.is_empty() {
        return Err(BridgeError::new(
            "contact_png_invalid",
            "The MajikBytes PNG contains an empty contact invite.",
        ));
    }

    let compressed = STANDARD.decode(invite.as_bytes()).map_err(|_| {
        BridgeError::new(
            "contact_png_invalid",
            "The MajikBytes PNG contact invite is not valid standard Base64.",
        )
    })?;
    if !compressed.starts_with(&[0x1f, 0x8b]) {
        return Err(BridgeError::new(
            "contact_png_invalid",
            "The decoded contact invite is not a gzip-compressed Majik Contact card.",
        ));
    }

    let mut json = Vec::new();
    GzDecoder::new(compressed.as_slice())
        .take((MAX_CONTACT_JSON_BYTES + 1) as u64)
        .read_to_end(&mut json)
        .map_err(|_| {
            BridgeError::new(
                "contact_png_invalid",
                "The MajikBytes PNG contact invite could not be decompressed.",
            )
        })?;
    if json.is_empty() || json.len() > MAX_CONTACT_JSON_BYTES {
        return Err(BridgeError::new(
            "contact_input_size_invalid",
            "The decompressed contact card is empty or exceeds the 16 MiB JSON limit.",
        ));
    }

    parse_contact_json(&json)
}

/// Decode the versioned MajikBytes v1 string payload embedded in RGB PNG channels.
/// The payload-length sentinel, SHA3-512 footer, and source-type prefix match the
/// public MajikBytes.fromPNG() implementation used by the desktop contact importer.
fn decode_majikbytes_png(png_bytes: &[u8]) -> Result<Vec<u8>, BridgeError> {
    let mut decoder = png::Decoder::new(Cursor::new(png_bytes));
    decoder.set_transformations(png::Transformations::EXPAND | png::Transformations::STRIP_16);
    let mut reader = decoder.read_info().map_err(|_| {
        BridgeError::new(
            "contact_png_invalid",
            "The selected contact PNG could not be decoded.",
        )
    })?;
    let output_size = reader.output_buffer_size().ok_or_else(|| {
        BridgeError::new(
            "contact_png_invalid",
            "The contact PNG dimensions are invalid or too large.",
        )
    })?;
    if output_size == 0 || output_size > MAX_CONTACT_PNG_RGBA_BYTES {
        return Err(BridgeError::new(
            "contact_png_too_large",
            "The decoded contact PNG exceeds the 64 MiB pixel-buffer limit.",
        ));
    }

    let mut decoded = vec![0u8; output_size];
    let info = reader.next_frame(&mut decoded).map_err(|_| {
        BridgeError::new(
            "contact_png_invalid",
            "The selected contact PNG pixel data is corrupt or incomplete.",
        )
    })?;
    if info.bit_depth != png::BitDepth::Eight {
        return Err(BridgeError::new(
            "contact_png_invalid",
            "The MajikBytes contact PNG must decode to 8-bit pixel channels.",
        ));
    }

    let width = info.width as usize;
    let height = info.height as usize;
    if width == 0 || height < 3 {
        return Err(BridgeError::new(
            "contact_png_invalid",
            "The MajikBytes contact PNG is missing its data, sentinel, or hash rows.",
        ));
    }
    let pixel_count = width.checked_mul(height).ok_or_else(png_invalid_buffer)?;
    let rgba_size = pixel_count.checked_mul(4).ok_or_else(png_invalid_buffer)?;
    if rgba_size > MAX_CONTACT_PNG_RGBA_BYTES {
        return Err(BridgeError::new(
            "contact_png_too_large",
            "The decoded contact PNG exceeds the 64 MiB pixel-buffer limit.",
        ));
    }

    let source = &decoded[..info.buffer_size()];
    let rgba = match info.color_type {
        png::ColorType::Rgba => source.to_vec(),
        png::ColorType::Rgb => {
            if source.len() != pixel_count * 3 {
                return Err(png_invalid_buffer());
            }
            source
                .as_chunks::<3>()
                .0
                .iter()
                .flat_map(|pixel| [pixel[0], pixel[1], pixel[2], 255])
                .collect::<Vec<_>>()
        }
        png::ColorType::Grayscale => source
            .iter()
            .flat_map(|value| [*value, *value, *value, 255])
            .collect::<Vec<_>>(),
        png::ColorType::GrayscaleAlpha => {
            if source.len() != pixel_count * 2 {
                return Err(png_invalid_buffer());
            }
            source
                .as_chunks::<2>()
                .0
                .iter()
                .flat_map(|pixel| [pixel[0], pixel[0], pixel[0], pixel[1]])
                .collect::<Vec<_>>()
        }
        png::ColorType::Indexed => {
            return Err(BridgeError::new(
                "contact_png_invalid",
                "The contact PNG palette could not be expanded to pixel channels.",
            ))
        }
    };
    if rgba.len() != rgba_size {
        return Err(png_invalid_buffer());
    }

    let row_bytes = width.checked_mul(4).ok_or_else(png_invalid_buffer)?;
    let mut sentinel = None;
    for y in (0..height - 1).rev() {
        let row_start = y.checked_mul(row_bytes).ok_or_else(png_invalid_buffer)?;
        let possible_length = ((rgba[row_start] as usize) << 16)
            | ((rgba[row_start + 1] as usize) << 8)
            | rgba[row_start + 2] as usize;
        if possible_length == 0 {
            continue;
        }

        let is_sentinel = (1..width).all(|pixel| {
            let offset = row_start + pixel * 4;
            rgba[offset] == 0 && rgba[offset + 1] == 0 && rgba[offset + 2] == 0
        });
        if is_sentinel {
            sentinel = Some((y, possible_length));
            break;
        }
    }

    let (sentinel_row, payload_length) = sentinel.ok_or_else(|| {
        BridgeError::new(
            "contact_png_invalid",
            "The MajikBytes sentinel row was not found in the contact PNG.",
        )
    })?;
    let hash_row = sentinel_row + 1;
    if payload_length < 3
        || hash_row >= height
        || payload_length > sentinel_row.saturating_mul(width).saturating_mul(3)
    {
        return Err(BridgeError::new(
            "contact_png_invalid",
            "The MajikBytes payload length or footer row is invalid.",
        ));
    }

    let stored_hash = read_png_rgb_bytes(
        &rgba,
        width.checked_mul(hash_row).ok_or_else(png_invalid_buffer)?,
        64,
    )?;
    let prefixed = read_png_rgb_bytes(&rgba, 0, payload_length)?;
    let digest = Sha3_512::digest(&prefixed);
    if digest[..] != stored_hash[..] {
        return Err(BridgeError::new(
            "contact_png_integrity_failed",
            "The MajikBytes PNG SHA3-512 integrity check failed.",
        ));
    }
    if prefixed[0] != 0 || prefixed[1] != 1 {
        return Err(BridgeError::new(
            "contact_png_invalid",
            "The PNG payload is not a supported MajikBytes v1 string.",
        ));
    }

    Ok(prefixed[2..].to_vec())
}

fn read_png_rgb_bytes(
    rgba: &[u8],
    pixel_offset: usize,
    byte_count: usize,
) -> Result<Vec<u8>, BridgeError> {
    if !rgba.len().is_multiple_of(4) {
        return Err(png_invalid_buffer());
    }
    let pixel_count = rgba.len() / 4;
    let required_pixels = byte_count.div_ceil(3);
    let end_pixel = pixel_offset
        .checked_add(required_pixels)
        .ok_or_else(png_invalid_buffer)?;
    if end_pixel > pixel_count {
        return Err(png_invalid_buffer());
    }

    let mut output = Vec::with_capacity(byte_count);
    for index in 0..byte_count {
        let pixel = pixel_offset + index / 3;
        let channel = index % 3;
        output.push(rgba[pixel * 4 + channel]);
    }
    Ok(output)
}

fn png_invalid_buffer() -> BridgeError {
    BridgeError::new(
        "contact_png_invalid",
        "The MajikBytes PNG payload is outside the decoded image bounds.",
    )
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
    fn majikbytes_png_contact_cards_import_and_normalize() {
        const SAMPLE_CONTACT_CARD_PNG_BASE64: &str = concat!(
            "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",
            "TcvPftj5TZzVa7lfnjzdFX43o6NF9I0xeXGhqXsM8j7iYM5CEfjKc2abAXbV",
            "YV6KpLmOo1eUWkywLdA7Ay7KmnSgkyg171ZjFy2QTI+w33C8lMiZwGpyR/QK",
            "Vps7Z1tCynT8m4zijVAeZ2I/+g2XHs89aTvkx2x7LMQDq65BV3bJbgl6rnPL",
            "OyxePkdtg+Ls6aU1XtKnFFXWa5n10Wfm5JwWW7T4hBK09KUxat7ivA3mU5/7",
            "3ubiShzWArOpSD1IcHKDVTnHvLuMTwWeKuIfNG5GF6tVua9U8santdZE84KB",
            "4JNOfCz7zM9B3vOdLjksNryEA4o0pNw2lNGDRhiRHwys/Y1zfMQrM+rKY3Cd",
            "8TysGb7PdAcntMmbsjywyjTG1pLUOHAxl4hywFA8kfZnbE8qTnUmP8fYxZXb",
            "skswHeGtIurXl1NdMRMejDsx/XNMXczQ9xKracpxouLIOj+u4DNpbfI4Y2c7",
            "LNa/cHpMf5hSFwF9Q6d230zaElvUKFOFW1jSE1f4S5PDL2roLnmZMtZmhOJL",
            "dJWC4+PIpFqwS05clz3OvZib2GMqififFtWQ+HgG7/pE/ahR3QWx4xHvJO43",
            "Byc9YZ1sLpnH8ZWy6dT8eKcRaWrh5V+SQYq1qNG+Cr3HE33iICkDVKFgrcpY",
            "ypb76kSgaIzqkNxVCRUPMegT7Db4cYnRH+CYH/JqgGepPM0dobdFtJ4cwz6r",
            "7hzVD4idDOs+Z9vd0pXGKP0YLbFQZI/Zr09+cxyzy2V1ZV/ZmB+fn3uScBuF",
            "JPaOz3JA97tkebYY6yW94Zd9JpBdHkhVwGTUZ3ju8thP6dQX8vORS+FwvU75",
            "JA+2Cxlrv+bcJCTigL4s8Nj6LB9fPsshw+Ef8Ac/P/z8H8/f/1//F8v/n+ef",
            "/NW/4F//ze/z5//lzl/9zd/lD//VP6T94/9BYf4jRt4f8Z/tf89//8P/Seff",
            "/TP+8e/+mn/wH/4tf+8vH/zpf/s7KL/7Hfmf/VP+07/5Pf7ln/9t/uT1H/mL",
            "f37mv/4/Evu/AfL6gk+8mxvnAAAAAElFTkSuQmCC",
        );
        let png = STANDARD
            .decode(SAMPLE_CONTACT_CARD_PNG_BASE64)
            .expect("decode checked-in contact PNG fixture");

        let directory = tempfile::tempdir().expect("temporary directory");
        let mut store =
            ContactStore::open(directory.path().join("contacts")).expect("open contact store");
        let summary = store
            .import(&png, &BTreeMap::new())
            .expect("import MajikBytes PNG contact card");

        let id = summary["id"].as_str().expect("contact id").to_owned();
        let exported = store.export(&id).expect("export normalized contact");
        let normalized = MajikContact::from_json_slice(exported.as_bytes())
            .expect("parse normalized contact JSON");
        assert_eq!(normalized.id(), id);
        assert!(!normalized.fingerprint().is_empty());
        assert!(normalized.get_public_keys().iter().any(|key| {
            SignatureHandlerRegistry::list().iter().any(|algorithm| {
                algorithm.id == key.id && key.public_key.len() == algorithm.public_key_bytes
            })
        }));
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

        let persisted: String = {
            let connection = lock_connection(&store.connection).expect("lock database");
            connection
                .query_row(
                    "SELECT json FROM contacts WHERE id = ?1",
                    params!["alice"],
                    |row| row.get(0),
                )
                .expect("read SQLCipher contact row")
        };
        let persisted_value: Value =
            serde_json::from_str(&persisted).expect("parse persisted contact JSON");
        assert_eq!(persisted_value["schemaVersion"], 2);
        assert!(!serde_json::to_string(&store.list())
            .unwrap()
            .contains("public_key"));

        let reopened = ContactStore::open(root).expect("reopen contact store");
        assert_eq!(reopened.list().len(), 1);
        assert_eq!(reopened.list()[0]["id"], "alice");
    }

    #[test]
    fn migrates_legacy_contact_json_into_sqlcipher_before_removing_the_file() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let root = directory.path().join("contacts");
        fs::create_dir_all(&root).expect("create legacy contact directory");
        let contact = sample_contact("legacy-alice", "legacy-alice-fingerprint");
        let json = serde_json::to_vec(&contact.to_json().expect("serialize legacy contact"))
            .expect("encode legacy contact");
        let legacy_path = contact_path(&root, contact.fingerprint());
        fs::write(&legacy_path, json).expect("write legacy contact JSON");

        let store = ContactStore::open(root.clone()).expect("migrate legacy contact");
        assert!(
            !legacy_path.exists(),
            "legacy JSON removed after database commit"
        );
        assert_eq!(store.list().len(), 1);
        assert_eq!(store.list()[0]["id"], "legacy-alice");

        let stored: String = {
            let guard = lock_connection(&store.connection).expect("lock database");
            guard
                .query_row(
                    "SELECT json FROM contacts WHERE id = ?1",
                    params!["legacy-alice"],
                    |row| row.get(0),
                )
                .expect("read migrated contact row")
        };
        let stored_value: Value =
            serde_json::from_str(&stored).expect("parse migrated contact JSON");
        assert_eq!(stored_value["schemaVersion"], 2);
    }

    #[test]
    fn public_key_search_returns_only_matching_contact_ids() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let root = directory.path().join("contacts");
        let mut store = ContactStore::open(root).expect("open contact store");
        let contact = sample_contact("alice", "alice-fingerprint");
        let public_key = contact
            .get_public_keys()
            .into_iter()
            .find(|key| key.id == "classic:ed25519")
            .expect("Ed25519 public key")
            .public_key;
        let serialized = serde_json::to_vec(&contact.to_json().expect("serialize contact"))
            .expect("encode contact JSON");
        store
            .import(&serialized, &BTreeMap::new())
            .expect("import contact");

        let base64 = STANDARD.encode(&public_key);
        let base64_matches = store.search_public_keys(&base64[4..20]);
        assert_eq!(base64_matches, vec!["alice".to_string()]);

        let hexadecimal = public_key
            .iter()
            .map(|byte| format!("{:02x}", byte))
            .collect::<String>();
        let hex_matches = store.search_public_keys(&hexadecimal[8..24].to_ascii_uppercase());
        assert_eq!(hex_matches, vec!["alice".to_string()]);

        assert!(store.search_public_keys("short").is_empty());
        assert!(!serde_json::to_string(&base64_matches)
            .expect("serialize search results")
            .contains(&base64));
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

//! SQLCipher database lifecycle shared by the bridge's account and contact stores.
//!
//! The database key follows the desktop application's machine-UID derivation pattern, with a
//! separate domain string for this application. A machine UID is not a secret: this provides
//! deterministic machine binding, not protection against an attacker who can read the UID and
//! reproduce the derivation.

use std::{
    fs::{self, OpenOptions},
    path::{Path, PathBuf},
    sync::{Arc, Mutex, MutexGuard},
};

use rusqlite::Connection;

use crate::BridgeError;

pub(crate) type SharedConnection = Arc<Mutex<Connection>>;

pub(crate) const DATABASE_FILE_NAME: &str = "majik-signature.sqlite3";
pub(crate) const DATABASE_SCHEMA_VERSION: i64 = 1;

const SCHEMA: &str = "
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL UNIQUE,
    mjkey BLOB NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_accounts_fingerprint
ON accounts(fingerprint);

CREATE TABLE IF NOT EXISTS contacts (
    id TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL UNIQUE,
    json TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_contacts_fingerprint
ON contacts(fingerprint);

CREATE TABLE IF NOT EXISTS app_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

INSERT OR IGNORE INTO schema_migrations(version) VALUES (1);
";

/// Create or open the SQLCipher database. The key must be a 64-character hexadecimal string.
pub(crate) fn open_sqlcipher(path: &Path, key_hex: &str) -> Result<SharedConnection, BridgeError> {
    if key_hex.len() != 64 || !key_hex.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        return Err(database_error());
    }

    let parent = path.parent().ok_or_else(database_error)?;
    create_private_directory(parent)?;

    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.file_type().is_symlink() || !metadata.is_file() => {
            return Err(BridgeError::new(
                "database_storage_invalid",
                "The local database path must be a regular file, not a symbolic link or special file.",
            ));
        }
        Ok(_) => {}
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            let file = OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(path)
                .map_err(|_| database_error())?;
            set_owner_only_file_permissions(path)?;
            drop(file);
        }
        Err(_) => return Err(database_error()),
    }

    let connection = Connection::open(path).map_err(|_| database_error())?;

    // This must be the first database pragma/query. Do not access sqlite_master or create
    // schema objects until SQLCipher has received the key.
    connection
        .execute_batch(&format!("PRAGMA key = \"x'{key_hex}'\";"))
        .map_err(|_| database_error())?;

    // A wrong key or damaged encrypted database fails closed here.
    connection
        .query_row("SELECT count(*) FROM sqlite_master", [], |row| {
            row.get::<_, i64>(0)
        })
        .map_err(|_| {
            BridgeError::new(
                "database_unlock_failed",
                "The encrypted local database could not be opened with this machine's database key.",
            )
        })?;

    connection
        .execute_batch(
            "PRAGMA cipher_memory_security = ON;
             PRAGMA journal_mode = WAL;
             PRAGMA secure_delete = ON;
             PRAGMA foreign_keys = ON;",
        )
        .map_err(|_| database_error())?;

    connection
        .execute_batch(SCHEMA)
        .map_err(|_| database_error())?;

    let schema_version: i64 = connection
        .pragma_query_value(None, "user_version", |row| row.get(0))
        .map_err(|_| database_error())?;
    if schema_version > DATABASE_SCHEMA_VERSION {
        return Err(BridgeError::new(
            "database_schema_unsupported",
            "The local database was created by a newer Majik Signature version.",
        ));
    }
    if schema_version < DATABASE_SCHEMA_VERSION {
        connection
            .pragma_update(None, "user_version", DATABASE_SCHEMA_VERSION)
            .map_err(|_| database_error())?;
    }

    set_owner_only_file_permissions(path)?;
    Ok(Arc::new(Mutex::new(connection)))
}

pub(crate) fn lock_connection(
    connection: &SharedConnection,
) -> Result<MutexGuard<'_, Connection>, BridgeError> {
    connection.lock().map_err(|_| {
        BridgeError::new(
            "database_storage_failed",
            "The encrypted local database connection is unavailable.",
        )
    })
}

pub(crate) fn create_private_directory(path: &Path) -> Result<(), BridgeError> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.file_type().is_symlink() || !metadata.is_dir() => {
            return Err(BridgeError::new(
                "database_storage_invalid",
                "The local database directory must be a real directory.",
            ));
        }
        Ok(_) => {}
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            fs::create_dir_all(path).map_err(|_| database_error())?;
        }
        Err(_) => return Err(database_error()),
    }

    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o700))
            .map_err(|_| database_error())?;
    }

    Ok(())
}

pub(crate) fn set_owner_only_file_permissions(path: &Path) -> Result<(), BridgeError> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o600))
            .map_err(|_| database_error())?;
    }
    #[cfg(not(unix))]
    let _ = path;

    Ok(())
}

/// Returns the standard database path under the operating-system-specific application data
/// directory supplied by directories::ProjectDirs.
pub(crate) fn database_path(data_directory: &Path) -> PathBuf {
    data_directory.join(DATABASE_FILE_NAME)
}

fn database_error() -> BridgeError {
    BridgeError::new(
        "database_storage_failed",
        "The encrypted local database could not be created, opened, or updated safely.",
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn database_pages_are_encrypted_and_the_wrong_key_fails_closed() {
        let directory = tempfile::tempdir().expect("temporary database directory");
        let path = database_path(directory.path());
        let key = "1a".repeat(32);
        let connection = open_sqlcipher(&path, &key).expect("open encrypted database");
        {
            let guard = lock_connection(&connection).expect("lock database");
            guard
                .execute(
                    "INSERT INTO app_state (key, value) VALUES ('sentinel', 'not plaintext')",
                    [],
                )
                .expect("write sentinel");
            guard
                .execute_batch("PRAGMA wal_checkpoint(TRUNCATE);")
                .expect("checkpoint encrypted WAL");
        }
        drop(connection);

        let bytes = fs::read(&path).expect("read encrypted database bytes");
        assert!(!bytes.starts_with(b"SQLite format 3\0"));
        assert!(!bytes
            .windows(b"not plaintext".len())
            .any(|window| window == b"not plaintext"));

        assert!(
            open_sqlcipher(&path, &"2b".repeat(32)).is_err(),
            "a different machine key must not open the existing database"
        );
    }

    #[test]
    fn rejects_symlink_database_paths() {
        #[cfg(unix)]
        {
            use std::os::unix::fs::symlink;

            let directory = tempfile::tempdir().expect("temporary database directory");
            let target = directory.path().join("target.sqlite3");
            fs::write(&target, b"not a database").expect("create target");
            let link = directory.path().join(DATABASE_FILE_NAME);
            symlink(&target, &link).expect("create symlink");
            assert!(open_sqlcipher(&link, &"3c".repeat(32)).is_err());
        }
    }
}

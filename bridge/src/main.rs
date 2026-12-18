#![forbid(unsafe_code)]

mod contacts;
mod database;
mod document;
mod protocol;
mod store;

use std::io::{self, BufRead, BufReader, BufWriter, Write};

use protocol::{dispatch, zeroize_json_value, Request, Response, PROTOCOL_VERSION};
use store::AccountStore;
use zeroize::{Zeroize, Zeroizing};

const MAX_REQUEST_BYTES: usize = 44 * 1024 * 1024;

fn main() {
    if let Err(error) = run() {
        // Error messages are deliberately generic and never include request data.
        eprintln!("Majik Signature bridge could not start: {error}");
        std::process::exit(1);
    }
}

fn run() -> Result<(), BridgeError> {
    let mut accounts = AccountStore::load_default()?;
    let stdin = io::stdin();
    let mut input = BufReader::new(stdin.lock());
    let stdout = io::stdout();
    let mut output = BufWriter::new(stdout.lock());

    while let Some(mut line) = read_bounded_line(&mut input)? {
        if line.iter().all(|byte| byte.is_ascii_whitespace()) {
            continue;
        }

        let parsed = serde_json::from_slice::<Request>(&line);
        // Requests may contain recovery phrases, passphrases, or encoded backups.
        line.zeroize();

        let (mut response, should_shutdown) = match parsed {
            Ok(request) if request.protocol_version != PROTOCOL_VERSION => (
                Response::failure(
                    request.request_id,
                    "unsupported_protocol",
                    "The requested bridge protocol version is not supported.",
                ),
                false,
            ),
            Ok(request) => {
                let request_id = request.request_id.clone();
                let (result, shutdown) = dispatch(request.operation, &mut accounts);
                let response = match result {
                    Ok(value) => Response::success(request_id, value),
                    Err(error) => Response::failure(request_id, error.code, &error.message),
                };
                (response, shutdown)
            }
            Err(_) => (
                Response::failure(
                    None,
                    "invalid_request",
                    "The request is not valid bridge-protocol JSON.",
                ),
                false,
            ),
        };

        // A mnemonic-generation response is intentionally sensitive. Encode it
        // once, clear its JSON value, write the response, then zeroize the buffer.
        let mut encoded = Zeroizing::new(serde_json::to_vec(&response).map_err(|_| {
            BridgeError::new(
                "response_failed",
                "The bridge could not encode its response.",
            )
        })?);
        if let Some(result) = response.result.as_mut() {
            zeroize_json_value(result);
        }
        encoded.push(b'\n');
        output
            .write_all(encoded.as_slice())
            .and_then(|_| output.flush())
            .map_err(|_| {
                BridgeError::new("output_failed", "The bridge could not write its response.")
            })?;
        encoded.zeroize();

        if should_shutdown {
            break;
        }
    }

    accounts.lock_all();
    output
        .flush()
        .map_err(|_| BridgeError::new("output_failed", "The bridge could not flush stdout."))?;
    Ok(())
}

/// Reads one newline-delimited request without allowing an unbounded allocation.
fn read_bounded_line<R: BufRead>(
    reader: &mut R,
) -> Result<Option<Zeroizing<Vec<u8>>>, BridgeError> {
    let mut line = Zeroizing::new(Vec::new());

    loop {
        let (take, has_newline) = {
            let available = reader.fill_buf().map_err(|_| {
                BridgeError::new("input_failed", "The bridge could not read a request.")
            })?;
            if available.is_empty() {
                return Ok((!line.is_empty()).then_some(line));
            }

            let take = available
                .iter()
                .position(|byte| *byte == b'\n')
                .map_or(available.len(), |position| position + 1);
            if line.len().saturating_add(take) > MAX_REQUEST_BYTES {
                return Err(BridgeError::new(
                    "request_too_large",
                    "The request exceeds the 44 MiB bridge input limit.",
                ));
            }

            // Append directly into the zeroizing request buffer: do not create a
            // second ordinary Vec containing the plaintext request.
            line.extend_from_slice(&available[..take]);
            (take, available.get(take - 1) == Some(&b'\n'))
        };

        reader.consume(take);
        if has_newline {
            return Ok(Some(line));
        }
    }
}
#[derive(Debug)]
pub(crate) struct BridgeError {
    pub(crate) code: &'static str,
    pub(crate) message: String,
}

impl BridgeError {
    pub(crate) fn new(code: &'static str, message: impl Into<String>) -> Self {
        Self {
            code,
            message: message.into(),
        }
    }

    pub(crate) fn sdk() -> Self {
        Self::new(
            "key_operation_failed",
            "The Majik Key operation could not be completed. Check the input and try again.",
        )
    }
}

impl std::fmt::Display for BridgeError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(formatter, "{}: {}", self.code, self.message)
    }
}

impl std::error::Error for BridgeError {}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bounded_reader_accepts_multiple_jsonl_records() {
        let input = b"{\"protocol_version\":1,\"op\":\"capabilities\"}\n{}\n";
        let mut reader = BufReader::new(&input[..]);

        let first = read_bounded_line(&mut reader)
            .expect("read first")
            .expect("first record");
        assert!(std::str::from_utf8(&first)
            .unwrap()
            .contains("capabilities"));

        let second = read_bounded_line(&mut reader)
            .expect("read second")
            .expect("second record");
        assert_eq!(second.as_slice(), b"{}\n");

        assert!(read_bounded_line(&mut reader).expect("read eof").is_none());
    }

    #[test]
    fn bounded_reader_accepts_a_final_record_without_newline() {
        let input = b"{\"protocol_version\":1,\"op\":\"capabilities\"}";
        let mut reader = BufReader::new(&input[..]);
        let record = read_bounded_line(&mut reader)
            .expect("read record")
            .expect("record");
        assert!(std::str::from_utf8(&record)
            .unwrap()
            .contains("capabilities"));
    }

    #[test]
    fn bounded_reader_rejects_oversized_records() {
        let input = vec![b'x'; MAX_REQUEST_BYTES + 1];
        let mut reader = BufReader::new(&input[..]);
        let error = read_bounded_line(&mut reader).expect_err("must reject oversized input");
        assert_eq!(error.code, "request_too_large");
    }
}

# Rust bridge

This directory is reserved for the local Rust bridge that will call the existing `majik-signature` and `majik-key` crates.

The bridge contract and secret-handling model must be reviewed before implementation. It must not expose passphrases through process arguments, environment variables, logs, or persistent temporary files.

The existing `mjksig` CLI will be evaluated first. Do not create a second crypto implementation or duplicate the SDK's signing and verification logic here.

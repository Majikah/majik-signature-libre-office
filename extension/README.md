# LibreOffice Extension Source

This directory contains the runnable UNO extension source.

## Contents

- Addons.xcu — Majik Signature menu registration.
- ProtocolHandler.xcu — custom command URL registration.
- META-INF/manifest.xml — configuration, Python component, and executable registrations.
- description.xml and description/desc_en.txt — extension metadata and user-facing description.
- python/majik_signature/ — UNO protocol handler, native panels, document adapter, local bridge client, and UI helpers.

The universal package builder places these files at the OXT archive root, includes the repository-level Apache-2.0 LICENSE, and adds the native bridge binaries under bridge/bin/<target>/.

## Build and validation

Run the native build script on the corresponding host:

- Windows x64: Building on Windows.
- Linux x64: Building on Linux.
- macOS Apple Silicon: Building on macOS (future target).

Then combine the platform binaries into one OXT using the final OXT builder.

The package declares only platforms for which it contains native binaries. The runtime client selects the matching bridge based on the current operating system and architecture.

The release workflow runs only on v* tags. It creates one universal Windows/Linux OXT and does not run on normal PRs or main-branch pushes. macOS is a future target; Writer and Calc have recorded installed sign/verify confirmation, while Impress and Draw still require their own interactive validation.

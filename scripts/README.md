# Build and validation scripts

This directory will contain reproducible scripts for:

- Building the Rust bridge for declared targets.
- Assembling the `.oxt` package.
- Validating `description.xml`, `META-INF/manifest.xml`, and archive contents.
- Installing/testing/removing the package in clean LibreOffice profiles.
- Generating checksums and release metadata.

Scripts must fail closed on missing build inputs and must never package local secrets, user documents, caches, or untracked binaries.

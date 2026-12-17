# Official LibreOffice Extensions Catalog — Publication Readiness

## Publication goal

The target is to publish a downloadable Majik Signature extension in the official [LibreOffice Extensions catalog](https://extensions.libreoffice.org/).

This is a third-party catalog listing. It does not mean the extension is part of LibreOffice core, bundled with LibreOffice, certified by The Document Foundation, or endorsed by LibreOffice.

## Installable artifact

The expected LibreOffice extension artifact is an **`.oxt` package**. It is ZIP-based and is installed through LibreOffice's Extension Manager or the `unopkg` command.

The package prototype must validate at least:

- `description.xml` with a stable extension identifier, display name, version, publisher, and supported platform/dependency metadata where required.
- `META-INF/manifest.xml` with correct entries for extension resources and registered components.
- UNO configuration such as `Addons.xcu` for menu/toolbar integration, as applicable.
- Python UNO component entry points and the resources they reference.
- License text and third-party notices.
- Bundled helper binaries or a documented platform-specific distribution arrangement.
- No private keys, secrets, development paths, untracked dependencies, or real documents.

Use the Extension Manager and `unopkg` to test installation, update, disable/enable, and removal on clean LibreOffice profiles.

## Catalog policy verification

The Document Foundation's published guide, [Publishing Extensions for LibreOffice](https://wiki.documentfoundation.org/images/1/14/Publishing_extensions.pdf), describes a submission workflow and catalog metadata. **That guide dates from 2011 and is based on LibreOffice 3.4. Treat its exact UI labels and workflow as historical guidance; verify the current live Extension Center process before submitting.**

The guide states that the catalog is intended for free-software extensions and describes extensions as free of charge. It also lists an OSI-approved license category. This project currently uses Apache-2.0 to align with the existing Majik Signature SDK repositories, but the selected release license and every bundled dependency's license must be checked against the current catalog rules before publication. Do not claim that catalog acceptance is guaranteed.

## Project-level submission information

Prepare the following information before creating the catalog project. The exact current fields may differ.

| Information | Planned value / action |
| --- | --- |
| Title | Majik Signature for LibreOffice |
| Initial release scope | Windows x86-64 OXT; Writer and Calc only as installed sign/verify-confirmed modules |
| Project summary | Short plain-language description of signing and verifying office documents with Majik Signature |
| Full description | Features, supported modules/formats, detached-signature behavior, security model, limitations, and installation instructions |
| Contact | Maintained Majikah contact address or project website |
| Homepage | https://majikah.solutions/products/majik-signature |
| Documentation | This repository's README and docs |
| Source repository | https://github.com/Majikah/majik-signature-libre-office |
| Issue tracker | https://github.com/Majikah/majik-signature-libre-office/issues |
| Logo | Prepare a project/organization logo within the catalog's current image requirements |
| Screenshot | Prepare real screenshots of the released extension, not mockups |

## Current implementation and validation note

The extension code recognizes Writer, Calc, Impress, and Draw and signs/verifies exact saved file bytes using detached `.mjksig` evidence. The project owner has confirmed installed signing and verification for Writer and Calc. Adapter-level tests cover the other module services, but Impress and Draw are not yet confirmed in an installed interactive environment. Do not list a module, file format, OS, or LibreOffice version in catalog metadata until it has release-specific test evidence.

The current GitHub Actions workflows run Python/UNO shell checks and Rust bridge checks on Windows and Ubuntu. A Windows x86-64 OXT workflow is being prepared for manual/tag builds; it uploads an Actions artifact rather than publishing a GitHub Release. It does not produce Linux or macOS packages or run installed-LibreOffice integration tests.

## Release-level information

Prepare and verify:

- Semantic version.
- Release summary focused on user benefit.
- Full release notes and changelog.
- License selection.
- Compatibility declaration based on the release test matrix.
- Platform selection and corresponding `.oxt` download(s).
- Repository branch/tag for the release.
- Downloadable file(s) or supported externally hosted download link(s).
- Checksums and release provenance.

The historical guide lists version, release summary, license, and compatibility as required release fields. It also describes language-neutral metadata for project/release visibility across browser languages. Re-check the live catalog behavior and metadata requirements.

## Pre-submission checklist

- [ ] Extension package installs on clean LibreOffice profiles. A successful project-owner installation and Writer/Calc sign/verify smoke test has been reported; exact environment and artifact evidence still need to be recorded. The first planned artifact is Windows x86-64 only.
- [ ] Package metadata and manifest validate.
- [ ] All declared modules, representative formats, OS targets, and LibreOffice versions have test evidence. Writer and Calc currently have owner-confirmed installed sign/verify validation; Impress and Draw do not yet have interactive confirmation.
- [ ] Apache-2.0 and dependency licenses have been reviewed for catalog suitability.
- [ ] The extension is available free of charge in accordance with current catalog requirements.
- [ ] Website, source, documentation, support, and issue-tracker links are public and correct.
- [ ] Screenshots show the actual release build.
- [ ] Release files, checksums, and compatibility descriptions match.
- [ ] Privacy and security notes explain local processing and key handling.
- [ ] Submission does not imply LibreOffice endorsement or built-in status.

## References

- [LibreOffice Extensions catalog](https://extensions.libreoffice.org/)
- [Extension Manager help](https://help.libreoffice.org/latest/en-US/text/shared/01/packagemanager.html)
- [Publishing Extensions for LibreOffice (historical guide, 2011)](https://wiki.documentfoundation.org/images/1/14/Publishing_extensions.pdf)
- [Extension package file format](https://wiki.openoffice.org/wiki/Documentation/DevGuide/Extensions/File_Format)


## Initial Windows-only release decision

The first release can be distributed as one Windows x86-64 OXT. The OXT file format is LibreOffice's extension container, but this project bundles a native Rust bridge executable and its current packager places one platform-matched executable in each OXT. Do not claim Linux or macOS support from the Windows package. Build those packages separately only when their native bridges and installed validation are ready.

The current development and upstream repository locations have private visibility. A public source repository or public mirror must be available before using repository links in a public catalog submission. See [Release Readiness](./RELEASE_READINESS.md) for the current release blockers.

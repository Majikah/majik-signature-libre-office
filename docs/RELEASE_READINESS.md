# Release Readiness — 1.0.0

**Status:** Release preparation in progress. No public GitHub Release or published OXT has been created.

This document is the release gate for the initial Windows x86-64 distribution. It distinguishes code and CI evidence from manual installation/use validation.

## Proposed first-release scope

| Item | Initial scope |
| --- | --- |
| Extension version | 1.0.0 |
| Package format | LibreOffice OXT |
| Operating system | Windows 64-bit |
| Rust target | x86_64-pc-windows-msvc |
| LibreOffice modules with installed sign/verify confirmation | Writer and Calc |
| Other adapter modules | Impress and Draw are implemented but not release-validated |
| Cryptographic profile | Ed25519 with ML-DSA-87 |
| License | Apache-2.0 for this project; bundled dependency license review remains required |

The OXT is a portable extension container, but this project bundles a native Rust executable. The packaged bridge must match the user's operating system and architecture. The current packager puts one target-specific bridge in each OXT, so the first release should publish only the Windows x86-64 package. Do not describe that package as Linux or macOS compatible.

## Automated CI evidence

Latest reviewed main commit: 7af5a633c8c9dc59fbfb04c56f5387708dba31bd.

The latest reviewed run set completed successfully:

- [Rust bridge CI](https://github.com/Majikah-Dev-Test/majik-signature-libre-office/actions/runs/50031754644) — Rust formatting, tests, Clippy, and release builds on Ubuntu and Windows.
- [Python/UNO shell checks](https://github.com/Majikah-Dev-Test/majik-signature-libre-office/actions/runs/50031754569) — Python compilation, Python unit tests, and extension XML validation on Ubuntu and Windows.

These workflows do not prove that an OXT installs and works in an interactive desktop session. The existing installed-LibreOffice integration scripts are not run by the active main-branch workflows.

The release-preparation change adds a Windows OXT workflow that can be run manually or from a v* tag. It produces a GitHub Actions artifact containing the Windows OXT and SHA-256 sidecar. It does not create or publish a GitHub Release.

## Release blockers

### 1. Build and inspect the actual Windows OXT

- [ ] Merge the release-preparation changes.
- [ ] Run **Build Windows OXT** on the release commit or intended tag.
- [ ] Download the Actions artifact and confirm it contains exactly one Windows x86-64 .oxt and its .sha256 sidecar.
- [ ] Preserve the workflow run URL, commit SHA, package size, and SHA-256 with the release records.
- [ ] Inspect the OXT archive for its bridge executable, executable manifest registration, extension icon, English description, Apache-2.0 LICENSE, and absence of test fixtures, caches, secrets, or user data.

### 2. Install and test the release artifact

- [ ] Install the exact candidate OXT into a clean LibreOffice user profile on Windows x86-64.
- [ ] Record LibreOffice version/build, Windows edition/build, architecture, extension version, commit SHA, and OXT SHA-256.
- [ ] Verify installation, menu ordering, Home panel, About/version display, and Extension Manager metadata.
- [ ] Exercise Majik Key create/import, account selection, unlock/lock, export, rename, and removal using disposable test accounts.
- [ ] Exercise Majik Contact JSON and PNG imports using synthetic contacts.
- [ ] Test Writer and Calc signing, verification, expected signers, sequential append, issuer sealing, alternate-sidecar verification, and tamper rejection.
- [ ] Test update, disable/enable, and uninstall in a disposable LibreOffice profile.
- [ ] Capture genuine screenshots from the exact candidate build.
- [ ] Do not claim Impress or Draw support as release-validated until they receive their own installed tests.

### 3. Confirm compatibility metadata

- [ ] Verify the actual minimum supported LibreOffice version against the APIs used and successful clean-profile installations.
- [ ] Review extension/description.xml: it currently declares OpenOffice.org-minimal-version as 2.4. Do not assume this old descriptor value accurately describes the tested LibreOffice support range.
- [ ] Publish only the confirmed Windows x86-64 platform and Writer/Calc validation scope for the first release.
- [ ] Keep Linux and macOS out of the first release download/compatibility claims until matching binaries and installed tests exist.

### 4. Complete licensing and redistribution review

- [ ] Generate a complete license inventory for every direct and transitive Cargo dependency in bridge/Cargo.lock.
- [ ] Review dependency licenses and any required copyright/NOTICE text for redistribution in the OXT and release source.
- [ ] Add third-party notices to the package/release where required; do not infer licenses from crate names.
- [ ] Confirm Apache-2.0 compatibility with the current LibreOffice Extensions catalog requirements.
- [ ] Keep the project's Apache-2.0 LICENSE in the OXT package (the release-preparation packager change adds and validates this file).

### 5. Prepare public distribution

- [ ] Decide the canonical public source repository and make sure it is accessible to users and catalog reviewers.
- [ ] The current Majikah-Dev-Test/majik-signature-libre-office repository and the Majikah/majik-signature-libre-office repository both currently have private visibility. Do not submit either as a public source/issues link until a public repository or public mirror is available.
- [ ] Confirm the project website, documentation, support contact, and issue tracker are public and maintained.
- [ ] Confirm the live LibreOffice Extensions submission process, current metadata fields, category/tag options, screenshot requirements, licensing policy, and review requirements immediately before submission.
- [ ] Publish the GitHub Release with the exact OXT and SHA-256 file only after the candidate has passed the release gates.
- [ ] Submit the matching Windows x86-64 OXT and compatible description to the official catalog only after the public source and compatibility information are ready.

## Final release sequence

1. Merge the release-preparation PR.
2. Run the Windows OXT workflow against the final release commit or tag.
3. Install and validate that exact OXT on a clean Windows/LibreOffice profile.
4. Complete compatibility metadata and dependency license review.
5. Make source, documentation, and support links publicly accessible.
6. Create the version tag and GitHub Release; attach the tested OXT and checksum.
7. Submit the same artifact and truthful compatibility description to the official catalog.

## Do not claim

- Linux or macOS availability from the Windows OXT.
- Interactive Impress or Draw validation without test evidence.
- TSA/RFC 3161 trusted timestamps.
- Legal notarization or a legal-validity determination.
- Real-world identity proof from TOFU alone.
- Independent security audit or production certification.

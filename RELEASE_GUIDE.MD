# Majik Signature for LibreOffice — Release Guide

This is the operator runbook for building the native bridge binaries, packaging one universal OXT, signing the complete release bundle, performing a dry run, and publishing a versioned GitHub Release.

The first automated release target is **one OXT containing Windows x64 and Linux x64 bridges**. macOS Apple Silicon is recognized by the packager and can be included later when its native bridge is available and tested.

## 1. Release layout at a glance

The final local release folder is derived from the version in extension/description.xml:

~~~text
release-staging/
└── 1.0.0/
    ├── majik-signature-libreoffice-1.0.0-universal.oxt
    ├── majik-signature-libreoffice-1.0.0-universal.oxt.sha256
    ├── CHANGELOG.md
    ├── SBOM.spdx.json
    ├── SBOM_REPORT.md
    ├── release-manifest.json
    ├── SHA256SUMS.txt
    └── MAJIK-SIGNATURE.mjksmap
~~~

The OXT itself contains the shared LibreOffice/Python extension, the project LICENSE, the same CHANGELOG.md, and the native bridge executable for each declared platform. The .mjksmap signs the release assets alongside the OXT, including the changelog, SBOM, manifest, and checksum list.

release-staging/ and _key/ are Git-ignored. The release files and local signing key are not committed.

## 2. Prerequisites

Install these tools before building:

| Tool | Requirement |
|---|---|
| Git | Current version, with access to the release source repository |
| Rust | Stable toolchain via rustup |
| Python | 3.11 or newer |
| PowerShell | PowerShell 7 (pwsh) |
| Node.js | 22 or newer |
| npm | Bundled with the supported Node.js version |
| Windows compiler | Visual Studio 2022 C++ Build Tools and Windows SDK on Windows |
| Linux compiler | C toolchain; Debian/Ubuntu users should install build-essential |
| macOS compiler | Xcode Command Line Tools for the future Apple Silicon build |

Install the repository's Node dependencies once in the checkout used for packaging:

~~~bash
npm ci
~~~

The PowerShell build scripts are invoked through npm. Keep package-lock.json committed and use npm ci for repeatable installs.

## 3. Prepare the version and changelog

Before building a release, update both:

1. extension/description.xml — set the version value to the intended semantic version.
2. Root CHANGELOG.md — add a matching second-level heading, such as: ## 1.0.0.

The final packager requires a non-empty CHANGELOG.md and a heading matching the version in the OXT descriptor. A mismatch stops packaging.

The changelog is:
- copied into the OXT root and registered in META-INF/manifest.xml;
- copied into release-staging/<version>/CHANGELOG.md;
- hashed into release-manifest.json and SHA256SUMS.txt;
- included as an item in the signed .mjksmap;
- uploaded as a GitHub Release asset.

Do not delete or omit the changelog from a release.

## 4. Prepare the local Majik release signing key

### 4.1 Put the safe key JSON in the ignored folder

Create the following folder and copy your **safe, encrypted Majik Key JSON export** into it:

~~~text
_key/
└── __SIGNING_KEY.json
~~~

The default key path is:

~~~text
_key/__SIGNING_KEY.json
~~~

This follows the local-key convention used by the Majik Signature Desktop release repository. The _key/ folder is ignored by Git. You can check with:

~~~bash
git check-ignore -v _key/__SIGNING_KEY.json
~~~

The release tooling rejects a missing file, a directory, or a symbolic link. It reads the JSON when it signs the release and calls MajikKey.fromJSON(...), then unlocks the key using the passphrase.

**Use the normal safe/encrypted Majik Key JSON representation. Do not use a dangerous/plaintext private-key export.** A safe JSON file is still sensitive: keep it private, use restrictive filesystem permissions, and do not upload it to GitHub or include it in bin/, release-staging/, or the OXT.

### 4.2 Configure the local path and passphrase

Create a local .env file in the repository root. .env is Git-ignored:

~~~dotenv
MAJIK_RELEASE_KEY_PATH=_key/__SIGNING_KEY.json
MAJIK_RELEASE_KEY_PASSPHRASE=put-your-key-passphrase-here
~~~

The passphrase line is a placeholder. Replace it locally and never commit the file.

You can use a different key path by changing MAJIK_RELEASE_KEY_PATH. The signing script also accepts the CI-only MAJIK_RELEASE_KEY_JSON_BASE64 variable; when that is set, it takes precedence over the local path.

### 4.3 GitHub-hosted Actions signing

A GitHub-hosted runner cannot read your local Git-ignored _key/ file. For automated hosted releases, create a protected GitHub Environment named release-signing and add:

- MAJIK_RELEASE_KEY_JSON_BASE64 — base64-encoded safe/encrypted Majik Key JSON.
- MAJIK_RELEASE_KEY_PASSPHRASE — the passphrase for that key.

Only the publishing job receives the environment secrets. Do not put the key JSON or passphrase in a committed file, repository variable, workflow YAML, or Actions artifact.

A self-hosted runner could instead use a locally provisioned key file and MAJIK_RELEASE_KEY_PATH, but it must be secured and managed as a trusted signing machine.

## 5. Build the Windows x64 bridge

Run this on a native 64-bit Windows machine. Ensure the MSVC C++ toolchain and Windows SDK are available. Open Developer PowerShell for Visual Studio if necessary.

From the repository root:

~~~powershell
npm ci
npm run build:windows
~~~

Or run the PowerShell script directly:

~~~powershell
pwsh -NoProfile -File scripts/build-windows.ps1
~~~

The script runs the locked Rust formatting/tests/Clippy/release build, Python compilation and unit tests, and extension XML validation. It writes:

~~~text
bin/windows-x86_64/majik-signature-office-bridge.exe
~~~

The bin/ folder is Git-ignored. Copy the complete windows-x86_64 folder to the release checkout if the final OXT is assembled on another machine.

## 6. Build the Linux x64 bridge

Run this on a native x86-64 Linux machine with PowerShell 7, Rust stable, Python 3.11+, and the Linux C toolchain.

~~~bash
npm ci
npm run build:linux
~~~

Or:

~~~bash
pwsh -NoProfile -File scripts/build-linux.ps1
~~~

The script runs the same locked Rust/Python/XML checks and builds x86_64-unknown-linux-gnu. It writes:

~~~text
bin/linux-x86_64/majik-signature-office-bridge
~~~

Copy the complete linux-x86_64 folder into the release checkout's bin/ folder. Preserve the directory name and executable filename.

### Future macOS build

On a native Apple Silicon Mac, run npm run build:macos. It stages bin/macos-aarch64/majik-signature-office-bridge. The final packager includes it automatically when present. Do not advertise macOS support until that binary and the exact universal OXT have been installed and interactively tested on macOS.

## 7. Assemble one universal OXT

In the release checkout, confirm that both required bridge files exist:

~~~text
bin/
├── windows-x86_64/
│   └── majik-signature-office-bridge.exe
└── linux-x86_64/
    └── majik-signature-office-bridge
~~~

Run:

~~~powershell
npm run build:final-oxt
~~~

Or:

~~~powershell
pwsh -NoProfile -File scripts/build-final-oxt.ps1 -BinDirectory bin -OutputDirectory release-staging
~~~

The packager reads the extension version from extension/description.xml and creates:

~~~text
release-staging/<version>/
~~~

It checks the native file formats and architectures, inserts the binaries under bridge/bin/<target>/, updates the extension manifest and platform declarations, embeds CHANGELOG.md, adds the Apache-2.0 LICENSE, normalizes Unix executable permissions in the OXT archive, validates the ZIP, and writes the OXT SHA-256 sidecar.

The command is designed to fail if Windows or Linux binaries are absent, a target directory is incomplete, the changelog is missing or out of date, or a binary's format does not match its target.

## 8. Generate the SBOM and release report

Run this from the repository root:

~~~bash
npm run release:sbom -- --targets x86_64-pc-windows-msvc x86_64-unknown-linux-gnu --output-directory release-staging
~~~

The generator reads the extension version and writes SBOM.spdx.json and SBOM_REPORT.md into the same versioned staging folder.

Review the human-readable report. NOASSERTION license entries still require human dependency-license review; an SBOM is an inventory, not a legal redistribution approval.

## 9. Run a local signed dry run

Confirm .env and _key/__SIGNING_KEY.json are present. Then run:

~~~bash
npm run release:dry-run
~~~

This performs the release-finalization checks and creates/signs the release metadata in release-staging/<version>/. It does **not** create a Git tag, push commits, create a GitHub Release, or publish to the LibreOffice Extensions catalog.

Expected signed staging assets include:

- universal .oxt;
- OXT .sha256 sidecar;
- CHANGELOG.md;
- SPDX SBOM and Markdown SBOM report;
- release-manifest.json;
- SHA256SUMS.txt;
- MAJIK-SIGNATURE.mjksmap.

Inspect the OXT contents and compare hashes. On Windows:

~~~powershell
Get-FileHash .\release-staging\<version>\*.oxt -Algorithm SHA256
Get-Content .\release-staging\<version>\SHA256SUMS.txt
~~~

On Linux:

~~~bash
sha256sum release-staging/<version>/*.oxt
cat release-staging/<version>/SHA256SUMS.txt
~~~

Confirm the CHANGELOG.md inside the OXT matches the staged changelog. Verify that release-manifest.json and SHA256SUMS.txt list the expected files and that the .mjksmap exists.

The finalizer locks the Majik Key in a finally block after signing, including on signing errors.

## 10. Run a hosted GitHub Actions dry run

The workflow supports workflow_dispatch with a publish_release checkbox.

1. Open the repository's Actions tab.
2. Select Release Universal OXT.
3. Choose Run workflow.
4. Select the branch or candidate tag containing the release changes.
5. Leave Publish a GitHub Release unchecked.
6. Run the workflow.

This builds the Windows and Linux bridges on native GitHub runners, assembles the OXT, generates the SBOM, signs the staging assets using the protected release-signing environment, and uploads a versioned Actions artifact. It does not create a public GitHub Release.

The hosted dry run still requires the protected GitHub Environment signing secrets described in Section 4.3. Your local ignored _key/ file is not sent to GitHub Actions.

Download and inspect the Actions artifact before publishing.

## 11. Publish the real release

Only proceed after the local and/or hosted dry run succeeds and the final universal OXT has been installed and tested on clean Windows x64 and Linux x64 LibreOffice profiles.

1. Merge the reviewed release changes to main.
2. Confirm the extension descriptor version and CHANGELOG.md heading match.
3. Confirm the protected release-signing GitHub Environment secrets are configured.
4. Update your local main branch to the exact commit intended for release.
5. Create and push the matching annotated version tag:

~~~bash
git checkout main
git pull --ff-only
git status --short
git tag -a v1.0.0 -m "Majik Signature for LibreOffice v1.0.0"
git push origin v1.0.0
~~~

Replace 1.0.0 with the version actually declared in extension/description.xml.

Pushing a v* tag starts the release workflow. It builds both native bridges, assembles the one universal OXT under release-staging/<version>/, generates and signs the release bundle, and publishes a GitHub Release with all files in that folder.

The workflow_dispatch Publish a GitHub Release option is also available when you explicitly need to publish from a matching version tag. A publish request from a non-tag branch is rejected by the finalizer.

## 12. Verify the published release

After the tag workflow succeeds:

- Open the repository's GitHub Releases page.
- Confirm the version tag and source commit.
- Confirm there is one universal OXT, not separate Windows and Linux OXT packages.
- Confirm CHANGELOG.md, the OXT checksum sidecar, SBOM, SBOM report, release manifest, SHA256 sums, and .mjksmap are attached.
- Download the universal OXT and install it on Windows x64 and Linux x64.
- Verify the SHA-256 against the published sidecar.
- Exercise Extension Manager install/update/disable/enable/uninstall and the Writer/Calc sign, seal, verify, and tamper-rejection flows.

A successful packaging or signing workflow is not proof of installed LibreOffice compatibility. Record the operating system build, LibreOffice version/build, architecture, extension version, source commit, and OXT hash for each tested platform.

## 13. What the release process does not do

- It does not upload the private signing key to GitHub artifacts.
- It does not publish your local _key/ directory.
- It does not create separate Windows and Linux OXT files.
- It does not include macOS unless its valid arm64 bridge is staged.
- It does not certify legal notarization or trusted TSA/RFC 3161 timestamps.
- It does not replace the required clean-profile interactive testing.
- It does not automatically submit the extension to the LibreOffice Extensions catalog. Catalog submission remains a separate, manually reviewed step after the public source, screenshots, compatibility evidence, and dependency-license review are ready.

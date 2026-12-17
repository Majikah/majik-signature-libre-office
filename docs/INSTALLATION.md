# Installation Guide

This guide explains how to install, update, remove, and check Majik Signature for LibreOffice.

## 1. Before you install

You need:

- A desktop installation of LibreOffice.
- A Majik Signature for LibreOffice package with the .oxt extension.
- An OXT package whose platform declarations include your operating system and processor architecture.

The first universal release is designed to contain both Windows x64 and Linux x64 native Rust bridges in one OXT file. LibreOffice installs that same OXT on either declared platform. At runtime, the extension detects the host OS/architecture and launches the matching bundled bridge. You do not need separate Windows and Linux OXT downloads.

macOS Apple Silicon is a future optional target. Do not rely on Mac support unless its native bridge and platform declaration are included in the release.

The release-specific compatibility information is authoritative. An OXT must not declare a platform unless the matching native bridge is present and validated.

## 2. Obtain the OXT package

Use the OXT supplied by the project maintainer or the relevant project release distribution. The source repository is:

[Majik Signature for LibreOffice](https://github.com/Majikah-Dev-Test/majik-signature-libre-office)

A source checkout is not itself an installable extension. The package must first be built with the matching native bridge and validated by the package builder.

If you are building from source, see [Build the Final Universal OXT](./BUILDING_FINAL_OXT.md) and the platform-specific Windows, Linux, and macOS bridge guides.

## 3. Install through LibreOffice Extension Manager

1. Save the OXT file somewhere you can locate, such as your Downloads folder.
2. Close open documents and save any work in LibreOffice.
3. Open LibreOffice.
4. Open **Tools → Extensions**. Depending on your LibreOffice version and menu layout, the entry may be shown as **Extensions → Manage Extensions**.
5. In Extension Manager, choose **Add**.
6. Browse to the downloaded .oxt file and select it.
7. Review the installation prompt. Choose the current-user installation unless you specifically need a system-wide installation and have the required administrator permissions.
8. Accept the prompts and wait for installation to finish.
9. Restart LibreOffice if requested. For a clean first installation, close all LibreOffice windows and reopen the application.

Extension Manager may request confirmation before installing an extension. Install only a package obtained from a source you trust.

## 4. Confirm the extension is installed

Open a supported local document, preferably a Writer or Calc file, and check for:

**File → Digital Signatures → Majik Signature**

The submenu should contain:

- Sign
- Verify
- Seal
- Open Majik Signature
- Manage Keys
- About

The separate **Majik Signature** menu may also be available in the modules where its menu registration is enabled.

Choose **About** to confirm the installed extension identity and version. Choose **Open Majik Signature** or **Manage Keys** to open the extension's local interface.

## 5. First launch

On first launch, LibreOffice may briefly initialize the local Rust bridge. When the Home panel is available:

1. Open **Manage Keys**.
2. Create a Majik Key or import a supported existing key/recovery file.
3. Review the account label and fingerprint.
4. Select the account you intend to use for signing.
5. Keep your recovery phrase and passphrase in a secure location separate from the computer.

A key can be selected while locked. The extension will request its existing passphrase when an operation needs access to the private signing keys.

For the complete key setup and signing workflow, see the [How to Use Guide](./USER_GUIDE.md).

## 6. Update the extension

1. Obtain the new universal OXT whose platform declarations include your operating system and architecture.
2. Close all LibreOffice windows.
3. Open Extension Manager.
4. Select the installed Majik Signature extension.
5. Use **Check for Updates** when a trusted update source is configured, or remove the previous version and add the new OXT supplied by the project.
6. Restart LibreOffice.
7. Open **About** and confirm the installed version.

Updating the OXT should not require deleting the operating-system-specific application-data directory. The local Majik Signature SQLCipher database in that directory contains both account and contact records. Before major updates or moving to another computer, use **Manage Keys → Export Data** to create a portable backup and store it separately. MJKKEY entries remain protected by their account passphrases; the ZIP itself is not password-encrypted.

## 7. Remove the extension

1. Close all LibreOffice windows and save your work.
2. Open Extension Manager.
3. Select Majik Signature for LibreOffice.
4. Choose **Remove**.
5. Confirm the removal and restart LibreOffice if requested.

Removing the OXT removes the LibreOffice integration but does not automatically delete the SQLCipher database in the user-local application-data directory. It is not a secure-erasure procedure. The database key is derived from the machine identifier, so export your keys and contacts before moving to another machine or reinstalling an operating system; do not rely on copying the database file alone. Use **Manage Keys → Export Data** and retain your recovery phrases separately.

## 8. Build the universal OXT from source

Build each native bridge on its matching host:

- Windows x64: run `npm run build:windows` to create `bin/windows-x86_64/majik-signature-office-bridge.exe`.
- Linux x64: run `npm run build:linux` to create `bin/linux-x86_64/majik-signature-office-bridge`.
- Apple Silicon macOS: `npm run build:macos` prepares the future Mac bridge. It is optional for the first Windows/Linux package.

Copy the Windows and Linux target folders into one checkout's `bin/` directory, preserving their names. Then run:

    npm install
    npm run build:final-oxt

The final packager can run on Windows, Linux, or macOS. It detects the host to select Python and detects the actual bridge binaries under `bin/` to determine which platforms to include. Windows x64 and Linux x64 are required; Mac arm64 is included automatically when its bridge is present.

The result is one `release-staging/<version>/majik-signature-libreoffice-<version>-universal.oxt`, its SHA-256 sidecar, and the staged CHANGELOG.md. The changelog is also embedded inside the OXT. See [Build the Final Universal OXT](./BUILDING_FINAL_OXT.md) and [OXT Packaging](./OXT_PACKAGING.md).

A successful archive build does not replace interactive testing inside LibreOffice. Install the exact final OXT in clean profiles on both Windows and Linux and exercise signing, sealing, verification, Extension Manager update, disable/enable, and uninstall.

## Troubleshooting

### The Majik Signature menu does not appear

Close every LibreOffice window and reopen it. Confirm that Extension Manager lists the extension as enabled. If it is missing or disabled, install the correct OXT again. Check the LibreOffice version's extension compatibility and the package's platform.

### LibreOffice reports that the extension is incompatible

The release may not declare the platform reported by your LibreOffice installation, or it may target a different LibreOffice environment. Obtain a release whose platform metadata matches your environment. Do not work around a mismatch by copying a bridge binary from another platform into the OXT.

### The extension appears, but the bridge cannot start

The OXT may be incomplete or may contain an invalid native executable. Reinstall a verified universal package. If you built it yourself, review the target directory names, packager output, and checksum in [Build the Final Universal OXT](./BUILDING_FINAL_OXT.md).

### The extension is installed but a document action is unavailable

Confirm that the active file is a saved local document in a supported LibreOffice module. Remote/cloud URLs and unsaved edits during verification are not supported. Writer and Calc are the modules with recorded installed interactive sign/verify validation; check release notes for other modules.

### Extension Manager is still showing the previous version

Close all LibreOffice processes, remove the old development installation, install the intended OXT, and reopen LibreOffice. Verify the version in the About panel.

## Platform and release caveat

The first automatic release workflow builds one universal OXT with Windows x64 and Linux x64 native bridges. macOS Apple Silicon is recognized by the packager and build tooling but is not part of the initial automatic release matrix. It must be built on a real Mac host and tested in a clean LibreOffice environment before support is announced.

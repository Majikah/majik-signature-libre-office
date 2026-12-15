# Branding and Native LibreOffice UI

## Visual direction

The extension reuses the Majik Signature desktop palette:

| Token | Value | Use |
| --- | --- | --- |
| Majik orange | #EA7F05 | Wordmark, primary actions, focus accents |
| Warm paper | #F8EEE2 | Dialog background |
| Sand | #F2E0CB | Secondary/status surfaces |
| Ink | #272525 | Main text |
| Muted ink | #514F4F | Supporting text |

The initial shell uses native LibreOffice UNO dialogs. This intentionally avoids a webview, bundled frontend runtime, or a second visual system. Dialog dimensions and controls follow a restrained hierarchy: the Majik icon beside an orange wordmark, short tagline, a warm status panel, and compact action controls. The Home and About panels load `assets/icon.png` from the installed extension package when present. The OXT build script also picks up a repository-root `assets/icon.png` and registers it as `image/png`; the file is optional for builds that do not include the artwork.

## Typography and Fira Sans

UNO dialog models expose a FontDescriptor property, including a font family name. The shell requests **Fira Sans** for its text controls. This is best-effort: the extension does not install fonts into the operating system or LibreOffice profile. When Fira Sans is unavailable, the host font subsystem may substitute an installed font. The UI must remain legible under that substitution.

The shell does not bundle Fira Sans in this phase. Bundling a font would require confirming its exact license, including all font files and notices, and testing how the target LibreOffice versions load extension-contained fonts. System fallback is the safer initial behavior.

## About panel

The About panel uses centered text alignment for the wordmark, tagline, and descriptive copy. When the optional logo asset is packaged, it sits alongside the wordmark; without it, the wordmark is centered across the dialog.

## Current interaction scope

- **Open Majik Signature** opens a branded command-center dialog.
- **Manage Keys** opens the native account manager backed by the persistent Rust process. Users can create 12/24-word keys with a three-word recovery confirmation, restore a phrase, import supported files, select accounts, and unlock/lock existing encrypted accounts.
- **Sign Document** and **Verify Document** are shown as disabled in the dashboard and are intentionally omitted from the menu until those workflows are implemented.
- **About** displays project identity and pre-alpha status.

No cryptographic operation is performed by the Python/UNO layer. Key derivation, backup validation, account encryption/storage, and lock/unlock operations remain Rust bridge responsibilities. Python handles dialog state and JSONL transport only.

## Compatibility and validation

The Python package uses only the LibreOffice-provided UNO runtime and Python standard library. The current tests are static/unit-level checks and do not replace installation testing inside real LibreOffice builds. Before a release, validate menu registration, dialog property support, font substitution, keyboard navigation, high-DPI behavior, and screen-reader labels on each declared platform.


The account manager uses native UNO controls (including the UNO list-box model) and keeps the same warm-paper/orange palette. Form buttons use standard button semantics and the registered action listener owns modal completion and submit-state capture. Form and bridge diagnostics record safe operation checkpoints only; imported file contents, recovery phrases, and passphrases are never logged. Fira Sans is requested for the list and form controls where the host accepts the FontDescriptor. It remains a best-effort font request.

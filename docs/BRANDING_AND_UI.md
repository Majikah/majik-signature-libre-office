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

The initial shell uses native LibreOffice UNO dialogs. This intentionally avoids a webview, bundled frontend runtime, or a second visual system. Dialog dimensions and controls follow a restrained hierarchy: orange wordmark, short tagline, a warm status panel, and compact action controls.

## Typography and Fira Sans

UNO dialog models expose a FontDescriptor property, including a font family name. The shell requests **Fira Sans** for its text controls. This is best-effort: the extension does not install fonts into the operating system or LibreOffice profile. When Fira Sans is unavailable, the host font subsystem may substitute an installed font. The UI must remain legible under that substitution.

The shell does not bundle Fira Sans in this phase. Bundling a font would require confirming its exact license, including all font files and notices, and testing how the target LibreOffice versions load extension-contained fonts. System fallback is the safer initial behavior.

## Current interaction scope

- **Open Majik Signature** opens a branded command-center dialog.
- **Manage Keys** explains that the Rust key lifecycle is ready and that account UI wiring is the next implementation step. It does not create, import, unlock, or modify accounts yet.
- **Sign Document** and **Verify Document** are shown as disabled in the dashboard. Their menu commands are reserved but explicitly report that those workflows are not implemented.
- **About** displays project identity and pre-alpha status.

No cryptographic operation is performed by the Python/UNO layer. Key lifecycle, signing, and verification remain Rust bridge responsibilities.

## Compatibility and validation

The Python package uses only the LibreOffice-provided UNO runtime and Python standard library. The current tests are static/unit-level checks and do not replace installation testing inside real LibreOffice builds. Before a release, validate menu registration, dialog property support, font substitution, keyboard navigation, high-DPI behavior, and screen-reader labels on each declared platform.

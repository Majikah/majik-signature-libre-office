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

The shell uses native LibreOffice UNO dialogs rather than a webview or a second visual system. The Home panel presents the orange wordmark, the technical product line **“Sign. Verify. Trust the Chain.”**, the brand line **“Just like Majik”**, a quick local-key selector, a status surface, and compact actions. The About panel carries the same two taglines and a scrollable product/company description. The Home and About panels load `assets/icon.png` from the installed extension package when present. The OXT build script also picks up a repository-root `assets/icon.png` and registers it as `image/png`; the file is optional for builds that do not include the artwork.

## Typography and Fira Sans

UNO dialog models expose a FontDescriptor property, including a font family name. The shell requests **Fira Sans** for its text controls. This is best-effort: the extension does not install fonts into the operating system or LibreOffice profile. When Fira Sans is unavailable, the host font subsystem may substitute an installed font. The UI must remain legible under that substitution.

The shell does not bundle Fira Sans in this phase. Bundling a font would require confirming its exact license, including all font files and notices, and testing how the target LibreOffice versions load extension-contained fonts. System fallback is the safer initial behavior.

## About panel

The About panel uses centered text alignment for the wordmark and taglines, followed by a scrollable description. It identifies the product as a free digital signing and verification platform, explains the local-first and hybrid-signature model, credits the Majikah SDK, and provides concise company, founder, legal, and website information. The extension's version is shown alongside the Apache 2.0 license. When the optional logo asset is packaged, it appears above the wordmark.

## Adaptive dialog sizing and timestamp display

Native panels use LibreOffice's taskbar-aware desktop work area. A dialog is capped at 80% of the usable screen width and height, leaving a combined 20% margin; when a panel exceeds that bound, its control positions, dimensions, and font sizes are scaled together so footer actions remain inside the visible panel. Dialogs are centered within that usable area rather than positioned against the raw screen bounds.

Timestamp fields in signing, sealing, and verification results use compact relative labels (for example, “9 mins ago”). Hovering a timestamp reveals its full localized date and time. Stored timestamps remain UTC; only their presentation is converted to the machine's local timezone. The formatter uses the Python standard library and the active system/LibreOffice locale where available, without introducing a third-party dependency into LibreOffice's embedded Python runtime.

## Current interaction scope

- **Open Majik Signature** opens a branded command center with a local-key selector. The first account is highlighted by default when no account has been selected; this does not unlock it.
- A single click selects the account for the current LibreOffice session and immediately updates the status panel. Sign and Manage Keys use that selection; there is no separate double-click action.
- **Sign Document** is available when at least one local account exists. If the highlighted account is locked, the extension prompts for its existing passphrase, unlocks it in the current session, confirms hybrid-key readiness, and continues signing. An already-unlocked, ready account proceeds directly.
- **Manage Keys** opens the native account manager backed by the local key service. Users can create 12/24-word keys with a three-word recovery confirmation, restore a phrase, import supported files, rename accounts, and unlock/lock existing encrypted accounts.
- **Verify** is available for saved, unchanged local Writer, Calc, Impress, and Draw documents recognized by the adapter.
- **About** presents the product and company description, version, Apache 2.0 license, website, and the “Just like Majik” brand line. It also links to the desktop download page.

No cryptographic operation is performed by the Python/UNO layer. Key derivation, backup validation, account encryption/storage, and lock/unlock operations remain Rust bridge responsibilities. Python handles dialog state and JSONL transport only.

## Current UI behavior and validation

The shared dialog layer limits each native panel to 80% of LibreOffice's taskbar-aware work area and scales control positions, dimensions, and fonts together when necessary. This keeps footers and wizard actions inside the visible window rather than clipping against the taskbar.

Custom expiry time uses an editable 12-hour input. Hours clamp to 1–12; minutes clamp to 00–59. The dropdown offers five-minute intervals, but users may type any minute value. Result and review timestamps use compact relative labels and expose the absolute local date/time in hover help. The timestamp source remains the local system clock, not a TSA.

The project owner has confirmed live installation and Writer/Calc signing/verification. Impress and Draw remain to be interactively tested. Keyboard-only operation, screen-reader semantics, font scaling, high-DPI layouts, and multi-monitor behavior still need a systematic pass.

## Compatibility and validation

The Python package uses only the LibreOffice-provided UNO runtime and Python standard library. The current tests are static/unit-level checks and do not replace installation testing inside real LibreOffice builds. Before a release, validate menu registration, dialog property support, font substitution, keyboard navigation, high-DPI behavior, and screen-reader labels on each declared platform.


The account manager and Home selector use native UNO controls (including the UNO list-box model) and keep the same warm-paper/orange palette. The Home selector uses the optional `HighlightColor` and `HighlightTextColor` properties introduced in LibreOffice 7.5; unsupported properties are ignored safely and the host's native selection appearance is used as a fallback. The selected-row palette is a softened orange (`#D9944D`) with warm cream text (`#FFF5E8`) for legibility. Form buttons use standard button semantics and the registered action listener owns modal completion and submit-state capture. Form and bridge diagnostics record safe operation checkpoints only; imported file contents, recovery phrases, and passphrases are never logged. Fira Sans is requested for the list and form controls where the host accepts the FontDescriptor. It remains a best-effort font request.

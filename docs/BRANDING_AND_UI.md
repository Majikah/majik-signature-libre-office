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


## Adaptive LibreOffice appearance

Each native dialog reads the current `com.sun.star.awt.XStyleSettings` palette from its owning LibreOffice window peer (and falls back to the desktop peer when needed). Dialog, label, field, selection, and button text colors are mapped from the host's resolved style settings. This follows LibreOffice's **Automatic**, **Light**, **Dark**, and custom appearance schemes rather than guessing from the operating-system theme or forcing a separate extension-only dark-mode toggle.

The dialog theme is resolved whenever a panel is opened. After changing LibreOffice's appearance in **Tools / Preferences → LibreOffice → Appearance**, close and reopen Majik Signature to pick up the new palette. The extension preserves the Majik orange primary action in normal themes; in LibreOffice high-contrast mode, primary actions and selected rows use the host highlight palette instead. If the host does not expose `XStyleSettings`, the established warm-paper palette remains the fallback.

Text colors derived from the brand accent are adjusted against the actual dialog surface to meet the 4.5:1 WCAG AA normal-text contrast target where the host is not in high-contrast mode. Primary-button foregrounds are selected for contrast against the action fill. The user's larger LibreOffice application font is carried into extension controls (up to a bounded scale); Fira Sans remains a best-effort family request and the host font fallback remains supported. When a small work area forces dialog geometry to scale, font size is kept above the existing compact floor.

The implementation does not introduce a webview or custom widget renderer. Native UNO controls continue to supply their platform keyboard behavior and accessibility tree. Explicit control names, visible labels, help text, native button/list/edit control semantics, and source-order tab navigation remain the preferred accessible contract. Screen-reader announcements, keyboard focus return, high-contrast rendering, text scaling, and touchpad/small-window behavior still require interactive verification in the supported LibreOffice builds; static tests do not claim those checks have passed.

References:
- [LibreOffice XStyleSettings API](https://api.libreoffice.org/docs/idl/ref/interfacecom_1_1sun_1_1star_1_1awt_1_1XStyleSettings.html)
- [LibreOffice Appearance settings](https://help.libreoffice.org/latest/en-US/text/shared/optionen/01012000.html)


## Compact signing and result dialogs

The signing wizard now sizes its native window per step instead of keeping every step inside the tallest Configure canvas. **Choose** and **Sign** use shorter windows; **Review** sizes to the expected-signer summary; **Configure** retains the taller work area needed for expiration and signer selection. Footer actions move with the window, so the lower region is not left empty and the primary action stays at the bottom of the current step.

The expected-signer list now uses one contextual action button: selecting an available contact offers **Add signer**; selecting an already selected signer offers **Remove signer**; with no row selected, it opens **Manage contacts**. Removing signers individually replaces the previous adjacent Clear All action.

Signing and result panels request at least 10 pt type for explicit labels and helper text at normal desktop scale (9 pt when the work-area fit algorithm must scale the entire panel). The verification/result dialog sizes its footer to the visible signer-status or technical-details table and grows only when expanded content requires it. Long technical tables remain subject to the existing native-dialog work-area cap.

This is a source-level layout improvement. The actual UNO pixel conversion, button label changes, larger type, and screen-reader/keyboard behavior must still be verified in a running LibreOffice session at standard and high-DPI scaling.


## Readable, content-collapsing signing wizard

All text in the signing wizard (headings, helper/body labels, native inputs, and button labels) uses a 1.6x per-dialog font multiplier. The existing display work-area scale is applied after that multiplier so small screens reduce the layout as a whole rather than clipping enlarged text. Footer and primary action controls are enlarged with the same responsive positioning pass.

Step 1 derives its height from the document summary and only the optional actions present. Step 2 reflows the expected-signer section immediately when expiration is switched on/off or the preset changes: date/time controls exist only for **Custom date and time**, and the signer section moves up when those fields are hidden. The custom-time hint appears only in custom mode.

Step 3 has a dedicated expiration value control. The absolute-date tooltip is attached only to that value, not the large multi-line review container. The review text is split into content, expiration, and expected-signer regions so hover help cannot cover the rest of the summary.


## Signing wizard field surfaces and success actions

The **Choose** step uses the same side-by-side label/value rhythm as the result summary: Document, Location, and Size labels stay in a fixed left column; each value sits on its own warm secondary surface in the right column. Values use UNO's semibold weight, and each field group has a consistent vertical gap. Long local paths wrap and retain the full path as HelpText.

On **Configure**, the Manage contacts button is positioned below the bottom edge of the available/selected contact lists, with a deliberate gap. Its position is calculated from the active list height, including the fully collapsed-expiration state.

The **Signing succeeded** result uses a 1.6x type scale for its headline, status, label/value summary, and footer actions. When technical details are expanded, they replace the summary in the same content region so the larger typography does not push the dialog beyond its work-area cap. An **Open Signature Folder** action opens the local folder containing the signed document and detached sidecar through the platform's safe directory opener.


## Shared field/value presentation and normalized metadata

Visible read-only metadata uses one reusable native UNO field/value builder in `field_ui.py`. It creates a semantic label and a single value control that owns its host-theme secondary background. Horizontal padding is rendered as narrow non-breaking spaces inside that same value control; the component does not create a separate overlapping backdrop control. This avoids native-control z-order hiding the value text and does not rely on UNO margin properties, which vary across LibreOffice implementations. The helper preserves the active LibreOffice light, dark, custom, or high-contrast palette.

The signing wizard's **Choose** and **Review** steps and the signing, sealing, and verification result panels share this field/value builder. Signer status and technical tables retain their denser table structure, but technical rows reuse the same label/value surface primitive. Their value text uses a smaller proportion of the same type scale so long cryptographic details remain scannable.

Document byte sizes use binary units (1024 bytes per step), choose the closest KB/MB/GB unit, and display at most two decimal places. Values below 0.01 KB display as `<0.01 KB`; the display unit intentionally stops at GB. Technical arrays are summarized by their meaningful values and, where available, identity/status fields instead of opaque `N item(s)` labels. Root wrappers such as `signing_result`, `verification_result`, and `sealing_result` do not appear as prefixes in technical field names.

Expiration preset and custom-time dropdown options and expected-signer list items include horizontal non-breaking-space insets. Hour and minute entries are normalized on Enter and focus loss: hours clamp to 1–12, minutes clamp to 0–59, and minute values display with two digits. Validation remains in place before review/signing as a second guard.

Signing, sealing, and verification results use the same 1.6x summary type proportion, padded field/value surfaces, and technical-detail row treatment. Their responsive geometry keeps signer status below the enlarged summary and replaces the visible summary with the technical table when details are expanded.

## Whole-app UI audit

A source-level inventory and flow map is stored in `.better-design/feature-map.json`; the findings and validation limits are recorded in `.better-design/app-review.md`. The audit covers the native Home panel, signing wizard, signing/sealing/verification results, verification identity selection, key/account management, trusted contacts, startup overlay, and diagnostics/error dialogs.

The audit found repeated bespoke label/value layouts and result-specific typography in the signing, sealing, and verification paths. Those three result paths and the wizard's information summaries now use the shared field/value implementation, with one non-overlapping value control per row so native control stacking cannot cover the text. Key/account forms and trusted-contact management remain purpose-built native input/list workflows rather than being forced into a read-only value component.

Better Design comprehension checks pass for Choose, Configure, Review, signing success, and the sealing/verification result copy. These checks read text only. They do not measure native UNO rendering or input behavior.

**Interactive validation still required:** screenshots and control trees from a running LibreOffice session are not available to this source audit. Native spacing measurements, high-DPI clipping, screen-reader labels/announcements, keyboard-only navigation, focus return, high-contrast appearance, and the actual Windows/Linux rendering of the enlarged success dialogs remain unmeasured. Do not treat CI or text comprehension checks as a substitute for those checks.
